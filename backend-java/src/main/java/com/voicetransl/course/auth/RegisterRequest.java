package com.voicetransl.course.auth;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record RegisterRequest(
        @NotBlank @Pattern(regexp = "[A-Za-z0-9_]{3,32}") String username,
        @ValidPassword String password,
        @Size(max = 80) String displayName) {
    @Override
    public String toString() {
        return "RegisterRequest[password=REDACTED]";
    }
}
