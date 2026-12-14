package com.voicetransl.course.admin;

import com.voicetransl.course.audit.AuditLog;
import com.voicetransl.course.audit.AuditService;
import com.voicetransl.course.common.ApiResponse;
import com.voicetransl.course.security.UserPrincipal;
import com.voicetransl.course.user.UserResponse;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/admin")
@Tag(name = "管理员")
public class AdminController {
    private final AdminUserService users;
    private final AuditService audit;

    public AdminController(AdminUserService users, AuditService audit) {
        this.users = users;
        this.audit = audit;
    }

    @GetMapping("/users")
    @Operation(summary = "分页查询用户", description = "限 ADMIN。按用户名片段、角色或状态筛选。")
    public ApiResponse<AdminPage<UserResponse>> users(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal actor,
            @RequestParam(required = false) String username,
            @RequestParam(required = false) String role,
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "20") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(users.search(actor, username, role, status, limit, offset));
    }

    @PutMapping("/users/{id}/status")
    @Operation(summary = "启用或禁用普通账号", description = "限 ADMIN。禁用后拒绝该账号的后续 JWT 请求。")
    public ApiResponse<UserResponse> setStatus(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal actor,
            @PathVariable long id,
            @RequestBody StatusUpdate request) {
        return ApiResponse.success(users.setStatus(actor, id, request.status()));
    }

    @GetMapping("/audit-logs")
    @Operation(summary = "分页查询操作审计", description = "限 ADMIN。按操作者用户名片段、HTTP 方法或状态码筛选。")
    public ApiResponse<AdminPage<AuditLog>> audit(
            @Parameter(hidden = true) @AuthenticationPrincipal UserPrincipal actor,
            @RequestParam(required = false) String username,
            @RequestParam(required = false) String method,
            @RequestParam(required = false) Integer status,
            @RequestParam(defaultValue = "20") int limit,
            @RequestParam(defaultValue = "0") int offset) {
        return ApiResponse.success(audit.search(actor, username, method, status, limit, offset));
    }

    public record StatusUpdate(String status) {
    }
}
