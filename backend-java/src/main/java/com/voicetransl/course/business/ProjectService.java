package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import static com.voicetransl.course.business.BusinessSupport.*;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.fasterxml.jackson.databind.JsonNode;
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

/** Owns project metadata and serializes mutations that depend on project state. */
@Service
public class ProjectService {
    private final ProjectMapper projects;
    private final ExecutionMapper executions;
    private final ResourceMapper resources;
    private final ExecutorClient executor;

    public ProjectService(
            ProjectMapper projects,
            ExecutionMapper executions,
            ResourceMapper resources,
            ExecutorClient executor) {
        this.projects = projects;
        this.executions = executions;
        this.resources = resources;
        this.executor = executor;
    }

    public Project project(UserPrincipal u, String pid) {
        Project p =
                projects.selectOne(
                        new QueryWrapper<Project>()
                                .eq("id", safeId(pid))
                                .eq("owner_user_id", u.id())
                                .eq("deleted", false));
        if (p == null) throw missing();
        return p;
    }

    void lockProject(UserPrincipal u, String pid) {
        if (resources.lockProject(safeId(pid), u.id()) == null) throw missing();
    }

    @Transactional(readOnly = true)
    public Page<Project> projects(
            UserPrincipal user, int limit, int offset, String name, LocalDate from, LocalDate to) {
        var query = new QueryWrapper<Project>().eq("owner_user_id", user.id()).eq("deleted", false);
        String pattern = BusinessPage.contains(name, 120);
        if (pattern != null) {
            query.apply("name LIKE {0} ESCAPE '!'", pattern);
        }
        BusinessPage.createdBetween(query, from, to);
        return BusinessPage.select(projects, query, limit, offset);
    }

    public Project createProject(UserPrincipal u, ProjectWrite body) {
        Project p = new Project();
        p.id = id();
        p.ownerUserId = u.id();
        p.name = cleanName(body.name());
        p.description = text(body.description());
        p.revision = 1;
        projects.insert(p);
        return project(u, p.id);
    }

    @Transactional
    public Project updateProject(UserPrincipal u, String pid, ProjectWrite body) {
        project(u, pid);
        if (body.revision() == null) throw invalid("缺少修订编号");
        int updated =
                projects.update(
                        new UpdateWrapper<Project>()
                                .eq("id", pid)
                                .eq("owner_user_id", u.id())
                                .eq("deleted", false)
                                .eq("revision", body.revision())
                                .set("name", cleanName(body.name()))
                                .set("description", text(body.description()))
                                .setSql("revision=revision+1"));
        if (updated != 1) throw conflict();
        return project(u, pid);
    }

    @Transactional
    public void deleteProject(UserPrincipal u, String pid) {
        lockProject(u, pid);
        for (Execution e :
                executions.selectList(new QueryWrapper<Execution>().eq("project_id", pid))) {
            if (Set.of(
                            "completed",
                            "partial",
                            "failed",
                            "cancelled",
                            "interrupted",
                            "SUBMISSION_REJECTED")
                    .contains(e.status)) continue;
            JsonNode state =
                    executor.json(
                            HttpMethod.GET,
                            "/internal/v1/projects/" + pid + "/executions/" + e.id,
                            null);
            if (!Set.of("completed", "partial", "failed", "cancelled", "interrupted")
                    .contains(state.path("batch").path("status").asText()))
                throw new ApiException(HttpStatus.CONFLICT, "PROJECT_BUSY", "项目存在未完成执行，不能删除");
        }
        projects.update(
                new UpdateWrapper<Project>()
                        .eq("id", pid)
                        .set("deleted", true)
                        .setSql("revision=revision+1"));
    }
}
