package com.voicetransl.course;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.options;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.voicetransl.course.security.JwtProperties;
import com.voicetransl.course.auth.AuthService;
import com.voicetransl.course.auth.RegisterRequest;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.user.UserEntity;
import com.voicetransl.course.user.UserMapper;
import io.jsonwebtoken.Jwts;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Base64;
import java.util.Date;
import java.util.HashMap;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import javax.crypto.spec.SecretKeySpec;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.autoconfigure.web.servlet.MockMvcPrint;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.transaction.annotation.Transactional;

@SpringBootTest
@AutoConfigureMockMvc(print = MockMvcPrint.NONE)
@Transactional
class AuthIntegrationTest {
    private static final String PASSWORD = "Synthetic-test-password-42";
    @Autowired MockMvc mvc;
    @Autowired ObjectMapper json;
    @Autowired UserMapper users;
    @Autowired JdbcTemplate jdbc;
    @Autowired PasswordEncoder passwords;
    @Autowired JwtProperties jwt;
    @Autowired AuthService auth;
    @Autowired org.springframework.context.ApplicationContext context;

    @DynamicPropertySource
    static void isolatedDatabase(DynamicPropertyRegistry registry) throws Exception {
        Properties properties = new Properties();
        try (InputStream stream = Files.newInputStream(Path.of(".local", "test.properties"))) {
            properties.load(stream);
        }
        String url = properties.getProperty("spring.datasource.url", "");
        String username = properties.getProperty("spring.datasource.username", "");
        if (!url.matches("jdbc:mysql://(?:127\\.0\\.0\\.1|localhost):[0-9]+/voicetransl_course_test(?:\\?.*)?")
                || !username.equals("voicetransl_test")) {
            throw new IllegalStateException("Tests require the dedicated local voicetransl_course_test database and account");
        }
        for (String name : properties.stringPropertyNames()) {
            if (name.startsWith("spring.datasource.") || name.startsWith("app.jwt.")) {
                registry.add(name, () -> properties.getProperty(name));
            }
        }
        registry.add("spring.sql.init.mode", () -> "never");
    }

    @BeforeEach
    void verifyIsolation() {
        assertThat(jdbc.queryForObject("SELECT DATABASE()", String.class)).isEqualTo("voicetransl_course_test");
    }

    private String username() { return "test_" + UUID.randomUUID().toString().replace("-", "").substring(0, 20); }

    private JsonNode body(MvcResult result) throws Exception {
        return json.readTree(result.getResponse().getContentAsByteArray());
    }

    private JsonNode register(String username, String password) throws Exception {
        return body(mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username, "password", password))))
                .andExpect(status().isCreated()).andReturn()).path("data");
    }

    private JsonNode login(String username, String password) throws Exception {
        return body(mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username, "password", password))))
                .andExpect(status().isOk()).andReturn()).path("data");
    }

    @Test
    void registrationLoginAndCurrentUserUseMysqlAndBcrypt() throws Exception {
        assertThat(context.getBeansOfType(org.springframework.security.core.userdetails.UserDetailsService.class)).isEmpty();
        String username = username();
        JsonNode user = register(username.toUpperCase(java.util.Locale.ROOT), PASSWORD);
        assertThat(user.path("username").asText()).isEqualTo(username);
        assertThat(user.path("displayName").asText()).isEqualTo(username);
        assertThat(user.path("role").asText()).isEqualTo("USER");
        assertThat(user.has("passwordHash") || user.has("password")).isFalse();
        UserEntity stored = users.selectById(user.path("id").asLong());
        assertThat(stored.getPasswordHash()).isNotEqualTo(PASSWORD).startsWith("$2");
        assertThat(passwords.matches(PASSWORD, stored.getPasswordHash())).isTrue();
        assertThat(stored.getCreatedAt()).isNotNull();
        JsonNode result = login(username.toUpperCase(java.util.Locale.ROOT), PASSWORD);
        assertThat(result.path("tokenType").asText()).isEqualTo("Bearer");
        assertThat(result.path("expiresIn").asLong()).isPositive();
        mvc.perform(get("/api/v1/users/me")).andExpect(status().isUnauthorized());
        JsonNode current = body(mvc.perform(get("/api/v1/users/me")
                .header("Authorization", "Bearer " + result.path("accessToken").asText()))
                .andExpect(status().isOk()).andReturn()).path("data");
        assertThat(current.path("id").asLong()).isEqualTo(stored.getId());
        assertThat(current.has("passwordHash")).isFalse();
    }

    @Test
    void duplicateNormalizedUsernameIsConflict() throws Exception {
        String username = username();
        register(username, PASSWORD);
        mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username.toUpperCase(java.util.Locale.ROOT), "password", PASSWORD))))
                .andExpect(status().isConflict());
    }

    @Test
    void concurrentRegistrationsAreProtectedByMysqlUniqueConstraint() throws Exception {
        String username = username();
        CountDownLatch start = new CountDownLatch(1);
        // Worker transactions cannot join the test thread's rollback transaction.
        // Delete only this test's random username in the guarded test database.
        try (var pool = Executors.newFixedThreadPool(2)) {
            var attempt = (java.util.concurrent.Callable<Integer>) () -> {
                start.await(5, TimeUnit.SECONDS);
                try {
                    auth.register(new RegisterRequest(username, PASSWORD, null));
                    return 201;
                } catch (ApiException error) {
                    return error.status().value();
                }
            };
            var first = pool.submit(attempt);
            var second = pool.submit(attempt);
            start.countDown();
            assertThat(java.util.List.of(first.get(20, TimeUnit.SECONDS), second.get(20, TimeUnit.SECONDS)))
                    .containsExactlyInAnyOrder(201, 409);
        } finally {
            // This transaction rolls back, so cleanup must commit on its own connection.
            try (var connection = jdbc.getDataSource().getConnection();
                 var statement = connection.prepareStatement("DELETE FROM vt_user WHERE username = ?")) {
                statement.setString(1, username);
                statement.executeUpdate();
                if (!connection.getAutoCommit()) connection.commit();
            }
        }
    }

    @Test
    void wrongPasswordAndMissingUserHaveSameSafeFailure() throws Exception {
        String username = username();
        register(username, PASSWORD);
        JsonNode incorrect = body(mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username, "password", "wrong-password"))))
                .andExpect(status().isUnauthorized()).andReturn());
        JsonNode missing = body(mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username(), "password", "wrong-password"))))
                .andExpect(status().isUnauthorized()).andReturn());
        assertThat(incorrect).isEqualTo(missing);
        assertThat(incorrect.path("code").asText()).isEqualTo("INVALID_CREDENTIALS");
    }

    @Test
    void expiredTamperedAndInactiveUserTokensAreRejected() throws Exception {
        String username = username();
        JsonNode user = register(username, PASSWORD);
        String token = login(username, PASSWORD).path("accessToken").asText();
        String[] pieces = token.split("\\.");
        String signature = (pieces[2].charAt(0) == 'A' ? "B" : "A") + pieces[2].substring(1);
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + pieces[0] + "." + pieces[1] + "." + signature))
                .andExpect(status().isUnauthorized());
        var key = new SecretKeySpec(Base64.getDecoder().decode(jwt.secret()), "HmacSHA256");
        String expired = Jwts.builder().issuer(jwt.issuer()).subject(user.path("id").asText())
                .expiration(Date.from(Instant.now().minusSeconds(30))).signWith(key, Jwts.SIG.HS256).compact();
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + expired)).andExpect(status().isUnauthorized());
        UserEntity stored = users.selectById(user.path("id").asLong());
        stored.setStatus("DISABLED");
        users.updateById(stored);
        mvc.perform(get("/api/v1/users/me").header("Authorization", "Bearer " + token)).andExpect(status().isUnauthorized());
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username, "password", PASSWORD))))
                .andExpect(status().isUnauthorized());
    }

    @ParameterizedTest
    @ValueSource(strings = {"role", "id", "passwordHash", "status"})
    void privilegedRegistrationFieldsAreRejected(String field) throws Exception {
        Map<String, Object> request = new HashMap<>();
        request.put("username", username());
        request.put("password", PASSWORD);
        request.put(field, field.equals("id") ? 1 : "ADMIN");
        mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(request))).andExpect(status().isBadRequest());
    }

    @ParameterizedTest
    @ValueSource(strings = {"ab", "with space", "x' OR 1=1 --", "abcdefghijklmnopqrstuvwxyz1234567"})
    void invalidUsernamesFailWithoutDatabaseDetails(String username) throws Exception {
        JsonNode result = body(mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username, "password", PASSWORD))))
                .andExpect(status().isBadRequest()).andReturn());
        assertThat(result.path("code").asText()).isEqualTo("VALIDATION_ERROR");
    }

    @Test
    void utf8PasswordBoundaryIsEnforcedWithoutTruncation() throws Exception {
        String accepted = "界".repeat(24);
        String username = username();
        register(username, accepted);
        login(username, accepted);
        for (String invalid : new String[] {"short", "界".repeat(25), "a".repeat(73)}) {
            mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                    .content(json.writeValueAsBytes(Map.of("username", username(), "password", invalid))))
                    .andExpect(status().isBadRequest());
        }
        mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username(), "password", PASSWORD, "displayName", "x".repeat(81)))))
                .andExpect(status().isBadRequest());
    }

    @Test
    void passwordWhitespaceIsPreservedAndMalformedJsonIsRejected() throws Exception {
        String username = username();
        String password = "  padded password  ";
        register(username, password);
        login(username, password);
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", username, "password", password.trim()))))
                .andExpect(status().isUnauthorized());
        mvc.perform(post("/api/v1/auth/register").contentType(MediaType.APPLICATION_JSON)
                .content("{} {}"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void frameworkErrorsPreserveHttpStatusWithoutInternalDetails() throws Exception {
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.TEXT_PLAIN).content("synthetic"))
                .andExpect(status().isUnsupportedMediaType());
        mvc.perform(post("/api/v1/health"))
                .andExpect(status().isMethodNotAllowed());
        String token = loginAfterRegistration();
        mvc.perform(get("/api/v1/missing").header("Authorization", "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    private String loginAfterRegistration() throws Exception {
        String username = username();
        register(username, PASSWORD);
        return login(username, PASSWORD).path("accessToken").asText();
    }

    @Test
    void administratorCanSearchAndChangeOrdinaryUserStatusWithAudit() throws Exception {
        String adminName = username();
        JsonNode admin = register(adminName, PASSWORD);
        long adminId = admin.path("id").asLong();
        jdbc.update("UPDATE vt_user SET role = 'ADMIN' WHERE id = ?", adminId);
        String adminToken = "Bearer " + login(adminName, PASSWORD).path("accessToken").asText();

        String userName = username();
        long userId = register(userName, PASSWORD).path("id").asLong();
        String userToken = "Bearer " + login(userName, PASSWORD).path("accessToken").asText();
        String otherAdmin = username();
        long otherAdminId = register(otherAdmin, PASSWORD).path("id").asLong();
        jdbc.update("UPDATE vt_user SET role = 'ADMIN' WHERE id = ?", otherAdminId);

        mvc.perform(get("/api/v1/admin/users"))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/admin/users").header("Authorization", userToken))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/admin/audit-logs").header("Authorization", userToken))
                .andExpect(status().isForbidden());

        for (long protectedId : new long[] {adminId, otherAdminId}) {
            mvc.perform(put("/api/v1/admin/users/{id}/status", protectedId)
                    .header("Authorization", adminToken)
                    .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"DISABLED\"}"))
                    .andExpect(status().isForbidden());
        }
        mvc.perform(put("/api/v1/admin/users/{id}/status", Long.MAX_VALUE)
                .header("Authorization", adminToken)
                .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"DISABLED\"}"))
                .andExpect(status().isNotFound());
        mvc.perform(put("/api/v1/admin/users/{id}/status", userId).header("Authorization", adminToken)
                .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"INVALID\"}"))
                .andExpect(status().isBadRequest());
        mvc.perform(put("/api/v1/admin/users/{id}/status", userId).header("Authorization", adminToken)
                .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"DISABLED\"}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/v1/users/me").header("Authorization", userToken))
                .andExpect(status().isUnauthorized());
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                .content(json.writeValueAsBytes(Map.of("username", userName, "password", PASSWORD))))
                .andExpect(status().isUnauthorized());

        JsonNode page = body(mvc.perform(get("/api/v1/admin/users").header("Authorization", adminToken)
                .param("username", userName.toUpperCase(java.util.Locale.ROOT))
                .param("status", "DISABLED").param("role", "USER").param("limit", "1"))
                .andExpect(status().isOk()).andReturn()).path("data");
        assertThat(page.path("total").asLong()).isEqualTo(1);
        assertThat(page.path("items").get(0).path("id").asLong()).isEqualTo(userId);
        assertThat(page.path("items").get(0).has("passwordHash")).isFalse();
        assertThat(body(mvc.perform(get("/api/v1/admin/users").header("Authorization", adminToken)
                .param("username", userName).param("offset", "1"))
                .andExpect(status().isOk()).andReturn()).at("/data/items").isEmpty()).isTrue();

        JsonNode audit = body(mvc.perform(get("/api/v1/admin/audit-logs").header("Authorization", adminToken)
                .param("username", adminName).param("method", "PUT").param("status", "200").param("limit", "1"))
                .andExpect(status().isOk()).andReturn()).path("data");
        assertThat(audit.path("total").asLong()).isEqualTo(1);
        JsonNode event = audit.path("items").get(0);
        assertThat(event.path("route").asText()).isEqualTo("/api/v1/admin/users/{id}/status");
        assertThat(event.path("userId").asLong()).isEqualTo(adminId);
        assertThat(event.path("durationMs").asLong()).isNotNegative();
        assertThat(event.toString()).doesNotContain(adminToken, PASSWORD);

        mvc.perform(put("/api/v1/admin/users/{id}/status", userId).header("Authorization", adminToken)
                .contentType(MediaType.APPLICATION_JSON).content("{\"status\":\"ACTIVE\"}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/v1/users/me").header("Authorization", userToken)).andExpect(status().isOk());
    }

    @Test
    void healthKnife4jOpenApiAndCorsHaveExpectedPublicBoundaries() throws Exception {
        mvc.perform(get("/api/v1/health")).andExpect(status().isOk());
        String page = mvc.perform(get("/doc.html")).andExpect(status().isOk())
                .andReturn().getResponse().getContentAsString();
        var script = java.util.regex.Pattern.compile("<script[^>]*src=[\"']?([^\"' >]+)")
                .matcher(page);
        assertThat(script.find()).isTrue();
        String scriptPath = script.group(1);
        if (!scriptPath.startsWith("/")) scriptPath = "/" + scriptPath;
        mvc.perform(get(scriptPath)).andExpect(status().isOk());
        JsonNode swaggerConfig = body(mvc.perform(get("/v3/api-docs/swagger-config"))
                .andExpect(status().isOk()).andReturn());
        assertThat(swaggerConfig.path("url").asText()).isEqualTo("/v3/api-docs");
        MvcResult documentation = mvc.perform(get("/v3/api-docs")).andReturn();
        assertThat(documentation.getResolvedException()).isNull();
        assertThat(documentation.getResponse().getStatus()).isEqualTo(200);
        JsonNode document = body(documentation);
        assertThat(document.at("/components/securitySchemes/bearerAuth/scheme").asText()).isEqualTo("bearer");
        assertThat(document.at("/paths/~1api~1v1~1users~1me/get").isMissingNode()).isFalse();
        assertThat(document.at("/security/0/bearerAuth").isArray()).isTrue();
        assertThat(document.at("/paths/~1api~1v1~1users~1me/get/security").isMissingNode()).isTrue();
        for (String operation : new String[] {"/~1api~1v1~1auth~1register/post",
                "/~1api~1v1~1auth~1login/post", "/~1api~1v1~1health/get"}) {
            JsonNode security = document.at("/paths" + operation + "/security");
            assertThat(security.isArray()).isTrue();
            assertThat(security).isEmpty();
        }
        var accepted = mvc.perform(options("/api/v1/users/me").header("Origin", "http://localhost:5181")
                .header("Access-Control-Request-Method", "GET").header("Access-Control-Request-Headers", "Authorization"))
                .andExpect(status().isOk()).andReturn().getResponse();
        assertThat(accepted.getHeader("Access-Control-Allow-Origin")).isEqualTo("http://localhost:5181");
        assertThat(accepted.getHeader("Access-Control-Allow-Credentials")).isNull();
        mvc.perform(options("/api/v1/users/me").header("Origin", "https://untrusted.invalid")
                .header("Access-Control-Request-Method", "GET")).andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/private")).andExpect(status().isUnauthorized());
    }
}
