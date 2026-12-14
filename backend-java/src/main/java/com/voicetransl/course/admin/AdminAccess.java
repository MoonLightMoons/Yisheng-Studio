package com.voicetransl.course.admin;

import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;
import org.springframework.http.HttpStatus;

public final class AdminAccess {
    private AdminAccess() {
    }

    public static void require(UserPrincipal actor) {
        if (actor == null || !"ADMIN".equals(actor.role())) {
            throw new ApiException(HttpStatus.FORBIDDEN, "FORBIDDEN", "无权访问");
        }
    }
}
