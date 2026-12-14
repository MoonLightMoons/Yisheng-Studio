package com.voicetransl.course.auth;

import com.voicetransl.course.user.UserResponse;

public record LoginResponse(
        String accessToken, String tokenType, long expiresIn, UserResponse user) {
    @Override
    public String toString() {
        return "LoginResponse[accessToken=REDACTED]";
    }
}
