package com.voicetransl.course.security;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties("app.jwt")
public record JwtProperties(@DefaultValue("") String secret,
                            @DefaultValue("voicetransl-course") String issuer,
                            @DefaultValue("3600") long ttlSeconds) {
    @Override
    public String toString() { return "JwtProperties[secret=REDACTED]"; }
}
