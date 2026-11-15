# Java Web 课程版

课程版在 `course/java-web` 分支的独立工作目录开发。第一阶段提供 Java 后端、真实 MySQL 和用户认证；原 Python/Vue 工作流保留作参考，目前尚未通过 Java API 调用。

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

`backend-java/pom.xml` 是独立 Maven 工程，不依赖 Python 或原前端构建。`database/001_user.sql` 保存用户表 DDL，使用 `CREATE TABLE IF NOT EXISTS`，不删除或重置原表。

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
| 后续课程前端允许来源 | `http://localhost:5181`、`http://127.0.0.1:5181` |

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

2026-11-15 验收：33 项 Java 测试全部通过，Maven 打包成功；打包 Jar 的真实 HTTP 注册/登录/鉴权、MySQL 停机 503 与恢复、数据库及 Java 重启后的账户持久化通过。ego-browser 原生操作验证 Knife4j 文档及发送请求；共享 IDEA 配置完成 XML 检查，尚未操作 IDEA 图形界面。源码候选和 Jar 均未发现本机秘密。

课程改动只提交在 `course/java-web`；Python `main` 工作目录和服务保持独立。不把 `.local/`、`target/`、IDEA 私有设置、数据库数据或运行日志提交。按独立可验收功能创建提交；完成课程阶段后再决定是否合并，不自动推送或改写历史。

## 后续接入

下一阶段由 Java 管理项目、素材、权限和任务，先明确 HTTP 执行契约，再决定暂时调用 Python 执行层或逐步改写。业务 DTO 不直接依赖 Python 内部类和文件布局，便于后续替换执行器。本阶段不能视为整个音频工作流已 Java 化，也不代表课程教师已认可 Python 协作。
