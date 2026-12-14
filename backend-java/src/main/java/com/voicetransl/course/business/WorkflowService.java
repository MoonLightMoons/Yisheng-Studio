package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import static com.voicetransl.course.business.BusinessSupport.*;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;

import org.springframework.http.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.time.LocalDate;
import java.util.*;

/** Maintains workflow drafts and immutable published versions. */
@Service
public class WorkflowService {
    private final WorkflowMapper workflows;
    private final ResourceMapper resources;
    private final ObjectMapper json;
    private final ExecutorClient executor;

    public WorkflowService(
            WorkflowMapper workflows,
            ResourceMapper resources,
            ObjectMapper json,
            ExecutorClient executor) {
        this.workflows = workflows;
        this.resources = resources;
        this.json = json;
        this.executor = executor;
    }

    public Workflow workflow(UserPrincipal u, String wid) {
        Workflow w = workflows.selectById(safeId(wid));
        if (w == null
                || (!"ADMIN".equals(u.role()) && (!w.enabled || resources.lastVersion(wid) == 0)))
            throw missing();
        return w;
    }

    @Transactional(readOnly = true)
    public Page<Map<String, Object>> workflows(
            UserPrincipal user,
            int limit,
            int offset,
            String name,
            Boolean published,
            LocalDate from,
            LocalDate to) {
        final String versions =
                "SELECT 1 FROM vt_workflow_version v WHERE v.workflow_id = vt_workflow.id";
        var query = new QueryWrapper<Workflow>();
        if (!"ADMIN".equals(user.role())) {
            query.eq("enabled", true).exists(versions);
        }
        if (Boolean.FALSE.equals(published)) {
            query.notExists(versions);
        } else if (Boolean.TRUE.equals(published) && "ADMIN".equals(user.role())) {
            query.exists(versions);
        }
        String pattern = BusinessPage.contains(name, 120);
        if (pattern != null) {
            query.apply("name LIKE {0} ESCAPE '!'", pattern);
        }
        BusinessPage.createdBetween(query, from, to);
        var page = BusinessPage.select(workflows, query, limit, offset);
        var items =
                page.items().stream()
                        .map(
                                workflow -> {
                                    Map<String, Object> view = new LinkedHashMap<>();
                                    view.put("id", workflow.id);
                                    view.put("name", workflow.name);
                                    view.put("description", workflow.description);
                                    view.put("revision", workflow.revision);
                                    view.put("enabled", workflow.enabled);
                                    view.put("latestVersion", resources.lastVersion(workflow.id));
                                    view.put("createdAt", workflow.createdAt);
                                    view.put("updatedAt", workflow.updatedAt);
                                    return view;
                                })
                        .toList();
        return new Page<>(items, page.total(), limit, offset);
    }

    public Workflow createWorkflow(UserPrincipal u, WorkflowWrite body) {
        admin(u);
        Workflow w = new Workflow();
        w.id = id();
        w.name = cleanName(body.name());
        w.description = text(body.description());
        w.revision = 1;
        w.enabled = true;
        w.createdBy = u.id();
        w.updatedBy = u.id();
        JsonNode capabilities = executor.json(HttpMethod.GET, "/api/v1/capabilities", null);
        JsonNode defaultGraph = capabilities.path("workflow").path("default_graph");
        if (!defaultGraph.isObject())
            throw new ApiException(HttpStatus.BAD_GATEWAY, "CAPABILITIES_INVALID", "执行目录缺少默认工作流");
        ObjectNode graph = defaultGraph.deepCopy();
        graph.put("expected_revision", 0);
        graph.put("schema_version", "4.0");
        JsonNode saved =
                executor.json(
                        HttpMethod.PUT, "/internal/v1/templates/" + w.id + "/workflow", graph);
        w.graphJson = encode(json, saved);
        workflows.insert(w);
        return workflow(u, w.id);
    }

    @Transactional
    public Workflow updateWorkflow(UserPrincipal u, String wid, WorkflowWrite body) {
        admin(u);
        workflow(u, wid);
        if (body.revision() == null) throw invalid("缺少修订编号");
        int count =
                workflows.update(
                        new UpdateWrapper<Workflow>()
                                .eq("id", wid)
                                .eq("revision", body.revision())
                                .set("name", cleanName(body.name()))
                                .set("description", text(body.description()))
                                .set("updated_by", u.id())
                                .setSql("revision=revision+1"));
        if (count != 1) throw conflict();
        return workflow(u, wid);
    }

    public void deleteWorkflow(UserPrincipal u, String wid) {
        admin(u);
        workflow(u, wid);
        workflows.update(
                new UpdateWrapper<Workflow>()
                        .eq("id", wid)
                        .set("enabled", false)
                        .set("updated_by", u.id()));
    }

    public JsonNode graph(UserPrincipal u, String wid) {
        Workflow w = workflow(u, wid);
        if ("ADMIN".equals(u.role())) return decode(json, w.graphJson);
        return version(u, wid, resources.lastVersion(wid)).graph();
    }

    @Transactional
    public JsonNode saveGraph(UserPrincipal u, String wid, JsonNode body) {
        admin(u);
        resources.lockWorkflow(safeId(wid));
        Workflow w = workflow(u, wid);
        if (!body.isObject()
                || !body.path("schema_version").asText().equals("4.0")
                || !body.path("expected_revision").canConvertToInt()) throw invalid("工作流文档无效");
        if (body.path("expected_revision").intValue()
                != decode(json, w.graphJson).path("revision").asInt()) throw conflict();
        JsonNode saved =
                executor.json(HttpMethod.PUT, "/internal/v1/templates/" + wid + "/workflow", body);
        workflows.update(
                new UpdateWrapper<Workflow>()
                        .eq("id", wid)
                        .eq("revision", w.revision)
                        .set("graph_json", encode(json, saved))
                        .set("revision", w.revision + 1)
                        .set("updated_by", u.id()));
        return saved;
    }

    public JsonNode validate(UserPrincipal u, String wid, JsonNode body) {
        admin(u);
        workflow(u, wid);
        return executor.json(HttpMethod.POST, "/internal/v1/templates/" + wid + "/validate", body);
    }

    public Version version(UserPrincipal u, String wid, int version) {
        workflow(u, wid);
        Map<String, Object> row = resources.version(wid, version);
        if (row == null) throw missing();
        return versionRow(row);
    }

    private Version versionRow(Map<String, Object> row) {
        return new Version(
                (String) row.get("workflow_id"),
                ((Number) row.get("version")).intValue(),
                decode(json, (String) row.get("graph_json")),
                decode(json, (String) row.get("bindings_json")),
                row.get("created_at"));
    }

    public Page<Version> versions(UserPrincipal u, String wid, int limit, int offset) {
        workflow(u, wid);
        BusinessPage.validate(limit, offset);
        return new Page<>(
                resources.versions(wid, limit, offset).stream().map(this::versionRow).toList(),
                resources.versionCount(wid),
                limit,
                offset);
    }

    @Transactional
    public Version publish(UserPrincipal u, String wid, int revision) {
        admin(u);
        resources.lockWorkflow(safeId(wid));
        Workflow w = workflow(u, wid);
        if (w.revision != revision) throw conflict();
        Integer already = resources.revisionVersion(wid, revision);
        if (already != null) return version(u, wid, already);
        int next = resources.lastVersion(wid) + 1;
        JsonNode frozen = decode(json, w.graphJson);
        ObjectNode validate = json.createObjectNode();
        validate.put("schema_version", "4.0");
        validate.set("nodes", frozen.path("nodes"));
        validate.set("edges", frozen.path("edges"));
        JsonNode validation =
                executor.json(
                        HttpMethod.POST, "/internal/v1/templates/" + wid + "/validate", validate);
        if (!validation.path("valid").asBoolean()) throw invalid("工作流校验未通过");
        JsonNode bindings = bindingDescriptors(frozen);
        resources.publish(
                wid, next, revision, encode(json, frozen), encode(json, bindings), u.id());
        return version(u, wid, next);
    }

    JsonNode bindingDescriptors(JsonNode graph) {
        ObjectNode request = json.createObjectNode();
        request.put("schema_version", "4.0");
        request.set("nodes", graph.path("nodes"));
        request.set("edges", graph.path("edges"));
        return executor.json(HttpMethod.POST, "/internal/v1/resource-bindings", request)
                .path("bindings");
    }

    public JsonNode capabilities() {
        return executor.json(HttpMethod.GET, "/api/v1/capabilities", null);
    }
}
