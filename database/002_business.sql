-- Additive course business schema. Apply explicitly to the selected course database.
SET NAMES utf8mb4;
CREATE TABLE IF NOT EXISTS vt_project (
 id CHAR(36) PRIMARY KEY, owner_user_id BIGINT NOT NULL, name VARCHAR(120) NOT NULL,
 description TEXT NOT NULL, revision INT NOT NULL DEFAULT 1, deleted BOOLEAN NOT NULL DEFAULT FALSE,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 KEY ix_project_owner (owner_user_id,created_at),
 FOREIGN KEY (owner_user_id) REFERENCES vt_user(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS vt_asset (
 id CHAR(36) PRIMARY KEY, project_id CHAR(36) NOT NULL, filename VARCHAR(255) NOT NULL,
 source_language VARCHAR(80) NOT NULL, size BIGINT NOT NULL, media_type VARCHAR(120) NOT NULL,
 storage_key CHAR(36) NOT NULL UNIQUE, sha256 CHAR(64) NOT NULL, deleted BOOLEAN NOT NULL DEFAULT FALSE,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 KEY ix_asset_project (project_id,created_at), FOREIGN KEY (project_id) REFERENCES vt_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS vt_audio_group (
 id CHAR(36) PRIMARY KEY, project_id CHAR(36) NOT NULL, name VARCHAR(120) NOT NULL,
 background TEXT NOT NULL, mode VARCHAR(20) NOT NULL, revision INT NOT NULL DEFAULT 1,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 KEY ix_group_project (project_id,created_at), FOREIGN KEY (project_id) REFERENCES vt_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS vt_audio_group_item (
 group_id CHAR(36) NOT NULL, position INT NOT NULL, asset_id CHAR(36) NOT NULL,
 PRIMARY KEY (group_id,position), UNIQUE KEY uk_group_asset(group_id,asset_id),
 FOREIGN KEY (group_id) REFERENCES vt_audio_group(id) ON DELETE CASCADE,
 FOREIGN KEY (asset_id) REFERENCES vt_asset(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS vt_workflow (
 id CHAR(36) PRIMARY KEY, name VARCHAR(120) NOT NULL, description TEXT NOT NULL,
 revision INT NOT NULL DEFAULT 1, graph_json JSON NOT NULL, enabled BOOLEAN NOT NULL DEFAULT TRUE,
 created_by BIGINT NOT NULL, updated_by BIGINT NOT NULL,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 FOREIGN KEY (created_by) REFERENCES vt_user(id), FOREIGN KEY (updated_by) REFERENCES vt_user(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS vt_workflow_version (
 workflow_id CHAR(36) NOT NULL, version INT NOT NULL, draft_revision INT NOT NULL,
 graph_json JSON NOT NULL, bindings_json JSON NOT NULL, created_by BIGINT NOT NULL,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 PRIMARY KEY(workflow_id,version), UNIQUE KEY uk_workflow_revision(workflow_id,draft_revision),
 FOREIGN KEY (workflow_id) REFERENCES vt_workflow(id), FOREIGN KEY (created_by) REFERENCES vt_user(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS vt_execution (
 id CHAR(36) PRIMARY KEY, project_id CHAR(36) NOT NULL, workflow_id CHAR(36) NOT NULL,
 workflow_version INT NOT NULL, requested_by BIGINT NOT NULL, snapshot_json JSON NOT NULL,
 status VARCHAR(32) NOT NULL DEFAULT 'SUBMITTING',
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 KEY ix_execution_project(project_id,created_at),
 FOREIGN KEY(project_id) REFERENCES vt_project(id),
 FOREIGN KEY(workflow_id,workflow_version) REFERENCES vt_workflow_version(workflow_id,version),
 FOREIGN KEY(requested_by) REFERENCES vt_user(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
