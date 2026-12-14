package com.voicetransl.course.audit;

import java.time.LocalDateTime;

public record AuditLog(
        long id, Long userId, String username, String method, String route,
        int status, long durationMs, LocalDateTime createdAt) {
}
