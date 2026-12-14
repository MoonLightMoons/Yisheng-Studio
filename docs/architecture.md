# 课程版混合架构

启动与 IDEA 配置见[课程版说明](deployment.md)。

## 职责

```mermaid
flowchart LR
    U[Vue 课程界面] -->|JWT| J[Java 业务 API]
    J --> D[(MySQL)]
    J --> F[素材文件]
    J -->|服务认证与冻结执行请求| P[Python 执行服务]
    P --> M[ASR / LLM / Agent]
    P --> R[运行快照 / 日志 / 字幕产物]
    R --> J
```

Java 管理身份和业务资源，Python 管理实际执行。前端不接触 Python 内部令牌，执行服务不直接读写业务 MySQL。Java 中的状态是执行状态投影；Python 的队列、运行记录和产物是执行事实。

素材在 Java 中取得所属项目、源语言、文件名和摘要；执行前按稳定 ID 将需要的内容物化到 Python。Python 的项目及组文件仅服务执行，课程用户不能通过它们创建另一套业务记录。

## 权限

| 操作 | USER | ADMIN |
| --- | --- | --- |
| 创建项目、上传素材、维护音频组 | 自有资源 | 自有资源 |
| 查看其他用户项目、任务及文件 | 不允许 | 不自动允许 |
| 查看已发布工作流 | 允许 | 允许 |
| 创建、修改、发布或停用工作流 | 不允许 | 允许 |
| 编辑节点、连线、配置及服务密钥 | 不允许 | 允许 |
| 选择已发布版本并绑定自有资源执行 | 允许 | 允许 |
| 查看日志、取消和下载结果 | 自有执行 | 自有执行 |

公开注册固定为普通用户。管理员创建使用显式本机工具和外部秘密，不提供公开提权接口，不将已有普通账号自动提升。

前端的只读画布保留查看、平移和缩放。资源绑定放在运行表单；它不修改工作流图，不进入图撤销栈。API 和服务层校验角色及完整资源归属，不能通过构造 HTTP 请求绕过。

## 工作流与执行

工作流草稿仅供管理员编辑。发布版本记录确定的节点图、连接凭据版本与资源绑定描述；已有版本保持不可变。普通用户提交版本号及资源绑定，由服务端生成执行请求，不提交图或凭据。

节点类型、端口兼容和合法配置仍来自 Python 能力目录及验证。相同协议的新模型通过管理员修改模型节点接入；Java 和 Vue 不增加服务商或节点类型的重复白名单。

Java 在调用内部服务前保存执行意图。网络中断时用原执行 ID 对账或重放，不能换 ID 自动重提。Python 按相同 ID 和完整请求摘要拒绝不同内容，沿原有 BatchManager 展开和调度；重启后将未完成运行标为 interrupted，不自动续跑模型调用。

组背景属于用户资源数据，可以经管理员图中明确连线参与上下文。普通用户不能借绑定字段替换模型地址、密钥、执行参数或图结构。真实 Key 不出现在业务响应、执行日志和前端通用状态中。

## 登录与任务执行

```mermaid
sequenceDiagram
    participant U as 课程界面
    participant J as Java API
    participant D as MySQL
    participant P as Python 执行器
    U->>J: 提交用户名与密码
    J->>D: 查询用户状态与密码摘要
    J-->>U: BCrypt 校验通过后签发 JWT
    U->>J: 携带 JWT、版本和资源绑定提交任务
    J->>J: 验证身份、发布状态和资源归属
    J->>D: 保存执行意图
    J->>P: 使用内部令牌提交执行 ID 与冻结请求
    P-->>J: 返回批次状态
    J-->>U: 返回执行编号
    U->>J: 查询进度或下载字幕
    J->>P: 核验归属后获取状态或产物
    P-->>J: 返回状态或文件
    J-->>U: 显示进度或提供下载
```

课程界面仅在内存中保存 JWT，刷新后需要重新登录。管理员禁用普通账号后，该账号的下一次请求会被拒绝。审计范围见[管理接口](api.md#管理接口)。

## 数据关系

```mermaid
erDiagram
    VT_USER ||--o{ VT_PROJECT : owns
    VT_PROJECT ||--o{ VT_ASSET : contains
    VT_PROJECT ||--o{ VT_AUDIO_GROUP : contains
    VT_AUDIO_GROUP ||--o{ VT_AUDIO_GROUP_ITEM : orders
    VT_ASSET ||--o{ VT_AUDIO_GROUP_ITEM : referenced
    VT_USER ||--o{ VT_WORKFLOW : maintains
    VT_WORKFLOW ||--o{ VT_WORKFLOW_VERSION : publishes
    VT_PROJECT ||--o{ VT_EXECUTION : submits
    VT_WORKFLOW_VERSION ||--o{ VT_EXECUTION : freezes
```

用户密码只存 BCrypt 摘要；数据库/JWT/内部服务令牌保存在忽略的本机配置中。音频和输出文件不作为 MySQL BLOB 保存。历史发布版本及执行引用不能通过删除草稿而失效。

## 与原版的关系

显式课程模式连接 Java；原 standalone Vue/Python 模式保持原 API 和文件存储行为。课程版使用独立素材与执行数据目录，不读取原工作目录的 data。原有 4.0 图、ASR、Agent、双语字幕和日志算法继续复用；这不代表这些算法已经改写为 Java。

Java 公开接口见 [COURSE_API](api.md)，Python 内部接口见 [COURSE_INTERNAL_API](internal-api.md)。音频组 UUID 在服务边界集中转换，不复制节点名单；资源绑定字段由目录声明派生。上传格式与大小读取执行服务策略，Java 另保留自己的上传上限。

课程界面支持音频组和单音频绑定；历史语料与知识基线的高级选择暂未接入，不能以空值或最新版本替代。原 Python standalone 的这些功能仍保留。当前没有刷新令牌、服务端登出撤销、角色变更入口或课程版节点重跑入口，不能将原版所有界面能力等同于课程版已开放。
