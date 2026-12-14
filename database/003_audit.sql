SET NAMES utf8mb4;
SET time_zone = '+00:00';

CREATE TABLE IF NOT EXISTS vt_operation_audit (
    id BIGINT NOT NULL AUTO_INCREMENT,
    user_id BIGINT NULL,
    username VARCHAR(32) COLLATE utf8mb4_0900_as_cs NULL,
    method VARCHAR(16) NOT NULL,
    route VARCHAR(255) NOT NULL,
    status SMALLINT UNSIGNED NOT NULL,
    duration_ms BIGINT UNSIGNED NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    KEY ix_vt_audit_method_id (method, id),
    KEY ix_vt_audit_status_id (status, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;
