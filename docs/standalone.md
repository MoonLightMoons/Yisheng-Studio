# VoiceTransl 独立模式

独立模式由 Vue 直接访问 Python，适合在本机编辑工作流、选择历史语料、管理知识版本和从节点重跑。它与[课程版](deployment.md)的账号、发布版本和素材分开。首次使用可导入[示例工作流](../examples/workflows/README.md)，再按[工作流指南](workflow.md)补充模型与素材。

## 开发环境

- uv，默认使用 Python 3.12，虚拟环境位于 `backend/.venv`。
- Node.js 24 与 npm；依赖使用 `frontend/package-lock.json` 安装。
- 当前 Web 骨架不需要下载本地模型、FFmpeg、llama.cpp 或桌面端依赖。

从仓库根目录进入后端目录，安装锁定的运行和开发依赖。

```text
cd backend
uv sync --locked
```

在 `frontend/` 安装前端依赖：

```text
npm ci
```

Windows PowerShell 下如 `npm` 被脚本执行策略阻止，使用 `npm.cmd` 执行本文的 npm 命令。

## 启动

在两个独立终端手动启动服务。后端命令从 `backend/` 执行，保持单进程、单 worker：

```text
uv run --locked --no-dev --inexact python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

前端命令从 `frontend/` 执行：

```text
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

- 页面：[http://127.0.0.1:5173](http://127.0.0.1:5173/)
- API 健康检查：[http://127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health)
- API 交互文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

主页点击连接状态可设置其他后端，测试成功后保存并刷新；支持服务根地址和带前缀的 `/api/v1` 地址。地址仅保存在当前浏览器，恢复默认继续使用部署配置或 Vite 代理。本机前端跨源访问默认可用；其他前端域须在后端配置 `app.cors_origins` 或 `VOICETRANSL_CORS_ORIGINS`，例如 `https://ui.example.com`。

Vite 默认将 `/api` 代理到 `http://127.0.0.1:8000`。手动更换后端端口时，在前端终端设置服务端环境变量 `VOICETRANSL_DEV_BACKEND_PORT`。若浏览器曾手动保存后端地址，应在主页连接设置中同步修改或恢复默认代理。上述是本机开发启动方式，不是生产部署方案，不应直接暴露到公网。多 worker 会产生独立的内存调度器，当前不支持。

## 配置与数据

服务配置位于 `config/app.yaml`；可通过 `VOICETRANSL_CONFIG` 指定另一配置文件。默认数据目录是仓库根目录的 `data/`，可用 `VOICETRANSL_DATA_DIR` 覆盖。环境变量中的相对数据路径按启动工作目录解析，建议使用绝对路径。

项目、音频、图修订、运行快照和产物由后端保存在文件系统，不依赖数据库。历史数据不随源码清理删除或自动迁移。`data/`、`scripts/` 和个人 `.codex/` 配置不入库，也不要提交密钥或本机环境文件。

## 验证

从 `backend/` 执行：

```text
uv run --locked python -m pytest -q
uv run --locked ruff check app tests
uv run --locked ruff format --check app tests
```

从 `frontend/` 执行：

```text
npm test -- --run
npm run build
```

测试及构建在本地运行。Windows 缺少创建符号链接权限时，相关测试会跳过，这些用例需要具备相应权限后另行验证。
