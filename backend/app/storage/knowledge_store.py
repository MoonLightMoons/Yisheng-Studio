"""Immutable versions; an atomic successful run record is the publication authority."""

import json
import re
from uuid import uuid4

from ..domain.knowledge import KnowledgeBranch, KnowledgeVersion, new_version, validate_order
from ..domain.workflow import WorkflowNodeStatus, WorkflowRunStatus
from .atomic import atomic_write_json
from .audio_group_store import AudioGroupStore, _checked_reader, _linked


class KnowledgeNotFound(FileNotFoundError):
    pass


class KnowledgeStore:
    def __init__(self, projects):
        self.projects = projects

    def root(self, pid, gid):
        groups = AudioGroupStore(self.projects)
        groups.path(pid, gid)
        root = self.projects.project_dir(pid) / "knowledge" / gid
        for path in (root.parent, root):
            if _linked(path) or not path.resolve().is_relative_to(
                self.projects.project_dir(pid).resolve()
            ):
                raise ValueError("知识目录不能使用链接或越界")
        return root

    def path(self, pid, gid, bid, vid=None):
        if not re.fullmatch(r"kbr_[0-9a-f]{32}", bid):
            raise ValueError("知识分支标识无效")
        root = self.root(pid, gid) / bid
        if _linked(root):
            raise ValueError("知识目录不能使用链接")
        if vid is not None and not re.fullmatch(r"kbv_[0-9a-f]{64}", vid):
            raise ValueError("知识版本标识无效")
        path = root / (f"{vid}.json" if vid else "branch.json")
        if _linked(path):
            raise ValueError("知识文件不能使用链接")
        return path

    def read(self, path):
        try:
            with _checked_reader(path) as stream:
                payload = stream.read(8 * 1024 * 1024 + 1)
            if len(payload) > 8 * 1024 * 1024:
                raise ValueError("知识文件过大")
            return json.loads(payload)
        except FileNotFoundError:
            raise KnowledgeNotFound() from None

    def branch(self, pid, gid, bid):
        branch = KnowledgeBranch.model_validate(self.read(self.path(pid, gid, bid)))
        if branch.id != bid or branch.group_id != gid:
            raise ValueError("知识分支不属于当前组")
        return branch

    def branches(self, pid, gid):
        AudioGroupStore(self.projects).load(pid, gid)
        root = self.root(pid, gid)
        branches = []
        for path in sorted(root.glob("kbr_*")):
            try:
                branches.append(self.branch(pid, gid, path.name))
            except KnowledgeNotFound:
                # branch.json is the creation commit point. A prepared genesis
                # without that file must not hide already committed branches.
                continue
        return branches

    def create_branch(self, pid, gid, name):
        group = AudioGroupStore(self.projects).load(pid, gid)
        branch = KnowledgeBranch(id="kbr_" + uuid4().hex, group_id=gid, name=name.strip())
        version = new_version(
            group_id=gid,
            branch_id=branch.id,
            group_audio_ids=group.audio_ids,
            items=[],
            origin="genesis",
        )
        self.write_version(pid, version)
        atomic_write_json(self.path(pid, gid, branch.id), branch.model_dump(mode="json"))
        return branch, version

    def write_version(self, pid, version):
        version = KnowledgeVersion.model_validate(version)
        path = self.path(pid, version.group_id, version.branch_id, version.id)
        if path.exists():
            if self.read(path) != version.model_dump(mode="json"):
                raise ValueError("不可变知识版本已存在且内容不一致")
            return
        atomic_write_json(path, version.model_dump(mode="json"))

    def load(self, pid, gid, bid, vid, *, check_order=True):
        self.branch(pid, gid, bid)
        version = KnowledgeVersion.model_validate(self.read(self.path(pid, gid, bid, vid)))
        if (version.group_id, version.branch_id, version.id) != (gid, bid, vid):
            raise ValueError("知识版本不属于当前分支")
        if version.origin == "agent":
            run = self.projects.load_workflow_run(
                pid, version.source_audio_id, version.source_run_id
            )
            expected = {
                "version_id": vid,
                "branch_id": bid,
                "group_id": gid,
                "digest": version.digest,
                "checkpoint_sha256": version.source_checkpoint_sha256,
            }
            if (
                run.status != WorkflowRunStatus.COMPLETED
                or run.knowledge_publications.get(version.source_node_id) != expected
            ):
                raise KnowledgeNotFound()
            record = next((r for r in run.nodes if r.node_id == version.source_node_id), None)
            if (
                record is None
                or record.status != WorkflowNodeStatus.COMPLETED
                or not record.checkpoint
                or record.checkpoint.get("sha256") != version.source_checkpoint_sha256
            ):
                raise KnowledgeNotFound()
        if check_order:
            group = AudioGroupStore(self.projects).load(pid, gid)
            validate_order(version.group_audio_ids, group.audio_ids)
        return version

    def versions(self, pid, gid, bid):
        self.branch(pid, gid, bid)
        values = []
        for path in self.path(pid, gid, bid).parent.glob("kbv_*.json"):
            try:
                values.append(self.load(pid, gid, bid, path.stem, check_order=False))
            except KnowledgeNotFound:
                continue
        return sorted(values, key=lambda v: (v.created_at, v.id), reverse=True)
