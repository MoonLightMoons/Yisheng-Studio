package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;

import com.voicetransl.course.common.ApiResponse;
import com.voicetransl.course.security.UserPrincipal;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;

import jakarta.validation.Valid;

import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.time.LocalDate;

@Tag(name = "Executions")
@RestController
@RequestMapping("/api/v1")
public class ExecutionController {
    private final ExecutionService runs;
    private final ExecutorClient executor;

    public ExecutionController(ExecutionService runs, ExecutorClient executor) {
        this.runs = runs;
        this.executor = executor;
    }

    @Operation(summary = "POST /projects/{pid}/executions")
    @PostMapping("/projects/{pid}/executions")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public ApiResponse<?> submit(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @Valid @RequestBody Run body) {
        return ApiResponse.success(runs.submit(u, pid, body));
    }

    @Operation(
            summary = "List project executions",
            description =
                    "Filter by current workflow name, execution status and inclusive creation"
                            + " dates. The total counts all matching records before pagination.")
    @GetMapping("/projects/{pid}/executions")
    public ApiResponse<?> executions(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(required = false) String workflowName,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
                    LocalDate createdFrom,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
                    LocalDate createdTo) {
        return ApiResponse.success(
                runs.list(u, pid, limit, offset, workflowName, status, createdFrom, createdTo));
    }

    @Operation(summary = "GET /projects/{pid}/executions/{eid}")
    @GetMapping("/projects/{pid}/executions/{eid}")
    public ApiResponse<?> execution(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid) {
        return ApiResponse.success(runs.get(u, pid, eid));
    }

    @Operation(summary = "POST /projects/{pid}/executions/{eid}/cancel")
    @PostMapping("/projects/{pid}/executions/{eid}/cancel")
    public ApiResponse<?> cancel(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid) {
        return ApiResponse.success(runs.cancel(u, pid, eid));
    }

    @Operation(summary = "GET /projects/{pid}/executions/{eid}/items")
    @GetMapping("/projects/{pid}/executions/{eid}/items")
    public ApiResponse<?> items(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid,
            @RequestParam(defaultValue = "100") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(runs.items(u, pid, eid, limit, offset));
    }

    @Operation(summary = "GET /projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}")
    @GetMapping("/projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}")
    public ApiResponse<?> run(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid,
            @PathVariable String aid,
            @PathVariable String rid) {
        return ApiResponse.success(runs.run(u, pid, eid, aid, rid));
    }

    @Operation(summary = "GET /projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}/logs")
    @GetMapping("/projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}/logs")
    public ApiResponse<?> logs(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid,
            @PathVariable String aid,
            @PathVariable String rid,
            @RequestParam(defaultValue = "100") int limit,
            @RequestParam(name = "after_seq", required = false) Long afterSeq) {
        return ApiResponse.success(runs.logs(u, pid, eid, aid, rid, limit, afterSeq));
    }

    @Operation(
            summary =
                    "GET /projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}/outputs/{nodeId}")
    @GetMapping("/projects/{pid}/executions/{eid}/audios/{aid}/runs/{rid}/outputs/{nodeId}")
    public ResponseEntity<StreamingResponseBody> output(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid,
            @PathVariable String aid,
            @PathVariable String rid,
            @PathVariable String nodeId) {
        return executor.download(runs.outputPath(u, pid, eid, aid, rid, nodeId));
    }

    @Operation(summary = "GET /projects/{pid}/executions/{eid}/download")
    @GetMapping("/projects/{pid}/executions/{eid}/download")
    public ResponseEntity<StreamingResponseBody> download(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @PathVariable String eid) {
        return executor.download(runs.zipPath(u, pid, eid));
    }
}
