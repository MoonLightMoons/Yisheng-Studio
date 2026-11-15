package com.voicetransl.course.health;

import com.voicetransl.course.common.ApiResponse;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.security.SecurityRequirements;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@SecurityRequirements
public class HealthController {
    private final JdbcTemplate database;

    public HealthController(JdbcTemplate database) {
        this.database = database;
    }

    @GetMapping("/api/v1/health")
    @Operation(summary = "应用与数据库健康检查")
    public ResponseEntity<ApiResponse<HealthStatus>> health() {
        try {
            Integer result = database.queryForObject("SELECT 1", Integer.class);
            if (Integer.valueOf(1).equals(result)) {
                return ResponseEntity.ok(ApiResponse.success(new HealthStatus("ok", "up")));
            }
        } catch (DataAccessException ignored) {
            // Public health must not disclose SQL, connection details or credentials.
        }
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE).body(
                new ApiResponse<>("DATABASE_UNAVAILABLE", "数据库暂不可用", new HealthStatus("down", "down")));
    }

    public record HealthStatus(String status, String database) { }
}
