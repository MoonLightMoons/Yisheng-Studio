package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import static com.voicetransl.course.business.BusinessSupport.*;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;

import org.springframework.http.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.LocalDate;
import java.util.*;

@Service
public class ExecutionService {
    private final ProjectService projects;
    private final AssetService assets;
    private final AudioGroupService groups;
    private final WorkflowService workflows;
    private final ExecutionMapper executions;
    private final ResourceMapper resources;
    private final ExecutorClient executor;
    private final TransactionTemplate transaction;
    private final ObjectMapper json;

    public ExecutionService(
            ProjectService projects,
            AssetService assets,
            AudioGroupService groups,
            WorkflowService workflows,
            ExecutionMapper executions,
            ResourceMapper resources,
            ExecutorClient executor,
            PlatformTransactionManager manager,
            ObjectMapper json) {
        this.projects = projects;
        this.assets = assets;
        this.groups = groups;
        this.workflows = workflows;
        this.executions = executions;
        this.resources = resources;
        this.executor = executor;
        this.transaction = new TransactionTemplate(manager);
        this.json = json;
    }

    Execution owned(UserPrincipal u, String pid, String eid) {
        projects.project(u, pid);
        Execution e =
                executions.selectOne(
                        new QueryWrapper<Execution>().eq("id", safeId(eid)).eq("project_id", pid));
        if (e == null) throw missing();
        return e;
    }

    public JsonNode submit(UserPrincipal u, String pid, Run body) {
        String eid = body.requestId() == null ? id() : safeId(body.requestId());
        Execution e =
                transaction.execute(
                        status -> {
                            if (resources.lockProject(safeId(pid), u.id()) == null) throw missing();
                            Execution old = executions.selectById(eid);
                            if (old != null) {
                                if (!old.projectId.equals(pid) || old.requestedBy != u.id())
                                    throw missing();
                                JsonNode frozen = decode(json, old.snapshotJson);
                                if (!old.workflowId.equals(body.workflowId())
                                        || old.workflowVersion != body.version()
                                        || !frozen.path("bindings")
                                                .equals(
                                                        json.valueToTree(
                                                                new TreeMap<>(body.bindings()))))
                                    throw conflict();
                                return old;
                            }
                            Version version =
                                    workflows.version(u, body.workflowId(), body.version());
                            Map<String, JsonNode> normalized =
                                    normalizeBindings(u, pid, version, body.bindings());
                            List<Object> frozenGroups = new ArrayList<>();
                            Map<String, Asset> frozenAssets = new TreeMap<>();
                            Set<String> groupIds = new TreeSet<>();
                            for (JsonNode descriptor : version.bindings()) {
                                String node = descriptor.path("node_id").asText();
                                String key = groupKey(descriptor);
                                if (!key.isBlank()) {
                                    JsonNode value = normalized.get(node);
                                    if (value != null
                                            && value.path(key).isTextual()
                                            && !value.path(key).asText().isBlank())
                                        groupIds.add(value.path(key).asText());
                                }
                            }
                            for (String gid : groupIds) {
                                GroupView group = groups.groupView(u, pid, gid);
                                frozenGroups.add(group);
                                for (String aid : group.assetIds())
                                    frozenAssets.put(aid, assets.asset(u, pid, aid));
                            }
                            for (JsonNode descriptor : version.bindings()) {
                                if (!descriptor.path("kind").asText().equals("resource_input"))
                                    continue;
                                JsonNode values =
                                        normalized.get(descriptor.path("node_id").asText());
                                if (values == null) continue;
                                String single =
                                        descriptor.path("declaration").path("config_key").asText();
                                String collection =
                                        descriptor
                                                .path("declaration")
                                                .path("collection_key")
                                                .asText();
                                if (!single.equals(groupKey(descriptor))
                                        && values.path(single).isTextual()
                                        && !values.path(single).asText().isBlank()) {
                                    Asset a = assets.asset(u, pid, values.path(single).asText());
                                    frozenAssets.put(a.id, a);
                                }
                                if (values.path(collection).isArray())
                                    for (JsonNode reference : values.path(collection)) {
                                        Asset a = assets.asset(u, pid, reference.asText());
                                        frozenAssets.put(a.id, a);
                                    }
                            }
                            Project p = projects.project(u, pid);
                            Map<String, Object> snapshot = new TreeMap<>();
                            snapshot.put("project", p);
                            snapshot.put("workflowId", body.workflowId());
                            snapshot.put("version", body.version());
                            snapshot.put("graph", version.graph());
                            snapshot.put("bindings", new TreeMap<>(body.bindings()));
                            snapshot.put("normalizedBindings", normalized);
                            snapshot.put("groups", frozenGroups);
                            snapshot.put("assets", new ArrayList<>(frozenAssets.values()));
                            // Storage references stay server-side and never appear in the execution
                            // response.
                            Map<String, String> storage = new TreeMap<>();
                            for (Asset a : frozenAssets.values()) storage.put(a.id, a.storageKey);
                            snapshot.put("storage", storage);
                            Map<String, String> hashes = new TreeMap<>();
                            for (Asset a : frozenAssets.values()) hashes.put(a.id, a.sha256);
                            snapshot.put("hashes", hashes);
                            snapshot.put("bindingDescriptors", version.bindings());
                            Execution created = new Execution();
                            created.id = eid;
                            created.projectId = pid;
                            created.workflowId = body.workflowId();
                            created.workflowVersion = body.version();
                            created.requestedBy = u.id();
                            created.snapshotJson = encode(json, snapshot);
                            created.status = "SUBMITTING";
                            executions.insert(created);
                            return created;
                        });
        if (e == null) throw new IllegalStateException("Missing transaction result");
        return dispatch(e);
    }

    private JsonNode dispatch(Execution e) {
        DispatchResult result =
                transaction.execute(
                        status -> {
                            if (resources.lockProject(e.projectId, e.requestedBy) == null)
                                throw missing();
                            try {
                                return new DispatchResult(dispatchLocked(e), null);
                            } catch (ApiException error) {
                                return new DispatchResult(null, error);
                            }
                        });
        if (result == null) throw new IllegalStateException("Missing dispatch result");
        if (result.error() != null) throw result.error();
        return result.body();
    }

    private record DispatchResult(JsonNode body, ApiException error) {}

    private JsonNode dispatchLocked(Execution e) {
        if ("SUBMISSION_REJECTED".equals(e.status)) return local(e);
        if (!"SUBMITTING".equals(e.status) && !"SUBMISSION_UNKNOWN".equals(e.status))
            return remote(e);
        JsonNode snapshot = decode(json, e.snapshotJson);
        JsonNode p = snapshot.path("project");
        try {
            try {
                return remote(e);
            } catch (ApiException reconcile) {
                if (reconcile.status() != HttpStatus.NOT_FOUND) throw reconcile;
            }
            executor.json(
                    HttpMethod.PUT,
                    "/internal/v1/projects/" + e.projectId,
                    Map.of(
                            "name",
                            p.path("name").asText(),
                            "revision",
                            p.path("revision").asInt()));
            for (JsonNode item : snapshot.path("assets")) {
                Asset asset = json.convertValue(item, Asset.class);
                asset.storageKey = snapshot.path("storage").path(asset.id).asText();
                asset.sha256 = snapshot.path("hashes").path(asset.id).asText();
                executor.asset(e.projectId, asset, assets.path(asset));
            }
            for (JsonNode g : snapshot.path("groups")) {
                executor.json(
                        HttpMethod.PUT,
                        "/internal/v1/projects/"
                                + e.projectId
                                + "/groups/"
                                + internalGroup(g.path("id").asText()),
                        Map.of(
                                "name",
                                g.path("name").asText(),
                                "background",
                                g.path("background").asText(),
                                "mode",
                                g.path("mode").asText(),
                                "audio_ids",
                                g.path("assetIds"),
                                "revision",
                                g.path("revision").asInt()));
            }
            Map<String, Object> bindings = new TreeMap<>();
            Map<String, Integer> revisions = new TreeMap<>();
            snapshot.path("normalizedBindings")
                    .fields()
                    .forEachRemaining(
                            entry -> {
                                var values =
                                        (com.fasterxml.jackson.databind.node.ObjectNode)
                                                entry.getValue().deepCopy();
                                for (JsonNode descriptor : snapshot.path("bindingDescriptors")) {
                                    if (!descriptor.path("node_id").asText().equals(entry.getKey()))
                                        continue;
                                    String key = groupKey(descriptor);
                                    if (!key.isBlank()
                                            && values.path(key).isTextual()
                                            && !values.path(key).asText().isBlank())
                                        values.put(key, internalGroup(values.path(key).asText()));
                                }
                                bindings.put(entry.getKey(), values);
                            });
            for (JsonNode g : snapshot.path("groups"))
                revisions.put(internalGroup(g.path("id").asText()), g.path("revision").asInt());
            var graph = json.createObjectNode();
            graph.put("schema_version", "4.0");
            graph.set("nodes", snapshot.path("graph").path("nodes"));
            graph.set("edges", snapshot.path("graph").path("edges"));
            JsonNode result =
                    executor.json(
                            HttpMethod.POST,
                            internalPath(e),
                            Map.of(
                                    "template_id",
                                    e.workflowId,
                                    "graph",
                                    graph,
                                    "bindings",
                                    bindings,
                                    "expected_group_revisions",
                                    revisions,
                                    "target",
                                    Map.of("kind", "canvas")));
            updateStatus(e.id, result.path("batch").path("status").asText("SUBMITTED"));
            return present(e, result);
        } catch (ApiException error) {
            if (error.status().is4xxClientError()) {
                updateStatus(e.id, "SUBMISSION_REJECTED");
                throw error;
            }
            updateStatus(e.id, "SUBMISSION_UNKNOWN");
            return present(
                    e,
                    json.createObjectNode()
                            .put("status", "SUBMISSION_UNKNOWN")
                            .put("errorCode", error.code()));
        }
    }

    void updateStatus(String id, String status) {
        Set<String> allowed =
                Set.of(
                        "SUBMITTING",
                        "SUBMISSION_UNKNOWN",
                        "SUBMITTED",
                        "SUBMISSION_REJECTED",
                        "pending",
                        "queued",
                        "running",
                        "completed",
                        "failed",
                        "cancelled",
                        "interrupted",
                        "cancelling",
                        "partial",
                        "blocked");
        if (!allowed.contains(status)) status = "SUBMITTED";
        executions.update(new UpdateWrapper<Execution>().eq("id", id).set("status", status));
    }

    JsonNode local(Execution e) {
        return present(
                e,
                json.createObjectNode()
                        .put(
                                "status",
                                "SUBMISSION_REJECTED".equals(e.status) ? "failed" : e.status));
    }

    JsonNode present(Execution e, JsonNode remote) {
        var out = json.createObjectNode();
        out.put("id", e.id);
        out.put("projectId", e.projectId);
        out.put("workflowId", e.workflowId);
        out.put("version", e.workflowVersion);
        out.put(
                "status",
                remote.path("batch").path("status").asText(remote.path("status").asText(e.status)));
        out.set("execution", remote);
        out.set("createdAt", json.valueToTree(e.createdAt));
        return out;
    }

    JsonNode remote(Execution e) {
        JsonNode remote = executor.json(HttpMethod.GET, internalPath(e), null);
        updateStatus(
                e.id,
                remote.path("batch").path("status").asText(remote.path("status").asText(e.status)));
        return present(e, remote);
    }

    public JsonNode get(UserPrincipal u, String pid, String eid) {
        Execution e = owned(u, pid, eid);
        if ("SUBMISSION_REJECTED".equals(e.status)) return local(e);
        try {
            return remote(e);
        } catch (ApiException error) {
            if (error.status() == HttpStatus.NOT_FOUND
                    && ("SUBMITTING".equals(e.status) || "SUBMISSION_UNKNOWN".equals(e.status)))
                return dispatch(e);
            throw error;
        }
    }

    @Transactional(readOnly = true)
    public Page<JsonNode> list(
            UserPrincipal user,
            String projectId,
            int limit,
            int offset,
            String workflowName,
            String status,
            LocalDate from,
            LocalDate to) {
        projects.project(user, projectId);
        var query = new QueryWrapper<Execution>().eq("project_id", projectId);
        String pattern = BusinessPage.contains(workflowName, 120);
        if (pattern != null) {
            query.apply(
                    """
                    EXISTS (SELECT 1 FROM vt_workflow w
                            WHERE w.id = vt_execution.workflow_id AND w.name LIKE {0} ESCAPE '!')
                    """,
                    pattern);
        }
        String selectedStatus = BusinessPage.filter(status, 32);
        if ("failed".equalsIgnoreCase(selectedStatus)) {
            // Rejected submissions are presented as failed in the public list.
            query.in("status", "failed", "SUBMISSION_REJECTED");
        } else if (selectedStatus != null) {
            query.eq("status", selectedStatus);
        }
        BusinessPage.createdBetween(query, from, to);
        var page = BusinessPage.select(executions, query, limit, offset);
        return new Page<>(
                page.items().stream().map(this::local).toList(), page.total(), limit, offset);
    }

    public JsonNode cancel(UserPrincipal u, String pid, String eid) {
        Execution e = owned(u, pid, eid);
        JsonNode result = executor.json(HttpMethod.POST, internalPath(e) + "/cancel", Map.of());
        updateStatus(e.id, result.path("batch").path("status").asText(e.status));
        return present(e, result);
    }

    private String groupKey(JsonNode descriptor) {
        JsonNode declaration = descriptor.path("declaration");
        String key = declaration.path("group_key").asText();
        if (key.isBlank() && declaration.path("resource_type").asText().equals("audio_group"))
            key = declaration.path("config_key").asText();
        return key;
    }

    private Map<String, JsonNode> normalizeBindings(
            UserPrincipal u, String pid, Version version, Map<String, JsonNode> requested) {
        Map<String, JsonNode> normalized = new TreeMap<>();
        Map<String, Set<String>> allowed = new HashMap<>();
        for (JsonNode d : version.bindings()) {
            String node = d.path("node_id").asText();
            var keys = allowed.computeIfAbsent(node, k -> new HashSet<>());
            for (JsonNode key : d.path("keys")) keys.add(key.asText());
        }
        for (var entry : requested.entrySet()) {
            Set<String> keys = allowed.get(entry.getKey());
            if (keys == null) throw invalid("未知资源绑定节点");
            JsonNode value = entry.getValue();
            if (value.isTextual()) {
                String groupKey = "";
                for (JsonNode d : version.bindings())
                    if (d.path("node_id").asText().equals(entry.getKey())
                            && d.path("kind").asText().equals("resource_input"))
                        groupKey = groupKey(d);
                if (groupKey.isBlank()) throw invalid("此节点需要完整资源绑定对象");
                value = json.createObjectNode().put(groupKey, value.asText());
            }
            if (!value.isObject()) throw invalid("资源绑定必须为对象");
            var names = value.fieldNames();
            while (names.hasNext()) if (!keys.contains(names.next())) throw invalid("不能修改非资源节点参数");
            normalized.put(entry.getKey(), value);
        }
        for (JsonNode d : version.bindings()) {
            String node = d.path("node_id").asText();
            JsonNode values = normalized.get(node);
            String key = groupKey(d);
            if (!key.isBlank()
                    && values != null
                    && values.has(key)
                    && !values.path(key).asText().isBlank())
                groups.group(u, pid, values.path(key).asText());
            if (d.path("kind").asText().equals("resource_input")
                    && !key.isBlank()
                    && (values == null || values.path(key).asText().isBlank())) {
                String single = d.path("declaration").path("config_key").asText();
                String collection = d.path("declaration").path("collection_key").asText();
                if (values == null
                        || (!values.path(single).isTextual() && !values.path(collection).isArray())
                        || (values.path(single).asText().isBlank()
                                && values.path(collection).isEmpty())) throw invalid("请选择节点运行资源");
            }
            if (d.path("kind").asText().equals("resource_input") && values != null) {
                String single = d.path("declaration").path("config_key").asText();
                String collection = d.path("declaration").path("collection_key").asText();
                if (!single.equals(key)
                        && values.has(single)
                        && !values.path(single).asText().isBlank())
                    assets.asset(u, pid, values.path(single).asText());
                if (values.path(collection).isArray())
                    for (JsonNode aid : values.path(collection)) assets.asset(u, pid, aid.asText());
            }
            if (d.path("kind").asText().equals("result_input") && values != null) {
                String selectionKey = d.path("declaration").path("selection_key").asText();
                for (JsonNode selection : values.path(selectionKey)) {
                    String aid = selection.path("audio_id").asText(),
                            rid = selection.path("run_id").asText();
                    assets.asset(u, pid, aid);
                    if (!rid.matches("wfr_[0-9a-f]{32}")
                            || key.isBlank()
                            || !groups.groupView(u, pid, values.path(key).asText())
                                    .assetIds()
                                    .contains(aid)) throw missing();
                    executor.json(
                            HttpMethod.GET,
                            "/api/v1/projects/" + pid + "/audios/" + aid + "/workflow-runs/" + rid,
                            null);
                }
            }
            if (d.path("kind").asText().equals("memory_input") && values != null) {
                String branch =
                        values.path(d.path("declaration").path("branch_key").asText()).asText();
                String memoryVersion =
                        values.path(d.path("declaration").path("version_key").asText()).asText();
                if (!branch.isBlank() || !memoryVersion.isBlank()) {
                    if (!branch.matches("[A-Za-z0-9_-]{1,128}")
                            || !memoryVersion.matches("[A-Za-z0-9_-]{1,128}")) throw missing();
                    executor.json(
                            HttpMethod.GET,
                            groupPath(u, pid, values.path(key).asText())
                                    + "/knowledge/branches/"
                                    + branch
                                    + "/versions/"
                                    + memoryVersion,
                            null);
                }
            }
        }
        return normalized;
    }

    String groupPath(UserPrincipal u, String pid, String gid) {
        groups.group(u, pid, gid);
        return "/api/v1/projects/" + pid + "/audio-groups/" + internalGroup(gid);
    }

    public JsonNode resultCandidates(
            UserPrincipal u, String pid, String gid, int limit, int offset) {
        paging(limit, offset);
        return executor.json(
                HttpMethod.GET,
                groupPath(u, pid, gid) + "/result-candidates?limit=" + limit + "&offset=" + offset,
                null);
    }

    public JsonNode branches(UserPrincipal u, String pid, String gid, int limit, int offset) {
        paging(limit, offset);
        return executor.json(
                HttpMethod.GET,
                groupPath(u, pid, gid) + "/knowledge/branches?limit=" + limit + "&offset=" + offset,
                null);
    }

    public JsonNode knowledgeVersions(
            UserPrincipal u, String pid, String gid, String bid, int limit, int offset) {
        paging(limit, offset);
        if (!bid.matches("[A-Za-z0-9_-]{1,128}")) throw missing();
        return executor.json(
                HttpMethod.GET,
                groupPath(u, pid, gid)
                        + "/knowledge/branches/"
                        + bid
                        + "/versions?limit="
                        + limit
                        + "&offset="
                        + offset,
                null);
    }

    private void paging(int limit, int offset) {
        if (limit < 1 || limit > 200 || offset < 0) throw invalid("分页参数无效");
    }

    static String internalGroup(String publicId) {
        return "grp_" + safeId(publicId).replace("-", "");
    }

    private String internalPath(Execution e) {
        return "/internal/v1/projects/" + e.projectId + "/executions/" + e.id;
    }

    public JsonNode items(UserPrincipal u, String pid, String eid) {
        return items(u, pid, eid, 100, 0);
    }

    public JsonNode items(UserPrincipal u, String pid, String eid, int limit, int offset) {
        if (limit < 1 || limit > 100 || offset < 0) throw invalid("执行条目分页参数无效，limit须在1至100之间");
        Execution e = owned(u, pid, eid);
        JsonNode current = executor.json(HttpMethod.GET, internalPath(e), null);
        String batch = current.path("batch_id").asText();
        if (!batch.matches("[A-Za-z0-9_-]{1,64}")) throw missing();
        return executor.json(
                HttpMethod.GET,
                "/api/v1/projects/"
                        + pid
                        + "/batches/"
                        + batch
                        + "/items?limit="
                        + limit
                        + "&offset="
                        + offset,
                null);
    }

    public JsonNode logs(
            UserPrincipal u,
            String pid,
            String eid,
            String aid,
            String rid,
            int limit,
            Long afterSeq) {
        if (limit < 1 || limit > 500 || afterSeq != null && afterSeq < 0) throw invalid("日志分页参数无效");
        requireRun(u, pid, eid, aid, rid);
        String query = "?limit=" + limit + (afterSeq == null ? "" : "&after_seq=" + afterSeq);
        return executor.json(
                HttpMethod.GET,
                "/api/v1/projects/"
                        + pid
                        + "/audios/"
                        + aid
                        + "/workflow-runs/"
                        + rid
                        + "/logs"
                        + query,
                null);
    }

    private void requireRun(UserPrincipal u, String pid, String eid, String aid, String rid) {
        if (!aid.matches("[A-Za-z0-9_-]{1,64}") || !rid.matches("wfr_[0-9a-f]{32}"))
            throw missing();
        int offset = 0;
        JsonNode page;
        do {
            page = items(u, pid, eid, 100, offset);
            for (JsonNode item : page.path("items"))
                if (item.path("audio_id").asText().equals(aid)
                        && item.path("run_id").asText().equals(rid)) return;
            offset += 100;
        } while (offset < page.path("total").asInt() && offset < 10000);
        throw missing();
    }

    public JsonNode run(UserPrincipal u, String pid, String eid, String aid, String rid) {
        requireRun(u, pid, eid, aid, rid);
        return executor.json(
                HttpMethod.GET,
                "/api/v1/projects/" + pid + "/audios/" + aid + "/workflow-runs/" + rid,
                null);
    }

    public String outputPath(
            UserPrincipal u, String pid, String eid, String aid, String rid, String nodeId) {
        requireRun(u, pid, eid, aid, rid);
        if (!nodeId.matches("[A-Za-z0-9_-]{1,64}")) throw missing();
        return "/api/v1/projects/"
                + pid
                + "/audios/"
                + aid
                + "/workflow-runs/"
                + rid
                + "/outputs/"
                + nodeId
                + "/download";
    }

    public String zipPath(UserPrincipal u, String pid, String eid) {
        Execution e = owned(u, pid, eid);
        JsonNode current = executor.json(HttpMethod.GET, internalPath(e), null);
        String batch = current.path("batch_id").asText();
        if (!batch.matches("[A-Za-z0-9_-]{1,64}")) throw missing();
        return "/api/v1/projects/" + pid + "/batches/" + batch + "/download";
    }
}
