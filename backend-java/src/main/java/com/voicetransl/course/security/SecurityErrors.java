package com.voicetransl.course.security;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.voicetransl.course.common.ApiResponse;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;

@Component
public class SecurityErrors {
    private final ObjectMapper json;
    public SecurityErrors(ObjectMapper json) { this.json = json; }

    public void unauthorized(HttpServletResponse response) throws IOException {
        write(response, 401, "UNAUTHORIZED", "认证无效或已过期");
    }

    public void forbidden(HttpServletResponse response) throws IOException {
        write(response, 403, "FORBIDDEN", "无权访问");
    }

    public void unavailable(HttpServletResponse response) throws IOException {
        write(response, 503, "SERVICE_UNAVAILABLE", "服务暂不可用");
    }

    private void write(HttpServletResponse response, int status, String code, String message) throws IOException {
        response.setStatus(status);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        json.writeValue(response.getOutputStream(), ApiResponse.error(code, message));
    }
}
