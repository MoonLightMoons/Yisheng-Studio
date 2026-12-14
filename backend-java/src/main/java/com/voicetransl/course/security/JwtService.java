package com.voicetransl.course.security;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jwts;

import org.springframework.stereotype.Service;

import java.time.Instant;
import java.util.Base64;
import java.util.Date;

import javax.crypto.SecretKey;
import javax.crypto.spec.SecretKeySpec;

@Service
public class JwtService {
    private final JwtProperties properties;
    private final SecretKey key;

    public JwtService(JwtProperties properties) {
        this.properties = properties;
        byte[] decoded;
        try {
            decoded = Base64.getDecoder().decode(properties.secret());
        } catch (IllegalArgumentException error) {
            throw new IllegalStateException("JWT密钥必须配置为至少32字节的Base64值");
        }
        if (decoded.length < 32
                || properties.issuer() == null
                || properties.issuer().isBlank()
                || properties.ttlSeconds() < 1
                || properties.ttlSeconds() > 86400) {
            throw new IllegalStateException("JWT配置无效：需要至少32字节的密钥、issuer及1至86400秒有效期");
        }
        key = new SecretKeySpec(decoded, "HmacSHA256");
    }

    public String issue(long userId) {
        if (userId <= 0) throw new IllegalArgumentException("Invalid user id");
        Instant now = Instant.now();
        return Jwts.builder()
                .issuer(properties.issuer())
                .subject(Long.toString(userId))
                .issuedAt(Date.from(now))
                .expiration(Date.from(now.plusSeconds(expiresIn())))
                .signWith(key, Jwts.SIG.HS256)
                .compact();
    }

    public long expiresIn() {
        return properties.ttlSeconds();
    }

    /** Checks the signature, configured issuer and expiration before returning the user ID. */
    public long verify(String token) {
        Claims claims =
                Jwts.parser()
                        .verifyWith(key)
                        .requireIssuer(properties.issuer())
                        .sig()
                        .clear()
                        .add(Jwts.SIG.HS256)
                        .and()
                        .build()
                        .parseSignedClaims(token)
                        .getPayload();
        String subject = claims.getSubject();
        if (subject == null
                || !subject.matches("[1-9][0-9]{0,18}")
                || claims.getExpiration() == null
                || !claims.getExpiration().toInstant().isAfter(Instant.now())) {
            throw new IllegalArgumentException("Invalid token claims");
        }
        return Long.parseLong(subject);
    }
}
