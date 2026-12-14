"""Run a synthetic subtitle demo against an isolated local course deployment."""

import argparse
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import struct
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4
import wave
from zipfile import BadZipFile, ZipFile


class DemoError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CourseApi:
    def __init__(self, root):
        # Keep local credentials off proxies and stop redirects before sending them elsewhere.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.root = root + "/api/v1"

    def request(self, method, path, *, token=None, body=None, multipart=None, binary=False):
        headers = {"Accept": "application/zip" if binary else "application/json"}
        data = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if multipart is not None:
            headers["Content-Type"], data = multipart
        elif body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")

        request = Request(self.root + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=20) as response:
                limit = 8 * 1024 * 1024 if binary else 2 * 1024 * 1024
                payload = response.read(limit + 1)
            if len(payload) > limit:
                raise DemoError(f"{method} {path} 响应超出演示数据大小")
        except HTTPError as error:
            with error:
                raise DemoError(f"{method} {path} 返回 HTTP {error.code}") from None
        except (URLError, TimeoutError):
            raise DemoError(f"{method} {path} 无法访问本机 Java API") from None

        if binary:
            return payload
        try:
            envelope = json.loads(payload)
            if envelope.get("code") == "OK":
                return envelope["data"]
        except (ValueError, AttributeError, KeyError):
            pass
        raise DemoError(f"{method} {path} 返回了无效的 API 响应")

    def login(self, username, password, expected_role):
        session = self.request("POST", "/auth/login", body={"username": username, "password": password})
        if session["user"]["role"] != expected_role or not session.get("accessToken"):
            raise DemoError(f"登录账户应具有 {expected_role} 角色")
        return session["accessToken"]


def synthetic_audio():
    buffer = io.BytesIO()
    rate = 16_000
    # Eight seconds of a low-volume synthetic tone, PCM16 mono.
    second = b"".join(
        struct.pack("<h", round(2000 * math.sin(2 * math.pi * 440 * frame / rate)))
        for frame in range(rate)
    )
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(second * 8)
    return buffer.getvalue()


def upload_parts():
    boundary = "demo-" + uuid4().hex
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="sourceLanguage"\r\n\r\nja\r\n'
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="synthetic.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    )
    return (
        f"multipart/form-data; boundary={boundary}",
        prefix.encode("ascii") + synthetic_audio() + f"\r\n--{boundary}--\r\n".encode("ascii"),
    )


def graph_node(node_id, kind, x, **config):
    return {"id": node_id, "type": kind, "position": {"x": x, "y": 0}, "config": config}


def graph_edge(source, target, port):
    return {"id": f"{source}-{target}", "source": source, "target": target,
            "source_port": port, "target_port": port}


def publish_workflow(api, token, suffix):
    workflow = api.request("POST", "/workflows", token=token, body={"name": f"离线字幕演示 {suffix}"})
    path = f"/workflows/{workflow['id']}"
    print(f"创建工作流 {workflow['id']}", flush=True)
    draft = api.request("GET", path + "/graph", token=token)
    graph = {
        "schema_version": "4.0",
        "nodes": [
            graph_node("input", "audio_input", 0),
            graph_node("recognition", "asr", 300),
            graph_node("subtitles", "text_output", 600, format="srt"),
        ],
        "edges": [
            graph_edge("input", "recognition", "audio"),
            graph_edge("recognition", "subtitles", "transcript"),
        ],
    }
    result = api.request("POST", path + "/validate", token=token, body=graph)
    if not result.get("valid"):
        errors = result.get("errors", [])
        codes = ", ".join(
            str(item.get("code", "UNKNOWN")) for item in errors if isinstance(item, dict)
        )
        raise DemoError("演示工作流图校验失败" + (f" ({codes})" if codes else ""))
    api.request("PUT", path + "/graph", token=token, body={**graph, "expected_revision": draft["revision"]})
    metadata = api.request("GET", path, token=token)
    published = api.request("POST", path + "/publish", token=token, body={"revision": metadata["revision"]})
    binding = next((item for item in published["bindings"] if item["node_id"] == "input"), None)
    if not binding or "group_id" not in binding["keys"]:
        raise DemoError("发布版本缺少音频输入的分组绑定")
    print(f"发布工作流版本 {published['version']}", flush=True)
    return workflow["id"], published["version"]


def wait_for_completion(api, token, path, timeout):
    end = time.monotonic() + timeout
    last_status = None
    while time.monotonic() < end:
        run = api.request("GET", path, token=token)
        status = run["status"]
        if status != last_status:
            print(f"执行状态 {status}", flush=True)
            last_status = status
        if status == "completed":
            return
        if status in {"partial", "failed", "cancelled", "interrupted"}:
            raise DemoError(f"执行以 {status} 结束，可在项目运行记录查看详情")
        time.sleep(min(0.5, max(0, end - time.monotonic())))
    raise DemoError(f"等待执行完成超时（{timeout} 秒）")


def verify_subtitles(archive):
    with ZipFile(io.BytesIO(archive)) as bundle:
        entries = bundle.infolist()
        if sum(entry.file_size for entry in entries) > 8 * 1024 * 1024:
            raise DemoError("ZIP 解压内容超出演示数据大小")
        if bundle.testzip() is not None:
            raise DemoError("下载 ZIP 的 CRC 校验失败")
        subtitles = [entry for entry in entries if entry.filename.lower().endswith(".srt")]
        if len(subtitles) != 1 or subtitles[0].file_size > 64 * 1024:
            raise DemoError("ZIP 中应有一份小型 SRT 文件")
        contents = bundle.read(subtitles[0]).decode("utf-8-sig")

    expected = "こんにちは。"
    timecode = r"(?m)^00:00:00,000 --> 00:00:02,500\s*$"
    if not re.search(timecode, contents) or expected not in contents:
        raise DemoError("SRT 缺少预期的 Mock 字幕及时间码")
    return subtitles[0].filename


def run_demo(options, admin_name, admin_password):
    api = CourseApi(options.url)
    admin = api.login(admin_name, admin_password, "ADMIN")
    suffix = uuid4().hex[:12]
    username = f"demo_{suffix}"
    password = secrets.token_urlsafe(24)
    new_user = api.request("POST", "/auth/register", body={"username": username, "password": password})
    if new_user["role"] != "USER":
        raise DemoError("演示注册账户应具有 USER 角色")
    user = api.login(username, password, "USER")
    if options.account_dir:
        account = options.account_dir / f"{username}.json"
        with account.open("x", encoding="utf-8") as file:
            json.dump({"username": username, "password": password}, file)
        print(f"普通演示账号保存在 {account}", flush=True)
    print(f"注册演示用户 {username}", flush=True)
    workflow, version = publish_workflow(api, admin, suffix)

    project = api.request("POST", "/projects", token=user, body={"name": f"离线演示项目 {suffix}"})
    project_path = "/projects/" + project["id"]
    print(f"创建项目 {project['id']}", flush=True)
    asset = api.request("POST", project_path + "/assets", token=user, multipart=upload_parts())
    group = api.request("POST", project_path + "/audio-groups", token=user, body={
        "name": "合成音频组",
        "mode": "independent",
        "assetIds": [asset["id"]],
    })
    request_id = str(uuid4())
    print(f"提交组 {group['id']} 的执行 {request_id}", flush=True)
    run = api.request("POST", project_path + "/executions", token=user, body={
        "workflowId": workflow,
        "version": version,
        "bindings": {"input": {"group_id": group["id"]}},
        "requestId": request_id,
    })
    run_path = project_path + "/executions/" + run["id"]
    wait_for_completion(api, user, run_path, options.timeout)
    archive = api.request("GET", run_path + "/download", token=user, binary=True)
    verified = verify_subtitles(archive)
    output = options.output or Path(f"course-demo-{suffix}.zip")
    with output.open("xb") as file:
        file.write(archive)
    print(f"ZIP 校验通过，已验证 {verified}")
    print(f"下载文件 {output.resolve()}")


def main():
    parser = argparse.ArgumentParser(description="在本机隔离课程实例上执行离线字幕演示")
    parser.add_argument("--url", default="http://127.0.0.1:19840", help="Java 服务根地址")
    parser.add_argument("--timeout", type=int, default=90, help="等待执行完成的最大秒数")
    parser.add_argument("--output", type=Path, help="输出 ZIP 路径，要求文件尚不存在")
    parser.add_argument("--account-dir", type=Path, help="在指定私有目录中保存本次普通用户登录信息")
    options = parser.parse_args()
    try:
        root = urlsplit(options.url)
        valid_url = (
            root.scheme in {"http", "https"}
            and root.hostname in {"127.0.0.1", "::1", "localhost"}
            and root.username is None and root.password is None
            and root.path in {"", "/"} and not root.query and not root.fragment
            and root.port != 0
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        parser.error("--url 应为本机 Java 根地址且不含 /api/v1")
    options.url = options.url.rstrip("/")
    if options.timeout < 1:
        parser.error("--timeout 应为正整数")
    if options.output is not None and options.output.exists():
        parser.error("--output 已存在")
    admin_name = os.getenv("COURSE_DEMO_USER")
    admin_password = os.getenv("COURSE_DEMO_PASSWORD")
    if not admin_name or not admin_password:
        parser.error("请在环境中提供 COURSE_DEMO_USER 和 COURSE_DEMO_PASSWORD")
    try:
        run_demo(options, admin_name, admin_password)
    except DemoError as error:
        print(f"演示失败：{error}", file=sys.stderr)
        return 1
    except (BadZipFile, UnicodeError):
        print("演示失败：下载内容不是有效的 UTF-8 字幕 ZIP", file=sys.stderr)
        return 1
    except OSError:
        print("演示失败：读取响应或写入 ZIP 时发生 I/O 错误", file=sys.stderr)
        return 1
    except (KeyError, TypeError, AttributeError):
        print("演示失败：服务响应缺少演示需要的字段", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
