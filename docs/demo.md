# 离线演示

首次运行请按[部署指南](deployment.md)安装依赖，在仓库根目录执行 `pwsh ./start.ps1 -Demo`。脚本会创建隔离环境，自动完成一次模拟识别。已有运行结果时，无须重新提交任务。

1. 使用终端提示的普通用户登录，打开演示项目，查看素材和音频组。
2. 打开已完成的运行，核对日志和时间轴，下载 ZIP 并检查 SRT。
3. 退出后使用演示管理员登录，查看工作流库中的已发布版本、用户列表与操作审计。
4. 结束后在仓库根目录执行 `pwsh ./stop.ps1`。

## 在已有隔离环境中单独运行脚本


推荐从仓库根目录运行 `pwsh ./start.ps1 -Demo`。首次准备环境和停止命令见[课程启动说明](../docs/deployment.md)。下文提供手动调用演示程序的方法。

在已启动 Java、MySQL 和 Python 执行器的本机隔离课程实例运行。使用独立课程数据库、独立执行器目录和预先创建的 ADMIN 账号。运行需要 Python 3 标准库，合成音频和 Mock 识别均在本机完成。

在 PowerShell 将该管理员的用户名设置到 `COURSE_DEMO_USER`，并通过密码输入框设置 `COURSE_DEMO_PASSWORD`。在仓库根目录执行以下命令。

```powershell
$env:COURSE_DEMO_USER = 'your_demo_admin'
$env:COURSE_DEMO_PASSWORD = Read-Host -MaskInput '隔离实例管理员密码'
try {
    uv run --project backend --locked --no-dev --inexact python -s backend-java/tools/demo.py --url http://127.0.0.1:19840
} finally {
    Remove-Item Env:COURSE_DEMO_PASSWORD
}
```

脚本通过 Java API 注册随机普通账号，使用管理员发布「音频输入 → Mock 语音识别 → 文本输出」工作流，再以普通账号上传八秒合成 WAV、创建分组、提交执行并下载结果。成功时输出项目、工作流和执行 ID，以及本地 ZIP 路径。脚本检验 ZIP 的 CRC 和 SRT 中预期的日语文本及时间码。管理员密码、普通账号临时密码和令牌只在本次进程中使用。

- `--url` 为本机 Java 服务根地址，默认 `http://127.0.0.1:19840`。
- `--timeout` 为轮询执行完成的最长等待秒数，默认 90。
- `--output` 可指定一个尚不存在的 ZIP 路径，默认在当前目录创建 `course-demo-<随机后缀>.zip`。
- `--account-dir` 可指定私有目录以保存新建普通账号的登录信息。单独调用默认不保存，一键演示使用 `backend-java/.local/demo`。

演示数据会保留在隔离实例，可用打印的 ID 定位。失败以非零状态码退出，已创建的资源仍可用于排查。
