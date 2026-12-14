package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;

import com.voicetransl.course.common.ApiResponse;
import com.voicetransl.course.security.UserPrincipal;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;

import jakarta.validation.Valid;

import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@Tag(name = "Audio groups")
@RestController
@RequestMapping("/api/v1")
public class AudioGroupController {
    private final AudioGroupService service;
    private final ExecutionService runs;

    public AudioGroupController(AudioGroupService service, ExecutionService runs) {
        this.service = service;
        this.runs = runs;
    }

    @Operation(summary = "GET /projects/{pid}/audio-groups")
    @GetMapping("/projects/{pid}/audio-groups")
    public ApiResponse<?> groups(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(service.groups(u, pid, limit, offset));
    }

    @Operation(summary = "POST /projects/{pid}/audio-groups")
    @PostMapping("/projects/{pid}/audio-groups")
    @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<?> createGroup(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @Valid @RequestBody GroupWrite body) {
        return ApiResponse.success(service.saveGroup(u, pid, null, body));
    }

    @Operation(summary = "GET /projects/{pid}/audio-groups/{gid}")
    @GetMapping("/projects/{pid}/audio-groups/{gid}")
    public ApiResponse<?> group(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String gid) {
        return ApiResponse.success(service.groupView(u, pid, gid));
    }

    @Operation(summary = "PUT /projects/{pid}/audio-groups/{gid}")
    @PutMapping("/projects/{pid}/audio-groups/{gid}")
    public ApiResponse<?> updateGroup(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String gid,
            @Valid @RequestBody GroupWrite body) {
        return ApiResponse.success(service.saveGroup(u, pid, gid, body));
    }

    @Operation(summary = "DELETE /projects/{pid}/audio-groups/{gid}")
    @DeleteMapping("/projects/{pid}/audio-groups/{gid}")
    public ApiResponse<?> deleteGroup(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String gid) {
        service.deleteGroup(u, pid, gid);
        return ApiResponse.success(null);
    }

    @Operation(summary = "GET /projects/{pid}/audio-groups/{gid}/result-candidates")
    @GetMapping("/projects/{pid}/audio-groups/{gid}/result-candidates")
    public ApiResponse<?> candidates(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String gid,
            @RequestParam(defaultValue = "100") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(runs.resultCandidates(u, pid, gid, limit, offset));
    }

    @Operation(summary = "GET /projects/{pid}/audio-groups/{gid}/knowledge/branches")
    @GetMapping("/projects/{pid}/audio-groups/{gid}/knowledge/branches")
    public ApiResponse<?> branches(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String gid,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(runs.branches(u, pid, gid, limit, offset));
    }

    @Operation(summary = "GET /projects/{pid}/audio-groups/{gid}/knowledge/branches/{bid}/versions")
    @GetMapping("/projects/{pid}/audio-groups/{gid}/knowledge/branches/{bid}/versions")
    public ApiResponse<?> knowledgeVersions(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String gid,
            @PathVariable String bid,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(runs.knowledgeVersions(u, pid, gid, bid, limit, offset));
    }
}
