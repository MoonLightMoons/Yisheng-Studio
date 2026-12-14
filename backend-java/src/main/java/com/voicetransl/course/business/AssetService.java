package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;
import static com.voicetransl.course.business.BusinessSupport.*;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.fasterxml.jackson.databind.JsonNode;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;

/** Manages audio metadata and server-side source files within a project. */
@Service
public class AssetService {
    private final ProjectService projects;
    private final AssetMapper assets;
    private final ResourceMapper resources;
    private final ExecutorClient executor;
    private final Path files;

    public AssetService(
            ProjectService projects,
            AssetMapper assets,
            ResourceMapper resources,
            ExecutorClient executor,
            @Value("${app.storage.root:.local/assets}") String root) {
        this.projects = projects;
        this.assets = assets;
        this.resources = resources;
        this.executor = executor;
        files = Path.of(root).toAbsolutePath().normalize();
    }

    @Transactional(readOnly = true)
    public Page<Asset> assets(
            UserPrincipal user,
            String projectId,
            int limit,
            int offset,
            String filename,
            String sourceLanguage,
            String format) {
        projects.project(user, projectId);
        var query = new QueryWrapper<Asset>().eq("project_id", projectId).eq("deleted", false);
        String pattern = BusinessPage.contains(filename, 255);
        if (pattern != null) {
            query.apply("filename LIKE {0} ESCAPE '!'", pattern);
        }
        String language = BusinessPage.filter(sourceLanguage, 80);
        if (language != null) {
            query.eq("source_language", language);
        }
        String extension = BusinessPage.filter(format, 255);
        if (extension != null) {
            extension = extension.startsWith(".") ? extension.substring(1) : extension;
            if (extension.isBlank() || extension.contains(".")) {
                throw invalid("文件扩展名无效");
            }
            query.apply(
                    "LOCATE('.', filename) > 0 AND LOWER(SUBSTRING_INDEX(filename, '.', -1)) = {0}",
                    extension.toLowerCase(Locale.ROOT));
        }
        return BusinessPage.select(assets, query, limit, offset);
    }

    public Asset asset(UserPrincipal u, String pid, String aid) {
        projects.project(u, pid);
        Asset a =
                assets.selectOne(
                        new QueryWrapper<Asset>()
                                .eq("id", safeId(aid))
                                .eq("project_id", pid)
                                .eq("deleted", false));
        if (a == null) throw missing();
        return a;
    }

    Path path(Asset a) {
        Path p = files.resolve(safeId(a.storageKey)).normalize();
        if (!p.getParent().equals(files)) throw missing();
        return p;
    }

    @Transactional
    public Asset upload(UserPrincipal u, String pid, MultipartFile file, String language) {
        projects.lockProject(u, pid);
        if (file.isEmpty() || file.getSize() > 268435456L) throw invalid("文件为空或超过256MiB");
        if (language == null || language.isBlank() || language.length() > 32)
            throw invalid("源语言无效");
        String filename = text(file.getOriginalFilename()).replace('\\', '/');
        filename = filename.substring(filename.lastIndexOf('/') + 1);
        if (filename.isBlank() || filename.length() > 255 || filename.chars().anyMatch(c -> c < 32))
            throw invalid("文件名无效");
        JsonNode policy = executor.json(HttpMethod.GET, "/api/v1/upload-policy", null);
        String extension =
                filename.contains(".")
                        ? filename.substring(filename.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT)
                        : "";
        boolean supported = false;
        for (JsonNode allowed : policy.path("allowed_extensions"))
            if (allowed.asText().equalsIgnoreCase(extension)) supported = true;
        if (!supported) throw invalid("不支持此音频格式");
        if (file.getSize()
                > Math.min(268435456L, policy.path("max_upload_bytes").asLong(268435456L)))
            throw invalid("文件超过执行服务上传限制");
        Asset a = new Asset();
        a.id = id();
        a.projectId = pid;
        a.filename = filename;
        a.sourceLanguage = language;
        a.size = file.getSize();
        a.storageKey = id();
        a.mediaType = "application/octet-stream";
        try {
            Files.createDirectories(files);
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (InputStream input = new DigestInputStream(file.getInputStream(), digest)) {
                Files.copy(input, path(a));
            }
            a.sha256 = HexFormat.of().formatHex(digest.digest());
            assets.insert(a);
        } catch (IOException | NoSuchAlgorithmException e) {
            throw new ApiException(HttpStatus.INTERNAL_SERVER_ERROR, "STORAGE_ERROR", "素材存储失败");
        }
        return asset(u, pid, a.id);
    }

    @Transactional
    public void deleteAsset(UserPrincipal u, String pid, String aid) {
        projects.lockProject(u, pid);
        asset(u, pid, aid);
        if (resources.assetReferences(aid) > 0)
            throw new ApiException(HttpStatus.CONFLICT, "ASSET_IN_USE", "素材已被音频组引用");
        assets.update(
                new UpdateWrapper<Asset>()
                        .eq("id", aid)
                        .eq("project_id", pid)
                        .set("deleted", true));
    }
}
