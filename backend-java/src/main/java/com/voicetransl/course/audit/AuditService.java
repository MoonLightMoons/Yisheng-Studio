package com.voicetransl.course.audit;

import com.voicetransl.course.admin.AdminAccess;
import com.voicetransl.course.admin.AdminPage;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;
import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.Locale;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuditService {
    private final NamedParameterJdbcTemplate jdbc;

    public AuditService(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    void record(Long userId, String username, String method, String route, int status, long durationMs) {
        var parameters = new HashMap<String, Object>();
        parameters.put("userId", userId);
        parameters.put("username", username);
        parameters.put("method", method);
        parameters.put("route", route);
        parameters.put("status", status);
        parameters.put("durationMs", durationMs);
        jdbc.update("""
                INSERT INTO vt_operation_audit (user_id, username, method, route, status, duration_ms)
                VALUES (:userId, :username, :method, :route, :status, :durationMs)
                """, parameters);
    }

    @Transactional(readOnly = true)
    public AdminPage<AuditLog> search(
            UserPrincipal actor, String username, String method, Integer status, int limit, int offset) {
        AdminAccess.require(actor);
        AdminPage.validate(limit, offset);
        if ((username != null && !username.matches("[A-Za-z0-9_]{0,32}"))
                || (method != null && !method.matches("[A-Z]{1,16}"))
                || (status != null && (status < 100 || status > 599))) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "审计筛选参数无效");
        }

        var criteria = new StringBuilder();
        var parameters = new HashMap<String, Object>();
        if (username != null && !username.isEmpty()) {
            criteria.append(" AND LOCATE(:username, username) > 0");
            parameters.put("username", username.toLowerCase(Locale.ROOT));
        }
        if (method != null) {
            criteria.append(" AND method = :method");
            parameters.put("method", method);
        }
        if (status != null) {
            criteria.append(" AND status = :status");
            parameters.put("status", status);
        }
        String from = " FROM vt_operation_audit WHERE 1 = 1" + criteria;
        long total = jdbc.queryForObject("SELECT COUNT(*)" + from, parameters, Long.class);
        parameters.put("limit", limit);
        parameters.put("offset", offset);
        var rows = jdbc.query("""
                SELECT id, user_id, username, method, route, status, duration_ms, created_at
                """ + from + " ORDER BY id DESC LIMIT :limit OFFSET :offset", parameters,
                (rs, row) -> new AuditLog(rs.getLong("id"), rs.getObject("user_id", Long.class),
                        rs.getString("username"), rs.getString("method"), rs.getString("route"),
                        rs.getInt("status"), rs.getLong("duration_ms"),
                        rs.getObject("created_at", LocalDateTime.class)));
        return new AdminPage<>(rows, total, limit, offset);
    }
}
