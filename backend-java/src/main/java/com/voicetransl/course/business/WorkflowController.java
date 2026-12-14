package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessDtos.*;

import com.fasterxml.jackson.databind.JsonNode;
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

import java.time.LocalDate;

@Tag(name = "Workflows")
@RestController
@RequestMapping("/api/v1")
public class WorkflowController {
    private final WorkflowService service;

    public WorkflowController(WorkflowService service) {
        this.service = service;
    }

    @Operation(
            summary = "List visible workflows",
            description =
                    "Filter by literal name, existence of a published version and inclusive"
                            + " creation dates. The total counts all matching records before"
                            + " pagination.")
    @GetMapping("/workflows")
    public ApiResponse<?> workflows(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(required = false) String name,
            @RequestParam(required = false) Boolean published,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
                    LocalDate createdFrom,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
                    LocalDate createdTo) {
        return ApiResponse.success(
                service.workflows(u, limit, offset, name, published, createdFrom, createdTo));
    }

    @Operation(summary = "POST /workflows")
    @PostMapping("/workflows")
    @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<?> createWorkflow(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @Valid @RequestBody WorkflowWrite body) {
        return ApiResponse.success(service.createWorkflow(u, body));
    }

    @Operation(summary = "GET /workflows/{wid}")
    @GetMapping("/workflows/{wid}")
    public ApiResponse<?> workflow(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid) {
        return ApiResponse.success(service.workflow(u, wid));
    }

    @Operation(summary = "PUT /workflows/{wid}")
    @PutMapping("/workflows/{wid}")
    public ApiResponse<?> updateWorkflow(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid,
            @Valid @RequestBody WorkflowWrite body) {
        return ApiResponse.success(service.updateWorkflow(u, wid, body));
    }

    @Operation(summary = "DELETE /workflows/{wid}")
    @DeleteMapping("/workflows/{wid}")
    public ApiResponse<?> deleteWorkflow(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid) {
        service.deleteWorkflow(u, wid);
        return ApiResponse.success(null);
    }

    @Operation(summary = "GET /workflows/{wid}/graph")
    @GetMapping("/workflows/{wid}/graph")
    public ApiResponse<?> graph(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid) {
        return ApiResponse.success(service.graph(u, wid));
    }

    @Operation(summary = "PUT /workflows/{wid}/graph")
    @PutMapping("/workflows/{wid}/graph")
    public ApiResponse<?> saveGraph(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid,
            @RequestBody JsonNode graph) {
        return ApiResponse.success(service.saveGraph(u, wid, graph));
    }

    @Operation(summary = "POST /workflows/{wid}/validate")
    @PostMapping("/workflows/{wid}/validate")
    public ApiResponse<?> validate(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid,
            @RequestBody JsonNode graph) {
        return ApiResponse.success(service.validate(u, wid, graph));
    }

    @Operation(summary = "POST /workflows/{wid}/publish")
    @PostMapping("/workflows/{wid}/publish")
    public ApiResponse<?> publish(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid,
            @Valid @RequestBody Publish body) {
        return ApiResponse.success(service.publish(u, wid, body.revision()));
    }

    @Operation(summary = "GET /workflows/{wid}/versions")
    @GetMapping("/workflows/{wid}/versions")
    public ApiResponse<?> versions(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(service.versions(u, wid, limit, offset));
    }

    @Operation(summary = "GET /workflows/{wid}/versions/{version}")
    @GetMapping("/workflows/{wid}/versions/{version}")
    public ApiResponse<?> version(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String wid,
            @PathVariable int version) {
        return ApiResponse.success(service.version(u, wid, version));
    }

    @Operation(summary = "GET /capabilities")
    @GetMapping("/capabilities")
    public ApiResponse<?> capabilities() {
        return ApiResponse.success(service.capabilities());
    }
}
