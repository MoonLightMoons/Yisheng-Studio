package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import static com.voicetransl.course.business.BusinessSupport.*;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.voicetransl.course.security.UserPrincipal;

import org.springframework.http.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;

/** Maintains ordered audio groups and validates all member assets against the same project. */
@Service
public class AudioGroupService {
    private final ProjectService projects;
    private final AssetService assets;
    private final AudioGroupMapper groups;
    private final ResourceMapper resources;

    public AudioGroupService(
            ProjectService projects,
            AssetService assets,
            AudioGroupMapper groups,
            ResourceMapper resources) {
        this.projects = projects;
        this.assets = assets;
        this.groups = groups;
        this.resources = resources;
    }

    public AudioGroup group(UserPrincipal u, String pid, String gid) {
        projects.project(u, pid);
        AudioGroup g =
                groups.selectOne(
                        new QueryWrapper<AudioGroup>().eq("id", safeId(gid)).eq("project_id", pid));
        if (g == null) throw missing();
        return g;
    }

    GroupView view(AudioGroup g) {
        return new GroupView(
                g.id,
                g.projectId,
                g.name,
                g.background,
                g.mode,
                g.revision,
                resources.groupAssets(g.id),
                g.createdAt,
                g.updatedAt);
    }

    public GroupView groupView(UserPrincipal u, String pid, String gid) {
        return view(group(u, pid, gid));
    }

    @Transactional(readOnly = true)
    public Page<GroupView> groups(UserPrincipal user, String projectId, int limit, int offset) {
        projects.project(user, projectId);
        var page =
                BusinessPage.select(
                        groups,
                        new QueryWrapper<AudioGroup>().eq("project_id", projectId),
                        limit,
                        offset);
        return new Page<>(
                page.items().stream().map(this::view).toList(), page.total(), limit, offset);
    }

    @Transactional
    public GroupView saveGroup(UserPrincipal u, String pid, String gid, GroupWrite body) {
        projects.lockProject(u, pid);
        if (text(body.background()).getBytes(java.nio.charset.StandardCharsets.UTF_8).length
                > 65536) throw invalid("背景超过64KiB");
        if (new HashSet<>(body.assetIds()).size() != body.assetIds().size())
            throw invalid("音频组不允许重复素材");
        for (String aid : body.assetIds()) assets.asset(u, pid, aid);
        if (gid == null) {
            AudioGroup g = new AudioGroup();
            g.id = id();
            g.projectId = pid;
            g.name = cleanName(body.name());
            g.background = text(body.background());
            g.mode = body.mode();
            g.revision = 1;
            groups.insert(g);
            gid = g.id;
        } else {
            group(u, pid, gid);
            if (body.revision() == null) throw invalid("缺少修订编号");
            int count =
                    groups.update(
                            new UpdateWrapper<AudioGroup>()
                                    .eq("id", gid)
                                    .eq("project_id", pid)
                                    .eq("revision", body.revision())
                                    .set("name", cleanName(body.name()))
                                    .set("background", text(body.background()))
                                    .set("mode", body.mode())
                                    .setSql("revision=revision+1"));
            if (count != 1) throw conflict();
            resources.clearGroup(gid);
        }
        int position = 0;
        for (String aid : body.assetIds()) resources.addGroupAsset(gid, position++, aid);
        return groupView(u, pid, gid);
    }

    @Transactional
    public void deleteGroup(UserPrincipal u, String pid, String gid) {
        projects.lockProject(u, pid);
        group(u, pid, gid);
        resources.clearGroup(gid);
        groups.deleteById(gid);
    }
}
