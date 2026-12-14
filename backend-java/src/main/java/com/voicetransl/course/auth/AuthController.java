package com.voicetransl.course.auth;

import com.voicetransl.course.audit.OperationAuditInterceptor;
import com.voicetransl.course.common.ApiResponse;
import com.voicetransl.course.user.UserResponse;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.security.SecurityRequirements;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/auth")
public class AuthController {
    private final AuthService auth;

    public AuthController(AuthService auth) {
        this.auth = auth;
    }

    @PostMapping("/register")
    @ResponseStatus(HttpStatus.CREATED)
    @SecurityRequirements
    @Operation(summary = "注册普通用户")
    public ApiResponse<UserResponse> register(
            @Valid @RequestBody RegisterRequest request, HttpServletRequest servletRequest) {
        UserResponse user = auth.register(request);
        OperationAuditInterceptor.confirmActor(servletRequest, user.id(), user.username());
        return ApiResponse.success(user);
    }

    @PostMapping("/login")
    @SecurityRequirements
    @Operation(summary = "登录并签发Bearer Token")
    public ApiResponse<LoginResponse> login(
            @Valid @RequestBody LoginRequest request, HttpServletRequest servletRequest) {
        LoginResponse session = auth.login(request);
        OperationAuditInterceptor.confirmActor(servletRequest, session.user().id(), session.user().username());
        return ApiResponse.success(session);
    }
}
