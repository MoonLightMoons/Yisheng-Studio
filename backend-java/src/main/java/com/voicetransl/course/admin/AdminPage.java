package com.voicetransl.course.admin;

import com.voicetransl.course.common.ApiException;
import java.util.List;
import org.springframework.http.HttpStatus;

public record AdminPage<T>(List<T> items, long total, int limit, int offset) {
    public static void validate(int limit, int offset) {
        if (limit < 1 || limit > 100 || offset < 0) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "分页参数无效");
        }
    }
}
