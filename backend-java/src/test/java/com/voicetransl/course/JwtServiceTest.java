package com.voicetransl.course;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.voicetransl.course.security.JwtProperties;
import com.voicetransl.course.security.JwtService;
import io.jsonwebtoken.Jwts;
import java.time.Instant;
import java.util.Base64;
import java.util.Date;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

class JwtServiceTest {
    private static final byte[] BYTES = new byte[64];
    private static final String SECRET = Base64.getEncoder().encodeToString(BYTES);

    @Configuration(proxyBeanMethods = false)
    @EnableConfigurationProperties(JwtProperties.class)
    static class JwtOnly {
        @Bean JwtService jwtService(JwtProperties properties) { return new JwtService(properties); }
    }

    @Test
    void missingOrWeakExternalSecretFailsContextStartup() {
        for (String value : new String[] {"", "not-base64", Base64.getEncoder().encodeToString(new byte[31])}) {
            new ApplicationContextRunner().withUserConfiguration(JwtOnly.class)
                    .withPropertyValues("app.jwt.secret=" + value).run(context -> assertThat(context).hasFailed());
        }
        new ApplicationContextRunner().withUserConfiguration(JwtOnly.class)
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void validJwtIsHs256AndInvalidClaimsOrAlgorithmsAreRejected() {
        JwtService service = new JwtService(new JwtProperties(SECRET, "voicetransl-course", 3600));
        assertThat(service.verify(service.issue(42))).isEqualTo(42);
        var key = new SecretKeySpec(BYTES, "HmacSHA256");
        for (String subject : new String[] {"0", "-1", "not-a-user", "9223372036854775808"}) {
            String token = Jwts.builder().issuer("voicetransl-course").subject(subject)
                    .expiration(Date.from(Instant.now().plusSeconds(60))).signWith(key, Jwts.SIG.HS256).compact();
            assertThatThrownBy(() -> service.verify(token)).isInstanceOf(RuntimeException.class);
        }
        String otherIssuer = Jwts.builder().issuer("other").subject("42")
                .expiration(Date.from(Instant.now().plusSeconds(60))).signWith(key, Jwts.SIG.HS256).compact();
        assertThatThrownBy(() -> service.verify(otherIssuer)).isInstanceOf(RuntimeException.class);
        String missingExpiry = Jwts.builder().issuer("voicetransl-course").subject("42").signWith(key, Jwts.SIG.HS256).compact();
        assertThatThrownBy(() -> service.verify(missingExpiry)).isInstanceOf(RuntimeException.class);
        var strongerKey = new SecretKeySpec(BYTES, "HmacSHA512");
        String otherAlgorithm = Jwts.builder().issuer("voicetransl-course").subject("42")
                .expiration(Date.from(Instant.now().plusSeconds(60))).signWith(strongerKey, Jwts.SIG.HS512).compact();
        assertThatThrownBy(() -> service.verify(otherAlgorithm)).isInstanceOf(RuntimeException.class);
    }
}
