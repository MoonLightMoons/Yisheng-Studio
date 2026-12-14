package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;

import com.voicetransl.course.common.ApiResponse;
import com.voicetransl.course.security.UserPrincipal;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;

import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.nio.charset.StandardCharsets;

@Tag(name = "Audio assets")
@RestController
@RequestMapping("/api/v1")
public class AssetController {
    private final AssetService service;
    private final ExecutorClient executor;

    public AssetController(AssetService service, ExecutorClient executor) {
        this.service = service;
        this.executor = executor;
    }

    @Operation(
            summary = "List audio assets",
            description =
                    "Filter by literal filename, source language and extension. The total counts"
                            + " all matching records before pagination.")
    @GetMapping("/projects/{pid}/assets")
    public ApiResponse<?> assets(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(required = false) String filename,
            @RequestParam(required = false) String sourceLanguage,
            @RequestParam(required = false) String format) {
        return ApiResponse.success(
                service.assets(u, pid, limit, offset, filename, sourceLanguage, format));
    }

    @Operation(summary = "POST /projects/{pid}/assets")
    @PostMapping(value = "/projects/{pid}/assets", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<?> upload(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @RequestPart MultipartFile file,
            @RequestParam String sourceLanguage) {
        return ApiResponse.success(service.upload(u, pid, file, sourceLanguage));
    }

    @Operation(summary = "DELETE /projects/{pid}/assets/{aid}")
    @DeleteMapping("/projects/{pid}/assets/{aid}")
    public ApiResponse<?> deleteAsset(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String aid) {
        service.deleteAsset(u, pid, aid);
        return ApiResponse.success(null);
    }

    @Operation(summary = "GET /projects/{pid}/assets/{aid}/source")
    @GetMapping("/projects/{pid}/assets/{aid}/source")
    public ResponseEntity<FileSystemResource> source(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String aid) {
        Asset a = service.asset(u, pid, aid);
        return ResponseEntity.ok()
                .contentType(MediaType.APPLICATION_OCTET_STREAM)
                .header(
                        HttpHeaders.CONTENT_DISPOSITION,
                        ContentDisposition.attachment()
                                .filename(a.filename, StandardCharsets.UTF_8)
                                .build()
                                .toString())
                .header("X-Content-Type-Options", "nosniff")
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .contentLength(a.size)
                .body(new FileSystemResource(service.path(a)));
    }

    @Operation(summary = "GET /upload-policy")
    @GetMapping("/upload-policy")
    public ApiResponse<?> uploadPolicy() {
        return ApiResponse.success(executor.json(HttpMethod.GET, "/api/v1/upload-policy", null));
    }
}
