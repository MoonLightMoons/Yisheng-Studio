-- Apply explicitly to the selected course database; never drops existing data.
SET NAMES utf8mb4;
SET time_zone = '+00:00';

CREATE TABLE IF NOT EXISTS vt_user (
    id BIGINT NOT NULL AUTO_INCREMENT,
    username VARCHAR(32) COLLATE utf8mb4_0900_as_cs NOT NULL,
    display_name VARCHAR(80) NOT NULL,
    password_hash VARCHAR(100) NOT NULL,
    role VARCHAR(16) NOT NULL DEFAULT 'USER',
    status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    UNIQUE KEY uk_vt_user_username (username),
    CONSTRAINT ck_vt_user_username_lower CHECK (
        CHAR_LENGTH(username) > 0 AND username = LOWER(username) AND username = TRIM(username)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;
