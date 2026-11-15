package com.voicetransl.course;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.voicetransl.course.health.HealthController;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.jdbc.core.JdbcTemplate;

class HealthFailureTest {
    @Test
    void unavailableDatabaseIs503WithoutSqlOrCredentialDetails() {
        JdbcTemplate database = mock(JdbcTemplate.class);
        when(database.queryForObject("SELECT 1", Integer.class))
                .thenThrow(new DataAccessResourceFailureException("synthetic SQL and database credential"));
        var result = new HealthController(database).health();
        assertThat(result.getStatusCode().value()).isEqualTo(503);
        assertThat(result.getBody().code()).isEqualTo("DATABASE_UNAVAILABLE");
        assertThat(result.getBody().message()).doesNotContain("SQL", "credential");
    }
}
