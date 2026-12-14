# Java Web 课程版

课程版产品名为“译声工坊”（Yisheng Studio），用于课程界面及课程设计报告。课程版基于 VoiceTransl 的 Web 工作流继续开发；上游来源与许可证见 [README](../README.md#来源与许可)。工程目录、代码包、数据库与存储键仍使用既有技术标识，原 standalone 界面保留 VoiceTransl 名称。

课程版在 `course/java-web` 分支的独立工作目录开发。教师已确认可以使用 Python：Java 管理认证、项目、素材、音频组、工作流发布和执行提交，Python 负责识别、翻译与实际调度，Vue 课程入口只访问 Java。职责及权限见[混合架构](java_python_architecture.md)。

## 一键演示

在 Windows PowerShell 7.4 以上版本进入仓库根目录。准备 JDK 21、Node.js 20+、npm、Python 3.12+、可用的 WSLC 和本地 `mysql:8.0.43` 镜像。首次安装 Python 依赖可执行以下命令。已有完整环境时可直接将 `COURSE_PYTHON` 指向解释器。

```powershell
py -3.12 -m venv backend/.venv
$env:COURSE_PYTHON = (Resolve-Path backend/.venv/Scripts/python.exe).Path
& $env:COURSE_PYTHON -m pip install ./backend
pwsh ./start.ps1 -Demo
```

第一次构建可能需要网络下载 Maven 和 npm 依赖。脚本检查环境，构建 Java JAR 和课程前端，启动课程 MySQL、Python 执行器、Java API 和本机 Vite 预览，并通过前端代理检查 API。浏览器打开 `http://127.0.0.1:5181`。本地演示使用模拟识别，无需付费模型。准备好依赖和构建产物后，可用 `pwsh ./start.ps1 -Demo -SkipBuild` 离线重复演示。

演示库 `voicetransl_course_demo` 与业务库、测试库分开。每次演示保留新建的普通账号、项目、发布版本和字幕 ZIP。在 `backend-java/.local/demo/` 中，`admin.txt` 保存 `demo_admin` 密码，最新生成的 `demo_*.json` 保存本轮普通账号和密码。以普通账号打开演示项目查看结果，以管理员身份打开工作流库、用户管理和审计日志。请保护整个 `.local` 目录，不要随作业或源代码分发。更多细节见[离线演示](../backend-java/DEMO.md)。

| 操作 | 仓库根目录命令 |
| --- | --- |
| 检查环境 | `pwsh ./check-env.ps1` |
| 单独打包 | `pwsh ./build.ps1` |
| 启动业务环境并补建缺少的表 | `pwsh ./start.ps1` |
| 在业务环境首次创建管理员 | `pwsh ./backend-java/tools/bootstrap-admin.ps1 -Username course_admin -SkipBuild` |
| 停止本入口启动的服务 | `pwsh ./stop.ps1` |

启动参数 `-ApiPort`、`-ExecutorPort`、`-WebPort` 可更换本机端口。重复启动会被拒绝。停止前请等待任务结束，再执行停止命令。脚本核对进程编号、启动时间和程序路径，只停止本次启动的数据库，保留数据卷。启动异常时检查 `backend-java/.local/*.log*`。日常开发也可按后文逐项启动。

## 查询与审计

项目按名称和日期筛选，素材按文件名、源语言和格式筛选，工作流按名称、发布状态和日期筛选，执行记录按工作流名称、状态和日期筛选。各条件取交集，服务端在用户可见范围内统计总数并分页。详见[业务接口](../backend-java/COURSE_API.md)。

管理员可按名称、角色及状态查询用户，启用或禁用普通账户。禁用后已有 JWT 在下一次请求即被拒绝，重新启用后仍在有效期内的令牌可继续使用。MVC 拦截器记录控制器请求的身份、路由模板、状态和耗时，异步请求仅记录一次。安全过滤器提前拒绝的请求不在记录范围内。审计查询支持操作者、方法和 HTTP 状态码组合过滤。详见[管理接口](../backend-java/ADMIN_API.md)。

## 工程和环境

| 项目 | 当前配置 |
| --- | --- |
| Java | 21，Windows 本机运行 |
| Spring Boot | 3.5.16 |
| Maven | Wrapper 3.9.16，无需安装全局 Maven |
| 数据访问 | MyBatis-Plus 3.5.18、MySQL Connector/J |
| 数据库 | MySQL 8.0.43，PowerShell 调用 `wslc` |
| 认证 | jjwt 0.13.0，HS256 Access Token；BCrypt 密码摘要 |
| 接口文档 | Knife4j 4.5.0、springdoc 2.8.17 |

Knife4j 使用官方 `knife4j-openapi3-ui`，OpenAPI 由 springdoc 提供；旧 Knife4j starter 的增强类与当前 springdoc 存在二进制不兼容，不引入该 starter。

`backend-java/pom.xml` 是独立 Maven 工程，构建不依赖 Python 或前端。执行音频工作流时需要独立 Python 服务。`database/001_user.sql`、`002_business.sql`、`003_audit.sql` 分别保存认证、业务和审计表，初始化不删除或重置原表。

本机服务分配如下，课程版启动工具不操作原 Python 服务：

| 用途 | 地址或资源 |
| --- | --- |
| Java API | `http://127.0.0.1:8080` |
| Knife4j | `http://127.0.0.1:8080/doc.html` |
| OpenAPI | `http://127.0.0.1:8080/v3/api-docs` |
| MySQL | `127.0.0.1:3307` |
| 容器 | `voicetransl-course-mysql` |
| 持久卷 | `voicetransl-course-mysql-data` |
| 开发数据库 / 用户 | `voicetransl_course` / `voicetransl_app` |
| 测试数据库 / 用户 | `voicetransl_course_test` / `voicetransl_test` |
| 课程前端 | `http://127.0.0.1:5181` |
| Python 内部执行 | `http://127.0.0.1:8002`，只供 Java 调用 |

数据库遵循用户指定的 `wslc-containers` 技能，通过 Windows PowerShell 的 `wslc` 配置。Java/Maven 继续在 Windows 运行，不使用容器构建 Java。工具验证容器名称、项目和工作目录标签、镜像、端口及数据卷身份，再进行启动、停止或初始化。不会管理其他项目的容器或卷。

## 本机配置与启动

在 PowerShell 中从工作目录运行：

```powershell
Set-Location .
$env:JAVA_HOME = 'C:\Program Files\Zulu\zulu-21'
$env:Path = "$env:JAVA_HOME\bin;$env:Path"
& .\backend-java\tools\configure-local.ps1
& .\backend-java\tools\database.ps1 -Action Status
```

`configure-local.ps1` 在被 Git 忽略的 `backend-java/.local/` 中生成本机数据库密码、JWT 密钥及外置配置。重复执行保留已有文件及秘密，不会替换数据库密码或轮换 JWT。已有环境无需重复配置。

已有课程容器启动及显式初始化：

```powershell
& .\backend-java\tools\database.ps1 -Action Start
& .\backend-java\tools\database.ps1 -Action Initialize
& .\backend-java\tools\start.ps1
```

首次在新机器创建容器，先确认 `wslc version`、`wslc info` 成功，并已安装 `mysql:8.0.43` 镜像；再使用 `-Action Start -Create`。脚本不自动拉取镜像，不接管无主旧卷；身份不符时停止并报错。开发库和测试库分别授权，初始化不会清空数据。

停止数据库使用 `database.ps1 -Action Stop`，保留持久卷。停止 Java 在其终端按 `Ctrl+C`；数据库可以继续供 IDEA 调试使用。不要删除数据卷来解决连接问题。

数据库密码和 JWT 密钥来自 `.local/application.properties`，不是 `src/main/resources`；`config/*.example` 只提供占位示例。Jar 不包含这些本机文件。测试专用配置为 `.local/test.properties`，不允许回退到开发库。

## IDEA

1. 用 IDEA 打开 `backend-java/pom.xml`，选择作为 Maven 项目导入。
2. Project SDK 和 Maven Runner JRE 设为 Java 21；Maven home 选择 Maven Wrapper。
3. 等待 Maven 同步完成，再运行 `Java Course Backend`；`Java Course MySQL Tests` 用于测试。共享配置位于 `backend-java/.run/`。工作目录必须为 `backend-java/`，并加载该目录下 `.local/application.properties`。
4. 确认课程 MySQL 已启动，打开 `/doc.html` 检查接口。

如果 IDEA 没有自动展示共享运行配置，可直接运行 `com.voicetransl.course.JavaWebApplication`，并添加程序参数：

```text
--spring.config.additional-location=file:./.local/application.properties
```

不要把密码复制到可入库的 `.run/*.xml`。本机启动默认只绑定 `127.0.0.1`。需要部署时再为目标环境提供数据库、JWT 密钥、服务绑定地址及明确的 CORS 来源；本机的无 TLS 数据库连接配置不作为服务器部署方案。

## API

统一响应为 `code/message/data`；成功代码为 `OK`。

| 方法与路径 | 认证 | 结果 |
| --- | --- | --- |
| `GET /api/v1/health` | 公开 | 实际查询数据库，正常 200，数据库不可用 503 |
| `POST /api/v1/auth/register` | 公开 | 创建普通用户，201，返回公开用户资料 |
| `POST /api/v1/auth/login` | 公开 | 200，返回 `accessToken/tokenType/expiresIn/user` |
| `GET /api/v1/users/me` | Bearer JWT | 当前活跃用户的公开资料 |

注册示例：

```json
{"username":"student01","password":"your-local-password","displayName":"课程演示"}
```

用户名限 ASCII 字母、数字及下划线，3–32 位，统一保存为小写；数据库唯一约束处理并发重名。密码至少 8 个 Unicode 字符、UTF-8 不超过 72 字节，不去首尾空格，数据库只存 BCrypt。公开请求中的 `role/id/passwordHash/status` 等额外字段被拒绝。

登录后在 Knife4j 的鉴权处设置 Bearer Token，再调用 `/users/me`。Access Token 默认一小时有效，校验算法、签名、issuer、有效期、用户 ID 和数据库中的活跃状态。目前没有 Refresh Token 或服务端退出撤销接口；令牌失效后重新登录。

参数错误为 400，重名为 409，错误凭证或无效 JWT 为 401。响应不包含 SQL、密码摘要或内部异常。API 文档公开，其他未声明公开的路径要求认证。CORS 来源由外部配置显式指定，不接受通配符。

## 验证与 Git

```powershell
& .\backend-java\tools\test.ps1
Set-Location backend-java
.\mvnw.cmd -B -ntp package -DskipTests
```

认证集成测试连接真实专用 MySQL 数据库，不使用 H2。一般测试事务回滚；并发测试只清理自身随机创建的测试用户。测试启动会核验数据库名和账号，误配开发库时直接失败。

2026-11-15 基础阶段验收：33 项 Java 测试全部通过，Maven 打包成功；打包 Jar 的真实 HTTP 注册/登录/鉴权、MySQL 停机 503 与恢复、数据库及 Java 重启后的账户持久化通过。ego-browser 原生操作验证 Knife4j 文档及发送请求；共享 IDEA 配置完成 XML 检查，尚未操作 IDEA 图形界面。源码候选和 Jar 均未发现本机秘密。

同日混合平台阶段：Java 最终 40 项、Python 1225 项/7 跳过、前端 770 项通过，Java 打包和两种前端构建通过。真实 Java/Python/MySQL 验证了双音频 Agent 翻译、双语字幕 ZIP、权限、冻结版本、幂等提交、实际取消断连接及重启后 169 文件原字节保留；ego-browser 原生操作覆盖管理员编辑发布、普通用户上传/建组/运行/下载、只读画布、中英390px和115条日志分页。使用合成音频和本机假模型，未产生付费调用。完整范围见[验收规格](../spec/java-python-course-platform.md)。

2026-11-15 更名与编辑器修复验收：前端 771 项测试及课程构建通过。切换工作流草稿与发布版本时，旧编辑器在新实例创建前清理共享服务，避免覆盖新实例的认证连接；重挂载回归验证 Bearer 请求和编辑权限，真实浏览器切换验证未再出现 401。课程品牌中英切换和 390px 窄屏检查通过。

课程改动只提交在 `course/java-web`；Python `main` 工作目录和服务保持独立。不把 `.local/`、`target/`、IDEA 私有设置、数据库数据或运行日志提交。按独立可验收功能创建提交；完成课程阶段后再决定是否合并，不自动推送或改写历史。

## 课程工作流启动

配置执行服务并创建管理员（用户名显式提供，密码由工具安全读取）：

```powershell
& .\backend-java\tools\configure-executor.ps1
& .\backend-java\tools\bootstrap-admin.ps1 -Username your_admin
```

`configure-executor.ps1` 在 `.local/` 创建匹配的内部令牌并保留现有秘密。`bootstrap-admin.ps1` 只创建新管理员，不提升已有普通账号。管理员没有默认密码。

分别在三个 PowerShell 终端启动：

```powershell
# Python 执行服务，独立数据目录 backend-java/.local/executor-data
& .\backend-java\tools\start-executor.ps1
```

```powershell
# Java 业务服务，数据库须已启动并完成 001/002/003 初始化
& .\backend-java\tools\start.ps1
```

```powershell
Set-Location frontend
$env:VOICETRANSL_DEV_BACKEND_PORT = '8080'
npm.cmd run dev:course -- --host 127.0.0.1 --port 5181 --strictPort
```

管理员登录后在工作流库编辑、校验保存并发布。普通用户注册后创建自己的项目、上传音频及创建音频组，在运行页选择发布版本、绑定自己的组后执行。普通用户不能修改图、上下文、模型或密钥；管理员也不能自动读取其他用户项目。

课程界面提供状态、取消、Agent 报告、日志、节点产物及 ZIP 下载。当前运行表单支持音频组和单音频绑定；历史语料选择、知识分支/版本等高级资源已有只读 API，但课程界面尚未接入选择器，包含这些资源的模板会明确禁用运行。独立 Python 版本保留原完整入口。业务 API 和内部协议分别见 [COURSE_API](../backend-java/COURSE_API.md)、[COURSE_INTERNAL_API](../backend/COURSE_INTERNAL_API.md)。

课程 token 只保存在页面内存，刷新后重新登录。生产前端使用 `npm.cmd run build:course`，API 默认为同源 `/api/v1`；需要跨来源部署时显式配置 `VITE_COURSE_API_BASE_URL` 和 Java CORS。不要将内部执行令牌写入前端变量。
