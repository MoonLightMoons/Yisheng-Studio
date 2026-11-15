package com.voicetransl.course.security;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.mock.web.MockHttpServletRequest;

class CorsConfigurationTest {
    @Test
    void explicitlyConfiguredDeploymentOriginsAreSupported() {
        var source = new SecurityConfiguration().corsConfigurationSource(
                "https://course.example.org,http://192.0.2.10:5181");
        var configuration = source.getCorsConfiguration(new MockHttpServletRequest("GET", "/api/v1/users/me"));
        assertThat(configuration).isNotNull();
        assertThat(configuration.checkOrigin("https://course.example.org")).isEqualTo("https://course.example.org");
        assertThat(configuration.checkOrigin("http://192.0.2.10:5181")).isEqualTo("http://192.0.2.10:5181");
        assertThat(configuration.checkOrigin("https://unknown.example.org")).isNull();
        assertThat(configuration.getAllowCredentials()).isFalse();
    }

    @ParameterizedTest
    @ValueSource(strings = {"*", "https://*.example.org", "https://user@example.org", "https://example.org/",
            "https://example.org/path", "https://example.org?x=1", "https://example.org#fragment",
            "file:///tmp", "https://example.org:65536", "https://example.org:0", "", ","})
    void invalidOrOverbroadOriginsFailStartup(String origin) {
        assertThatThrownBy(() -> new SecurityConfiguration().corsConfigurationSource(origin))
                .isInstanceOf(IllegalStateException.class);
    }
}
