package com.voicetransl.course.business;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;

import org.springframework.http.HttpStatus;

import java.util.UUID;

/** Shared validation and JSON conversion for course business resources. */
final class BusinessSupport {
    private BusinessSupport() {}

    public static void admin(UserPrincipal u) {
        if (!"ADMIN".equals(u.role()))
            throw new ApiException(HttpStatus.FORBIDDEN, "FORBIDDEN", "仅管理员可修改工作流");
    }

    static ApiException missing() {
        return new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "资源不存在");
    }

    static ApiException conflict() {
        return new ApiException(HttpStatus.CONFLICT, "REVISION_CONFLICT", "资源已修改，请刷新后重试");
    }

    static ApiException invalid(String message) {
        return new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", message);
    }

    static String id() {
        return UUID.randomUUID().toString();
    }

    static String safeId(String value) {
        try {
            if (!UUID.fromString(value).toString().equals(value)) throw missing();
            return value;
        } catch (IllegalArgumentException e) {
            throw missing();
        }
    }

    static String cleanName(String value) {
        String cleaned = value.trim();
        if (cleaned.isBlank() || cleaned.chars().anyMatch(c -> c < 32 || c == 127))
            throw invalid("名称无效");
        return cleaned;
    }

    static String text(String value) {
        return value == null ? "" : value;
    }

    static String encode(ObjectMapper json, Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
    }

    static JsonNode decode(ObjectMapper json, String value) {
        try {
            return json.readTree(value);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
    }
}
