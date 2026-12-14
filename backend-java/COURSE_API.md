# Course API integration contract

All public JSON APIs use existing `{code,message,data}` envelopes. IDs are UUID strings. Lists use `?limit=50&offset=0`, returning `{items,total,limit,offset}`. All business paths below are under `/api/v1` and require Bearer JWT. Cross-owner resources are 404. ADMIN does not bypass ownership.

- `GET/POST /projects`; POST `{name,description?}`.
- `GET/PUT/DELETE /projects/{pid}`; PUT `{name,description?,revision}`.
- `GET/POST /projects/{pid}/assets`; POST multipart `file`, `sourceLanguage` (required). Asset shape `{id,projectId,filename,sourceLanguage,size,mediaType,createdAt}`.
- `GET /projects/{pid}/assets/{aid}/source`; `DELETE /projects/{pid}/assets/{aid}`.
- `GET/POST /projects/{pid}/audio-groups`; `GET/PUT/DELETE /projects/{pid}/audio-groups/{gid}`. Body `{name,background?,mode:"independent"|"shared"|"continuous",assetIds:[],revision?}`; response adds id, projectId, revision. PUT requires revision.
- `GET/POST /workflows`; POST ADMIN `{name,description?}`.
- `GET/PUT/DELETE /workflows/{wid}`; PUT ADMIN `{name,description?,revision}`; deletion disables (published history retained).
- `GET/PUT /workflows/{wid}/graph`; PUT ADMIN `{schema_version:"4.0",nodes:[],edges:[],expected_revision:N}` uses original editor shape. GET ADMIN returns draft, USER returns latest published graph; exact published graph through version endpoint.
- `POST /workflows/{wid}/validate` ADMIN accepts original graph document.
- `POST /workflows/{wid}/publish` ADMIN `{revision:N}`; freezes graph, credentials and binding descriptors.
- `GET /workflows/{wid}/versions`; `GET /workflows/{wid}/versions/{version}`. Version response `{workflowId,version,graph,bindings,createdAt}`; USER only published workflows.
- `GET /capabilities` authenticated, execution service directory response (unwrapped inside data).
- `POST /projects/{pid}/executions` `{workflowId,version,bindings:{nodeId:{declared_config_key:value}},requestId?:UUID}`. No graph or credentials allowed. Client requestId supports replay; same ID/different snapshot is409.
- `GET /projects/{pid}/executions`; `GET /projects/{pid}/executions/{eid}`; `POST /projects/{pid}/executions/{eid}/cancel`; see explicit nested run routes below.

## Internal interface

The authoritative internal contract is `backend/COURSE_INTERNAL_API.md`. Implemented with Bearer service token, `/audios`, `/groups`, `/templates/{id}/workflow`, and project-scoped executions. Public group UUID maps centrally to `grp_` + UUID hex.

Graph PUT accepts the original WorkflowSaveRequest: `{schema_version:"4.0",expected_revision,nodes,edges,request_id?,credential_updates?}`. Graph GET returns canonical Python `revision` and `workflow_revision`; Java workflow metadata `revision` is independent. Rename increments Java metadata revision only.

Published version `bindings` is the authoritative descriptor ARRAY from `/internal/v1/resource-bindings`: `{node_id,kind,declaration,keys}`. Execute public body is `{workflowId,version,bindings:{nodeId:{declared_config_key:value}},requestId?:UUID}`. A group string shorthand is also accepted for resource_input nodes with a declared group_key. Generic objects preserve corpus result selections and knowledge branch/version fields; model/context/credential fields are rejected by directory-derived keys. Group values are public UUIDs; Java maps only group references internally.

Execution GET data: `{id,projectId,workflowId,version,status,createdAt,execution:{execution_id,project_id,batch_id,batch}}`.

Execution read routes are:
- `GET /projects/{pid}/executions/{eid}/items?limit=100&offset=0` -> original batch items; max100. Candidates/knowledge lists independently retain max200. Logs use default100/max500 and optional nonnegative after_seq; binary downloads have no pagination.
- `GET /projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}` -> original WorkflowRun.
- `GET .../runs/{rid}/logs?limit=100&after_seq=42` -> original execution log list. `limit` defaults100 and must be1..500; `after_seq` is optional and must be0..Long.MAX_VALUE. Omit cursor on the first page; advance using the last record sequence returned by Python. Only these two numeric parameters are forwarded. Original response fields are preserved inside `data`.
- `GET .../runs/{rid}/outputs/{nodeId}` -> binary download.
- `GET /projects/{pid}/executions/{eid}/download` -> batch ZIP.
All nested audio/run IDs must occur in that execution's batch before Java reads Python. No arbitrary Python proxy route.

Group mode includes independent/shared/continuous. Background is max64KiB UTF-8, source language max32 characters. Upload max256MiB; Spring multipart matches this bound. Downloads stream with Bearer and no Range forwarding.

## 列表筛选

四个列表使用可选查询参数，多个条件按 AND 组合。limit 默认为 50，范围为 1 至 200。offset 默认为 0。total 是应用权限和筛选后、分页前的总条数。结果按创建时间和 ID 降序排列。

| 路径 | 筛选参数 |
| --- | --- |
| /projects | name、createdFrom、createdTo |
| /projects/{pid}/assets | filename、sourceLanguage、format |
| /workflows | name、published、createdFrom、createdTo |
| /projects/{pid}/executions | workflowName、status、createdFrom、createdTo |

name、filename、workflowName 是字面子串。sourceLanguage 与 status 使用完整值；status 对应列表中的状态，如 failed。format 使用文件扩展名（例如 wav），忽略大小写，可带前导点。published 使用 true/false，按是否存在发布版本判断，普通用户仍只看到启用且已发布的工作流。createdFrom、createdTo 使用 yyyy-MM-dd，均包含当日，按数据库记录的创建日期比较。
