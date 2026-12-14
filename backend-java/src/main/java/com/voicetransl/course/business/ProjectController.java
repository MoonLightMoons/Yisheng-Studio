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

import java.time.LocalDate;

@Tag(name = "Projects")
@RestController
@RequestMapping("/api/v1")
public class ProjectController {
    private final ProjectService service;

    public ProjectController(ProjectService service) {
        this.service = service;
    }

    @Operation(
            summary = "List owned projects",
            description =
                    "Filter by literal name and inclusive creation dates. The total counts all"
                            + " matching records before pagination.")
    @GetMapping("/projects")
    public ApiResponse<?> projects(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(required = false) String name,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
                    LocalDate createdFrom,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE)
                    LocalDate createdTo) {
        return ApiResponse.success(
                service.projects(u, limit, offset, name, createdFrom, createdTo));
    }

    @Operation(summary = "POST /projects")
    @PostMapping("/projects")
    @ResponseStatus(HttpStatus.CREATED)
    public ApiResponse<?> createProject(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @Valid @RequestBody ProjectWrite body) {
        return ApiResponse.success(service.createProject(u, body));
    }

    @Operation(summary = "GET /projects/{pid}")
    @GetMapping("/projects/{pid}")
    public ApiResponse<?> project(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid) {
        return ApiResponse.success(service.project(u, pid));
    }

    @Operation(summary = "PUT /projects/{pid}")
    @PutMapping("/projects/{pid}")
    public ApiResponse<?> project(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid,
            @Valid @RequestBody ProjectWrite body) {
        return ApiResponse.success(service.updateProject(u, pid, body));
    }

    @Operation(summary = "DELETE /projects/{pid}")
    @DeleteMapping("/projects/{pid}")
    public ApiResponse<?> deleteProject(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal u,
            @PathVariable String pid) {
        service.deleteProject(u, pid);
        return ApiResponse.success(null);
    }
}
