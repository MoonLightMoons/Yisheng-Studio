# 管理接口

所有接口要求 ADMIN Bearer JWT。分页参数 `limit` 默认 20、范围 1–100，`offset` 默认 0、最小 0。成功响应使用 `{code,message,data}`，分页数据为 `{items,total,limit,offset}`。

| 接口 | 参数 | 响应 |
| --- | --- | --- |
| `GET /api/v1/admin/users` | `username`（用户名片段，忽略大小写）、`role`（`USER` 或 `ADMIN`）、`status`（`ACTIVE` 或 `DISABLED`）、分页 | 用户项包含 `id,username,displayName,role,status,createdAt` |
| `PUT /api/v1/admin/users/{id}/status` | JSON `{"status":"DISABLED"}` 或 `{"status":"ACTIVE"}` | 更新后的用户 |
| `GET /api/v1/admin/audit-logs` | `username`（用户名片段，忽略大小写）、`method`（HTTP 方法）、`status`（精确 HTTP 状态码）、分页 | 审计项包含 `id,userId,username,method,route,status,durationMs,createdAt` |

用户及审计列表按 ID 降序返回。未知用户返回 404。对自己的账号或任一管理员账号写入状态返回 403。重复设置普通用户的当前状态成功返回。禁用后，既有令牌在下一次请求时被拒绝，且无法登录。重新启用后，尚在有效期内的令牌可以重新使用。

审计记录覆盖进入 MVC 控制器的课程 API 请求，以匹配的路由模板保存路径。匿名请求的 `userId` 与 `username` 为 null。注册或登录成功后，记录已确认的账户。用户身份来自认证上下文或已确认账户。审计字段不采集正文、查询参数、请求头、令牌或原始路径。鉴权过滤器直接拒绝的请求、预检和未匹配的请求不进入 MVC 审计范围。每次异步请求在完成时记录一次。审计存储失败时只记录固定服务端警告，保留原 HTTP 响应。
