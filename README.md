# 译声工坊 · Yisheng Studio

译声工坊是一款面向多集音频的语音翻译与字幕制作平台。管理员在画布上连接语音识别、翻译、审校和字幕输出节点，发布工作流版本。普通用户上传音频，按章节分组，选择已发布的版本运行，最后下载整组字幕。

[快速演示](#快速演示) · [部署说明](docs/java_web.md) · [接口说明](backend-java/COURSE_API.md) · [系统架构](docs/java_python_architecture.md)

## 从音频到双语字幕

以日语广播剧为例，把同一章的音频按剧情顺序放进连续组，在组背景中填写人物称呼和已知设定。管理员将背景与翻译要求拼接后接入翻译节点，识别结果同时送往翻译和字幕组合节点。

```mermaid
flowchart LR
    A[音频组] --> B[语音识别]
    B --> C[Agent 翻译]
    D[组背景与翻译要求] --> C
    B -->|第一路原文| E[字幕组合]
    C -->|第二路译文| E
    E --> F[导出双语 SRT]
```

- **字幕顺序**由两路输入决定。交换连线即可让译文显示在上方。两路字幕按片段编号和时间对齐。
- **翻译方式**可选直接调用大语言模型，或由 Agent 分批分析、翻译和审校。实质错误触发局部修正，措辞偏好单独列为润色建议。
- **连续剧情**按组内顺序执行，前一项成功后再处理下一项。独立音频也可以批量运行。
- **运行记录**保存工作流版本、输入快照和节点日志，支持取消任务、查看执行结果和下载 ZIP。

## 快速演示

在 Windows 上准备 PowerShell 7.4 或更高版本、JDK 21、Node.js 20+、npm、Python 3.12+、可用的 `wslc` 和本地 `mysql:8.0.43` 镜像。仓库包含 Maven Wrapper。首次安装依赖和构建时可能需要联网。

从仓库根目录打开 PowerShell，执行以下命令。

```powershell
py -3.12 -m venv backend/.venv
$env:COURSE_PYTHON = (Resolve-Path backend/.venv/Scripts/python.exe).Path
& $env:COURSE_PYTHON -m pip install ./backend
pwsh ./start.ps1 -Demo
```

启动后打开 [译声工坊](http://127.0.0.1:5181)。演示脚本会在独立数据库中创建账号、发布工作流、上传 8 秒合成音频，并检查下载的 ZIP 和 SRT 时间码。演示使用固定的模拟识别结果，无需模型密钥，适合验证业务流程。真实翻译需要另行配置语音识别和语言模型服务。

| 登录身份 | 登录信息 | 可以查看的内容 |
| --- | --- | --- |
| 普通用户 | 终端提示的 `backend-java/.local/demo/demo_*.json` | 本次演示项目、音频组、运行结果和字幕下载 |
| 管理员 | 用户名 `demo_admin`，密码在 `backend-java/.local/demo/admin.txt` | 工作流库、版本、用户状态和审计日志 |

演示完成后运行 `pwsh ./stop.ps1`。再次演示可用 `pwsh ./start.ps1 -Demo -SkipBuild`。不带 `-Demo` 启动时使用业务库，首次创建管理员请参阅[部署说明](docs/java_web.md)。

## 系统组成

| 目录 | 技术 | 职责 |
| --- | --- | --- |
| `frontend/` | Vue 3、TypeScript、Pinia、Vite | 节点画布、素材库、运行与管理界面 |
| `backend-java/` | Java 21、Spring Boot 3、MyBatis-Plus、jjwt、BCrypt | 认证授权、资源归属、工作流发布、任务提交和操作审计 |
| `backend/` | Python、FastAPI | 工作流校验、批次调度、模型调用、字幕合成与导出 |
| `database/` | MySQL 8 | 用户、项目、素材、音频组、工作流版本、执行记录和审计表 |

课程版浏览器只访问 Java API。Java 检查角色和资源归属，再通过内部令牌调用 Python 服务。管理员可以发布工作流和管理账号，但不能直接查看其他用户的私有项目。运行服务默认仅监听本机。请勿公开 `backend-java/.local/`、`data/`、模型密钥或诊断日志。

## 文档

- [业务接口](backend-java/COURSE_API.md) · [管理接口](backend-java/ADMIN_API.md) · [本机 Knife4j](http://127.0.0.1:8080/doc.html)
- [模型与连接](docs/node_connections.md) · [Agent 翻译](docs/agent_translation.md) · [执行日志](docs/execution_logs.md)
- [离线演示脚本](backend-java/DEMO.md) · [独立模式](docs/standalone.md) · [开发记录](docs/roadmap.md)

独立模式保留 VoiceTransl 的 Python 与 Vue 工作流。课程版目前尚未开放历史语料选择、跨批次知识版本绑定和节点级重跑入口。

## 来源与许可

本项目基于 [shinnpuru/VoiceTransl](https://github.com/shinnpuru/VoiceTransl) 的项目历史继续开发，早期实现涉及 [GalTransl](https://github.com/xd2333/GalTransl)。感谢 [shinnpuru](https://github.com/shinnpuru)、[MurthiNext](https://github.com/MurthiNext) 和其他上游贡献者。节点交互设计参考了 [ComfyUI](https://github.com/Comfy-Org/ComfyUI)。

本仓库从 Web 版开发阶段整理提交历史，未收录旧桌面程序和随附媒体。历史中的提交身份已统一，原项目贡献归原作者所有。课程版的代码、测试及文档开发使用了 OpenAI Codex 辅助。

项目沿用 [GNU 通用公共许可证第三版（GPLv3）](LICENSE)。
