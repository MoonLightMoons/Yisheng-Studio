"""Bounded append-only execution records; never a workflow commit point."""

import base64
import ipaddress
import json
import logging
import re
import stat
from collections import OrderedDict
from datetime import datetime, timezone
from itertools import islice
from threading import RLock
from urllib.parse import quote, quote_plus, urlsplit

from ..domain.execution_logs import LEVELS
from .atomic import atomic_write_json

SEGMENT_BYTES = 4 * 1024 * 1024
RUN_BYTES = 32 * 1024 * 1024
CONTROL_RESERVE = 256 * 1024
EVENT_BYTES = 64 * 1024
BODY_BYTES = 32 * 1024
CONTENT_BYTES = 8 * 1024 * 1024
SCAN_EVENTS = 4000
_SENSITIVE = re.compile(
    r"(?i)(?:^|_)(?:api_key|access_key|token|secret|password|authorization|cookie|credential_ref|signature|policy|oss|url|endpoint|headers?)(?:$|_)"
)
_URL = re.compile(r"(?i)(?:https?|wss?)://[^\s<>\"']+")
_AUTH = re.compile(
    r"(?i)\b(?:bearer|basic)\s+[^\s,;]+|(?:api[_-]?key|authorization|cookie|signature|password|secret)\s*[:=]\s*[^\s,;]+"
)
_ASSOCIATIONS = {"node_id", "node_type", "stage", "call_id", "parent_call_id", "attempt"}
# Metadata is deliberately closed; new adapter metadata needs an explicit review.
_DATA = set(
    "adapter provider protocol operation outcome status status_code http_status duration_ms elapsed_ms error_type error_code code retry retryable reason count segment_count character_count input_characters output_characters input_tokens output_tokens total_tokens prompt_tokens completion_tokens cached_tokens usage request_id upstream_request_id task_id upstream_task_id batch_index batch_count batch_number attempt_number max_attempts tool tool_name argument_keys result_count suggestion_count issue_count repair_count proposal_count accepted_count rejected_count target_ids segment_ids request_count response_count message_count bytes_sent bytes_received audio_bytes audio_duration_ms sample_rate channels format response_format finish_reason role phase action state remote_status connection_status source_run_id source_node_id reused_run_id reused_node_id execution_kind config_keys parameter_sources value_types truncated content_truncated exception_type timeout_ms timeout_seconds delay_ms retry_after_ms model model_id service_origin route transport node_count source_sequence item_sequence events_lost integrity round kind field edge_id source_node_id source_port target_port method passed frames_sent frames_received sentences_received".split()
)


class ExecutionLogError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _safe_path(path):
    for candidate in [path, *path.parents]:
        if candidate.exists() or candidate.is_symlink():
            info = candidate.lstat()
            if candidate.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(
                stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
            ):
                raise ExecutionLogError("RUN_LOG_UNSAFE_PATH", "日志路径不安全")
            if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
                raise ExecutionLogError("RUN_LOG_UNSAFE_PATH", "日志文件不能包含硬链接")
    return path


class RunLogWriter:
    def __init__(self, projects, run):
        self.projects = projects
        self.run = run
        self.policy = run.execution_log_policy
        self.lock = RLock()
        self.secrets = set()
        self.seq = 0
        self.total = 0
        self.content_total = 0
        self.segment = 1
        self.integrity = "ok"
        self.truncated = False
        self.write_error = False
        self.events_lost = 0
        self.limit_event_written = False
        self._writing_limit_marker = False
        self.initialized = False
        self.complete = str(run.status) in {
            "completed",
            "partial",
            "failed",
            "cancelled",
            "interrupted",
        }
        self._states = None

    def root(self):
        return _safe_path(
            self.projects.workflow_run_dir(self.run.project_id, self.run.audio_id, self.run.id)
            / "logs"
        )

    def register_secrets(self, *values):
        with self.lock:
            for value in values:
                if not isinstance(value, str) or not value:
                    continue
                raw = value.encode()
                self.secrets.update(
                    (
                        value,
                        quote(value, safe=""),
                        base64.b64encode(raw).decode(),
                        base64.urlsafe_b64encode(raw).decode(),
                        quote_plus(value),
                        json.dumps(value)[1:-1],
                    )
                )

    def clean(self, value, *, depth=0, flags=None):
        if depth > 8:
            if flags is not None:
                flags.append(True)
            return "[TRUNCATED]"
        if isinstance(value, str):
            for secret in sorted(self.secrets, key=len, reverse=True):
                value = value.replace(secret, "[REDACTED]")
            value = _AUTH.sub("[REDACTED]", _URL.sub("[URL REMOVED]", value))
            if len(value) > 32768 and flags is not None:
                flags.append(True)
            return value[:32768]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, dict):
            if len(value) > 100 and flags is not None:
                flags.append(True)
            return {
                self.clean(str(key), flags=flags)[:100]: self.clean(
                    item, depth=depth + 1, flags=flags
                )
                for key, item in list(value.items())[:100]
                if not _SENSITIVE.search(str(key))
            }
        if isinstance(value, (tuple, list)):
            if len(value) > 100 and flags is not None:
                flags.append(True)
            return [self.clean(item, depth=depth + 1, flags=flags) for item in value[:100]]
        return "[UNSUPPORTED]"

    def metadata(self, key, value, *, depth=0):
        if depth > 8:
            return "[TRUNCATED]"
        if key == "service_origin":
            return self.service_origin(value)
        if key == "suggestion_count":
            return value if type(value) is int and value >= 0 else None
        if key in {"usage", "value_types", "parameter_sources"}:
            if not isinstance(value, (dict, list)):
                return None
            if key == "usage":
                return {
                    self.clean(str(name))[:64]: number
                    for name, number in list(value.items())[:32]
                    if isinstance(number, (int, float))
                    and not isinstance(number, bool)
                    and re.fullmatch(r"[a-zA-Z0-9_]+", str(name))
                }
        if isinstance(value, str):
            value = self.clean(value)[:256]
            if key in {"upstream_request_id", "upstream_task_id", "task_id", "request_id"}:
                return value if re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", value) else None
            return value
        if isinstance(value, (tuple, list)):
            return [self.metadata(key, item, depth=depth + 1) for item in value[:100]]
        if isinstance(value, dict):
            return {
                str(name)[:64]: self.metadata(str(name), item, depth=depth + 1)
                for name, item in list(value.items())[:100]
                if str(name) in _DATA and not _SENSITIVE.search(str(name))
            }
        return value if value is None or isinstance(value, (int, float, bool)) else None

    def service_origin(self, value):
        """The sole URL-shaped metadata field: validated origin, never a route."""
        if not isinstance(value, str) or len(value) > 1024 or re.search(r"\s|[?#\\]", value):
            return None
        try:
            parsed = urlsplit(value)
            host = parsed.hostname
            port = parsed.port
            if (
                parsed.scheme not in {"http", "https", "ws", "wss"}
                or not host
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
                or parsed.netloc.endswith(":")
                or (port is not None and not 1 <= port <= 65535)
                or "%" in host
            ):
                return None
            if ":" in host:
                if not re.fullmatch(r"\[[0-9a-fA-F:.]+\](?::[0-9]+)?", parsed.netloc):
                    return None
                host = f"[{ipaddress.IPv6Address(host).compressed}]"
            elif re.fullmatch(r"[0-9.]+", host):
                host = str(ipaddress.IPv4Address(host))
            else:
                host = host.encode("idna").decode("ascii").lower()
                if len(host) > 253 or any(
                    not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.rstrip(".").split(".")
                ):
                    return None
            origin = f"{parsed.scheme}://{host}" + (f":{port}" if port is not None else "")
            for secret in sorted(self.secrets, key=len, reverse=True):
                origin = origin.replace(secret, "[REDACTED]")
            return origin
        except (ValueError, UnicodeError):
            return None

    def read_record(self, line, expected):
        if len(line) > EVENT_BYTES:
            raise ValueError("event too large")
        record = json.loads(line)
        if (
            not isinstance(record, dict)
            or type(record.get("seq")) is not int
            or record["seq"] != expected
            or record.get("schema_version") != "1.0"
            or record.get("level") not in LEVELS
            or not isinstance(record.get("data"), dict)
            or not isinstance(record.get("event"), str)
            or not re.fullmatch(r"[a-z][a-z0-9_.]{0,95}", record["event"])
            or any(record.get(key) != getattr(self.run, key) for key in ("project_id", "audio_id"))
            or record.get("run_id") != self.run.id
        ):
            raise ValueError("invalid event")
        stamp = record.get("timestamp")
        if (
            not isinstance(stamp, str)
            or len(stamp) > 64
            or datetime.fromisoformat(stamp).tzinfo is None
        ):
            raise ValueError("invalid timestamp")
        return record

    def _initialize(self):
        if self.initialized:
            return
        self.seq = 0
        self.total = 0
        self.content_total = 0
        self.segment = 1
        root = self.root()
        root.mkdir(exist_ok=True)
        meta_path = _safe_path(root / "metadata.json")
        if meta_path.exists():
            try:
                if meta_path.stat().st_size > EVENT_BYTES:
                    raise ValueError("metadata too large")
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(meta, dict):
                    raise ValueError("invalid metadata")
                self.write_error = self.write_error or bool(meta.get("write_error"))
                self.truncated = self.truncated or bool(meta.get("truncated"))
                lost = meta.get("events_lost", 0)
                if type(lost) is not int or lost < 0:
                    raise ValueError("invalid lost event count")
                self.events_lost = max(self.events_lost, lost)
            except (OSError, ValueError, TypeError):
                self.write_error = True
        segments = sorted(islice(root.glob("[0-9][0-9][0-9][0-9][0-9][0-9].jsonl"), 257))
        if len(segments) > 256:
            raise ExecutionLogError("RUN_LOG_CORRUPT", "日志分段数量超限")
        recover_tail = False
        for path in segments:
            needs_recovery_evidence = recover_tail
            recover_tail = False
            _safe_path(path)
            self.total += path.stat().st_size
            if self.total > RUN_BYTES or path.stat().st_size > SEGMENT_BYTES + EVENT_BYTES:
                raise ExecutionLogError("RUN_LOG_CORRUPT", "日志大小超限")
            self.segment = max(self.segment, int(path.stem))
            with path.open("rb") as stream:
                while line := stream.readline(EVENT_BYTES + 1):
                    if not line.endswith(b"\n"):
                        if stream.read(1):
                            raise ExecutionLogError("RUN_LOG_CORRUPT", "日志中段损坏")
                        self.integrity = "recovered_tail"
                        self.segment += 1
                        recover_tail = True
                        break
                    try:
                        record = self.read_record(line, self.seq + 1)
                        if needs_recovery_evidence and record["event"] != "log.tail_recovered":
                            raise ValueError("unsealed tail")
                        needs_recovery_evidence = False
                        self.seq = record["seq"]
                        if record["event"] == "log.limit_reached":
                            self.limit_event_written = True
                            self.truncated = True
                        lost = record["data"].get("events_lost", 0)
                        if type(lost) is int and lost >= 0:
                            self.events_lost = max(self.events_lost, lost)
                        self.content_total += len(
                            json.dumps(record.get("body", ""), ensure_ascii=False).encode()
                        )
                    except (ValueError, KeyError, TypeError):
                        raise ExecutionLogError("RUN_LOG_CORRUPT", "日志内容损坏") from None
            if needs_recovery_evidence:
                raise ExecutionLogError("RUN_LOG_CORRUPT", "日志缺少断尾恢复证据")
        self.initialized = True
        if recover_tail:
            self.emit("log.tail_recovered", level="warning", integrity="recovered_tail")

    def _meta(self):
        atomic_write_json(
            _safe_path(self.root() / "metadata.json"),
            {
                "schema_version": "1.0",
                "policy": self.policy.model_dump(),
                "last_seq": self.seq,
                "integrity": self.integrity,
                "truncated": self.truncated,
                "write_error": self.write_error,
                "complete": self.complete,
                "events_lost": self.events_lost,
            },
        )

    def emit(self, event, *, level="info", body=None, **metadata):
        if self.policy is None or level not in LEVELS:
            return None
        control = event.startswith(("run.", "node.")) or event.startswith("log.")
        if LEVELS[level] < LEVELS[self.policy.level] and not control:
            return None
        with self.lock:
            persisted = False
            try:
                self._initialize()
                if not re.fullmatch(r"[a-z][a-z0-9_.]{0,95}", event):
                    return None
                terminal = event in {
                    "run.completed",
                    "run.partial",
                    "run.failed",
                    "run.cancelled",
                    "run.interrupted",
                }
                limit = (
                    RUN_BYTES
                    if terminal
                    else RUN_BYTES - EVENT_BYTES
                    if control
                    else RUN_BYTES - CONTROL_RESERVE
                )
                if self.total + EVENT_BYTES > limit:
                    self.truncated = True
                    self.events_lost += 1
                    if not self.limit_event_written and not self._writing_limit_marker:
                        self._writing_limit_marker = True
                        try:
                            marker_seq = self.emit(
                                "log.limit_reached",
                                level="warning",
                                reason="run_bytes",
                                truncated=True,
                                events_lost=self.events_lost,
                            )
                            self.limit_event_written = marker_seq is not None
                        finally:
                            self._writing_limit_marker = False
                    self._meta()
                    return None
                record = {
                    "schema_version": "1.0",
                    "seq": self.seq + 1,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "level": level,
                    "event": event,
                    "project_id": self.run.project_id,
                    "audio_id": self.run.audio_id,
                    "run_id": self.run.id,
                    "batch_id": self.run.batch_id,
                    "batch_source_sequence": self.run.batch_source_sequence,
                    "batch_item_sequence": self.run.batch_item_sequence,
                }
                record.update(
                    {
                        key: self.metadata(key, value)
                        for key, value in metadata.items()
                        if key in _ASSOCIATIONS
                    }
                )
                record["data"] = {
                    key: self.metadata(key, value)
                    for key, value in metadata.items()
                    if key in _DATA
                }
                if terminal:
                    record["data"].update(truncated=self.truncated, events_lost=self.events_lost)
                if self.policy.content_enabled and body is not None:
                    flags = []
                    clean_body = self.clean(body, flags=flags)
                    if flags:
                        record["content_truncated"] = True
                        self.truncated = True
                    encoded = json.dumps(clean_body, ensure_ascii=False).encode()
                    budget = max(0, min(BODY_BYTES, CONTENT_BYTES - self.content_total))
                    if len(encoded) > budget:
                        record["content_truncated"] = True
                        self.truncated = True
                        preview = encoded[: max(0, budget // 2 - 16)].decode(
                            "utf-8", errors="ignore"
                        )
                        clean_body = {"preview": preview}
                        while (
                            preview
                            and len(json.dumps(clean_body, ensure_ascii=False).encode()) > budget
                        ):
                            preview = preview[: len(preview) // 2]
                            clean_body = {"preview": preview}
                    actual_bytes = len(json.dumps(clean_body, ensure_ascii=False).encode())
                    if budget and actual_bytes <= budget:
                        record["body"] = clean_body
                        self.content_total += actual_bytes
                line = (json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode()
                if len(line) > EVENT_BYTES:
                    record.pop("body", None)
                    record["data"] = {"truncated": True}
                    record["content_truncated"] = True
                    self.truncated = True
                    line = (json.dumps(record, ensure_ascii=False) + "\n").encode()
                path = _safe_path(self.root() / f"{self.segment:06d}.jsonl")
                if path.exists() and path.stat().st_size + len(line) > SEGMENT_BYTES:
                    self.segment += 1
                    path = _safe_path(self.root() / f"{self.segment:06d}.jsonl")
                with path.open("ab") as stream:
                    stream.write(line)
                    stream.flush()
                    if event in {
                        "run.completed",
                        "run.partial",
                        "run.failed",
                        "run.cancelled",
                        "run.interrupted",
                    }:
                        import os

                        os.fsync(stream.fileno())
                persisted = True
                self.seq += 1
                self.total += len(line)
                self._meta()
                return record["seq"]
            except (OSError, ValueError, TypeError):
                if not persisted:
                    self.events_lost += 1
                self.write_error = True
                self.initialized = False
                logging.getLogger("voicetransl.logs").error("Execution log write failed")
                return None

    def prime(self, run):
        """Remember pre-recovery state without manufacturing historical events."""
        with self.lock:
            if self._states is None:
                self._states = (
                    str(run.status),
                    run.cancel_requested,
                    {node.node_id: (str(node.status), node.execution_kind) for node in run.nodes},
                )

    def observe(self, run, *, created=False):
        """Observe committed state only; never affects the workflow transaction."""
        with self.lock:
            previous = self._states
            self.run = run
            current = (
                str(run.status),
                run.cancel_requested,
                {node.node_id: (str(node.status), node.execution_kind) for node in run.nodes},
            )
            if created:
                self.emit("run.created", node_count=len(run.nodes))
            if previous is None and not created:
                # Startup owns interrupted transitions. No historical backfill.
                previous = (None, False, {})
            if current[1] and (not previous or not previous[1]):
                self.emit("run.cancel_requested")
            for node in run.nodes:
                state = current[2][node.node_id]
                if previous and previous[2].get(node.node_id) == state:
                    continue
                if state[0] == "pending":
                    continue
                event = (
                    "reused"
                    if state[1] == "reused"
                    else "started"
                    if state[0] == "running"
                    else state[0]
                )
                self.emit(
                    f"node.{event}",
                    node_id=node.node_id,
                    node_type=node.node_type,
                    level="error" if event == "failed" else "info",
                    source_run_id=node.reused_from.run_id if node.reused_from else None,
                    error_code=node.error.type if node.error else None,
                )
            if previous and current[0] != previous[0]:
                event = "started" if current[0] == "running" else current[0]
                if event != "pending":
                    self.emit(
                        f"run.{event}",
                        level="error" if event == "failed" else "info",
                        error_code=run.error.type if run.error else None,
                    )
            self._states = current
            self.complete = current[0] in {
                "completed",
                "partial",
                "failed",
                "cancelled",
                "interrupted",
            }
            try:
                self._meta()
            except (OSError, ValueError):
                self.write_error = True


class ExecutionLogStore:
    def __init__(self, projects):
        self.projects = projects
        self.writers = OrderedDict()
        self.lock = RLock()

    def writer(self, run):
        if run.execution_log_policy is None:
            return None
        with self.lock:
            identity = (run.project_id, run.audio_id, run.id)
            writer = self.writers.get(identity)
            if writer is None:
                writer = RunLogWriter(self.projects, run)
                self.writers[identity] = writer
            self.writers.move_to_end(identity)
            for key in list(self.writers):
                if len(self.writers) <= 32:
                    break
                if self.writers[key].complete and key != identity:
                    del self.writers[key]
            return writer

    def observe(self, run, *, created=False):
        writer = self.writer(run)
        if writer:
            try:
                writer.observe(run, created=created)
            except (OSError, ValueError, TypeError):
                writer.write_error = True
                logging.getLogger("voicetransl.logs").error("Execution log observation failed")

    def snapshot(self, run):
        writer = self.writer(run)
        if writer is None:
            return [], {
                "available": False,
                "policy": None,
                "complete": True,
                "integrity": "legacy",
                "truncated": False,
                "write_error": False,
                "last_seq": 0,
            }
        with writer.lock:
            root = writer.root()
            if not root.exists():
                raise ExecutionLogError("RUN_LOG_UNAVAILABLE", "运行日志缺失")
            records = []
            integrity = writer.integrity
            read_bytes = 0
            segments = sorted(islice(root.glob("[0-9][0-9][0-9][0-9][0-9][0-9].jsonl"), 257))
            if len(segments) > 256:
                raise ExecutionLogError("RUN_LOG_CORRUPT", "日志分段数量超限")
            needs_recovery_evidence = False
            for path in segments:
                _safe_path(path)
                read_bytes += path.stat().st_size
                if read_bytes > RUN_BYTES:
                    raise ExecutionLogError("RUN_LOG_CORRUPT", "运行日志超限")
                if path.stat().st_size > SEGMENT_BYTES + EVENT_BYTES:
                    raise ExecutionLogError("RUN_LOG_CORRUPT", "日志分段超限")
                with path.open("rb") as stream:
                    while line := stream.readline(EVENT_BYTES + 1):
                        if not line.endswith(b"\n"):
                            if stream.read(1):
                                raise ExecutionLogError("RUN_LOG_CORRUPT", "日志中段损坏")
                            integrity = "recovered_tail"
                            needs_recovery_evidence = True
                            break
                        try:
                            record = writer.read_record(line, len(records) + 1)
                            if needs_recovery_evidence and record["event"] != "log.tail_recovered":
                                raise ValueError("unsealed tail")
                            needs_recovery_evidence = False
                            records.append(record)
                        except (ValueError, KeyError, TypeError):
                            raise ExecutionLogError("RUN_LOG_CORRUPT", "日志内容损坏") from None
            meta_path = _safe_path(root / "metadata.json")
            try:
                if meta_path.stat().st_size > EVENT_BYTES:
                    raise ValueError("metadata too large")
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise ExecutionLogError("RUN_LOG_CORRUPT", "日志元数据不可读") from None
            if (
                not isinstance(meta, dict)
                or meta.get("schema_version") != "1.0"
                or any(
                    type(meta.get(key)) is not bool
                    for key in ("complete", "truncated", "write_error")
                )
                or type(meta.get("last_seq")) is not int
                or not 0 <= meta["last_seq"] <= len(records)
                or type(meta.get("events_lost", 0)) is not int
                or meta.get("events_lost", 0) < 0
                or not isinstance(meta.get("integrity"), str)
                or meta.get("integrity") not in {"ok", "recovered_tail"}
                or meta.get("policy") != run.execution_log_policy.model_dump()
            ):
                raise ExecutionLogError("RUN_LOG_CORRUPT", "日志元数据无效")
            return records, {
                "available": True,
                "policy": run.execution_log_policy.model_dump(),
                "complete": str(run.status)
                in {"completed", "partial", "failed", "cancelled", "interrupted"},
                "integrity": integrity if integrity != "ok" else meta.get("integrity", "ok"),
                "truncated": writer.truncated or meta.get("truncated", False),
                "write_error": writer.write_error or meta.get("write_error", False),
                "last_seq": len(records),
            }

    @staticmethod
    def matches(record, filters):
        return all(
            value is None
            or (
                LEVELS[record["level"]] >= LEVELS[value]
                if key == "level"
                else record.get(key) == value
            )
            for key, value in filters.items()
        )

    def page(self, run, *, limit=100, after_seq=None, before_seq=None, **filters):
        records, meta = self.snapshot(run)
        forward = after_seq is not None
        candidates = (
            [item for item in records if item["seq"] > after_seq]
            if forward
            else [
                item for item in reversed(records) if before_seq is None or item["seq"] < before_seq
            ]
        )
        events, scanned = [], []
        for record in candidates[:SCAN_EVENTS]:
            scanned.append(record["seq"])
            if self.matches(record, filters):
                events.append({key: value for key, value in record.items() if key != "body"})
            if len(events) >= limit:
                break
        return {
            **meta,
            "events": sorted(events, key=lambda item: item["seq"]),
            "next_after_seq": max(scanned) if scanned else after_seq,
            "next_before_seq": min(scanned) if scanned else before_seq,
            "has_more": len(candidates) > len(scanned),
        }
