-- MySQL 8.4 建表脚本，由 SQLite SCHEMA 机械翻译而来，字段语义一一对应。
-- 时间戳沿用 ISO 字符串（VARCHAR）：全库的比较、排序与 isoformat 读写都按字典序成立。

CREATE TABLE IF NOT EXISTS `users` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `username` VARCHAR(255) UNIQUE,
    UNIQUE KEY `uk_users_username` (`username`),
    `password_hash` LONGTEXT,
    `phone` VARCHAR(191) UNIQUE,
    UNIQUE KEY `uk_users_phone` (`phone`),
    `nickname` VARCHAR(255),
    `role` VARCHAR(255) NOT NULL DEFAULT 'candidate',
    `status` VARCHAR(255) NOT NULL DEFAULT 'active',
    `is_guest` BIGINT NOT NULL DEFAULT 0,
    `wechat_openid` VARCHAR(191) UNIQUE,
    UNIQUE KEY `uk_users_wechat_openid` (`wechat_openid`),
    `wechat_unionid` VARCHAR(191),
    `created_at` VARCHAR(32),
    `last_login_at` VARCHAR(32),
    `failed_logins` BIGINT NOT NULL DEFAULT 0,
    `locked_until` LONGTEXT,
    `ban_reason` LONGTEXT,
    `banned_at` VARCHAR(32),
    `banned_until` LONGTEXT,
    `role_id` BIGINT,
    `delete_at` VARCHAR(32),
    `guest_device_hash` VARCHAR(64) DEFAULT NULL,
    `guest_ip_hash` VARCHAR(64) DEFAULT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_users_username` (`username`),
    KEY `idx_users_guest_device` (`guest_device_hash`),
    KEY `idx_users_guest_ip` (`guest_ip_hash`),
    KEY `idx_users_wechat_unionid` (`wechat_unionid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `sessions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `token` VARCHAR(191) COLLATE utf8mb4_0900_as_cs UNIQUE NOT NULL,
    UNIQUE KEY `uk_sessions_token` (`token`),
    `device_label` VARCHAR(255),
    `user_agent` LONGTEXT,
    `created_at` VARCHAR(32),
    `last_seen_at` VARCHAR(32),
    `expires_at` VARCHAR(32),
    `revoked` BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`),
    KEY `idx_sessions_token` (`token`),
    KEY `idx_sessions_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `login_codes` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `phone` VARCHAR(191) NOT NULL,
    `code` VARCHAR(255) COLLATE utf8mb4_0900_as_cs NOT NULL,
    `purpose` VARCHAR(255)  DEFAULT 'login',
    `created_at` VARCHAR(32),
    `expires_at` VARCHAR(32),
    `used` BIGINT NOT NULL DEFAULT 0,
    `attempts` BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`),
    KEY `idx_login_codes_phone` (`phone`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `oauth_states` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `state` VARCHAR(191) COLLATE utf8mb4_0900_as_cs UNIQUE NOT NULL,
    UNIQUE KEY `uk_oauth_states_state` (`state`),
    `app` LONGTEXT NOT NULL,
    `redirect_uri` LONGTEXT NOT NULL DEFAULT (''),
    `created_at` VARCHAR(32) NOT NULL,
    `used` BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `oauth_tickets` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `ticket` VARCHAR(191) COLLATE utf8mb4_0900_as_cs UNIQUE NOT NULL,
    UNIQUE KEY `uk_oauth_tickets_ticket` (`ticket`),
    `user_id` BIGINT,
    `created_at` VARCHAR(32) NOT NULL,
    `used` BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `resumes` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `filename` LONGTEXT NOT NULL,
    `file_type` VARCHAR(255) NOT NULL,
    `content_text` LONGTEXT NOT NULL,
    `parsed_json` LONGTEXT NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    `domain` VARCHAR(255)  DEFAULT 'it',
    PRIMARY KEY (`id`),
    KEY `idx_resumes_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `screenings` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `resume_id` BIGINT NOT NULL,
    `job_title` LONGTEXT NOT NULL DEFAULT (''),
    `jd_text` LONGTEXT NOT NULL,
    `score` BIGINT NOT NULL,
    `matched_skills` LONGTEXT NOT NULL,
    `missing_skills` LONGTEXT NOT NULL,
    `risks` LONGTEXT NOT NULL,
    `summary` LONGTEXT NOT NULL,
    `verdict` VARCHAR(255) NOT NULL,
    `details_json` LONGTEXT NOT NULL,
    `engine` VARCHAR(255) NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    `domain` VARCHAR(255)  DEFAULT 'it',
    PRIMARY KEY (`id`),
    KEY `idx_screenings_resume` (`resume_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `interviews` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `resume_id` BIGINT NOT NULL,
    `job_title` LONGTEXT NOT NULL DEFAULT (''),
    `jd_text` LONGTEXT NOT NULL DEFAULT (''),
    `mode` VARCHAR(255) NOT NULL DEFAULT 'standard',
    `difficulty` VARCHAR(255) NOT NULL DEFAULT 'adaptive',
    `duration_minutes` BIGINT NOT NULL DEFAULT 20,
    `prep_seconds` BIGINT NOT NULL DEFAULT 30,
    `answer_seconds` BIGINT NOT NULL DEFAULT 180,
    `followup_seconds` BIGINT NOT NULL DEFAULT 90,
    `blueprint_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `settings_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `status` VARCHAR(255) NOT NULL DEFAULT 'ongoing',
    `question_total` BIGINT NOT NULL,
    `current_index` BIGINT NOT NULL DEFAULT 1,
    `client_token` VARCHAR(191) COLLATE utf8mb4_0900_as_cs,
    `env_events_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `difficulty_changes_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `engine` VARCHAR(255) NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    `finished_at` VARCHAR(32),
    `last_active_at` VARCHAR(32),
    `domain` VARCHAR(255)  DEFAULT 'it',
    `round_group` VARCHAR(64) DEFAULT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_interviews_resume` (`resume_id`),
    KEY `idx_interviews_user_created` (`user_id`, `created_at`),
    KEY `idx_interviews_status_created` (`status`, `created_at`),
    UNIQUE KEY `idx_interviews_client_token` (`user_id`, `client_token`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `recordings` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `interview_id` BIGINT NOT NULL,
    `question_index` BIGINT NOT NULL,
    `file_path` VARCHAR(255) NOT NULL,
    `mime` VARCHAR(255) NOT NULL DEFAULT 'video/webm',
    `size_bytes` BIGINT NOT NULL DEFAULT 0,
    `duration` BIGINT NOT NULL DEFAULT 0,
    `transcript` LONGTEXT NOT NULL DEFAULT (''),
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    UNIQUE KEY `uk_recordings_interview_id_question_index` (`interview_id`, `question_index`),
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `questions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `interview_id` BIGINT NOT NULL,
    `idx` BIGINT NOT NULL,
    `text` LONGTEXT NOT NULL,
    `category` VARCHAR(255) NOT NULL,
    `dimension` VARCHAR(255) NOT NULL,
    `difficulty` VARCHAR(255) NOT NULL,
    `hint` LONGTEXT NOT NULL DEFAULT (''),
    `skill_tags` LONGTEXT NOT NULL DEFAULT ('[]'),
    `answer_text` LONGTEXT,
    `code_text` LONGTEXT,
    `answer_score` BIGINT,
    `skipped` BIGINT NOT NULL DEFAULT 0,
    `bank_id` BIGINT,
    `feedback_json` LONGTEXT,
    `follow_up_text` LONGTEXT,
    `follow_up_answer` LONGTEXT,
    `follow_up_score` BIGINT,
    `follow_up_gap` VARCHAR(32) NOT NULL DEFAULT '',
    `follow_up2_text` LONGTEXT,
    `follow_up2_answer` LONGTEXT,
    `follow_up2_score` BIGINT,
    `follow_up2_gap` VARCHAR(32) NOT NULL DEFAULT '',
    `retake_count` BIGINT NOT NULL DEFAULT 0,
    `retake_history_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `started_at` VARCHAR(32),
    `engine` VARCHAR(255),
    `domain` VARCHAR(255)  DEFAULT 'it',
    PRIMARY KEY (`id`),
    KEY `idx_questions_interview` (`interview_id`),
    KEY `idx_questions_interview_idx` (`interview_id`, `idx`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 兼容既有库：为重录历史补列。已有列时走空操作，启动可重复执行。
SET @questions_retake_history_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `questions` ADD COLUMN `retake_history_json` LONGTEXT NOT NULL DEFAULT (''[]'')',
        'SET @questions_retake_history_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'questions'
      AND COLUMN_NAME = 'retake_history_json'
);
PREPARE questions_retake_history_stmt FROM @questions_retake_history_ddl;
EXECUTE questions_retake_history_stmt;
DEALLOCATE PREPARE questions_retake_history_stmt;

-- 兼容既有库：为追问补缺口分类列。已有列时走空操作，启动可重复执行。
SET @questions_follow_up_gap_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `questions` ADD COLUMN `follow_up_gap` VARCHAR(32) NOT NULL DEFAULT ''''',
        'SET @questions_follow_up_gap_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'questions'
      AND COLUMN_NAME = 'follow_up_gap'
);
PREPARE questions_follow_up_gap_stmt FROM @questions_follow_up_gap_ddl;
EXECUTE questions_follow_up_gap_stmt;
DEALLOCATE PREPARE questions_follow_up_gap_stmt;

SET @questions_follow_up2_gap_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `questions` ADD COLUMN `follow_up2_gap` VARCHAR(32) NOT NULL DEFAULT ''''',
        'SET @questions_follow_up2_gap_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'questions'
      AND COLUMN_NAME = 'follow_up2_gap'
);
PREPARE questions_follow_up2_gap_stmt FROM @questions_follow_up2_gap_ddl;
EXECUTE questions_follow_up2_gap_stmt;
DEALLOCATE PREPARE questions_follow_up2_gap_stmt;

-- 兼容既有库：多轮面试分组标识。已有列时走空操作，启动可重复执行。
SET @interviews_round_group_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `interviews` ADD COLUMN `round_group` VARCHAR(64) DEFAULT NULL',
        'SET @interviews_round_group_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'interviews'
      AND COLUMN_NAME = 'round_group'
);
PREPARE interviews_round_group_stmt FROM @interviews_round_group_ddl;
EXECUTE interviews_round_group_stmt;
DEALLOCATE PREPARE interviews_round_group_stmt;

CREATE TABLE IF NOT EXISTS `reports` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `interview_id` BIGINT NOT NULL,
    `total_score` BIGINT NOT NULL,
    `dimension_scores_json` LONGTEXT NOT NULL,
    `strengths_json` LONGTEXT NOT NULL,
    `weaknesses_json` LONGTEXT NOT NULL,
    `suggestions_json` LONGTEXT NOT NULL,
    `hire_verdict` LONGTEXT NOT NULL,
    `engine` VARCHAR(255) NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    `version` BIGINT NOT NULL DEFAULT 1,
    `is_current` BIGINT NOT NULL DEFAULT 1,
    `extra_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `status` VARCHAR(255) NOT NULL DEFAULT 'ready',
    `progress` BIGINT NOT NULL DEFAULT 0,
    `progress_updated_at` VARCHAR(32) DEFAULT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_reports_interview` (`interview_id`),
    KEY `idx_reports_interview_current` (`interview_id`, `is_current`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `report_feedback` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `interview_id` BIGINT NOT NULL,
    `report_id` BIGINT NOT NULL,
    `rating` LONGTEXT NOT NULL,
    `categories_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `message` LONGTEXT NOT NULL DEFAULT (''),
    `satisfaction` BIGINT,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_report_feedback_interview` (`interview_id`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `shares` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `interview_id` BIGINT NOT NULL,
    `token` VARCHAR(191) COLLATE utf8mb4_0900_as_cs NOT NULL,
    UNIQUE KEY `uk_shares_token` (`token`),
    `created_at` VARCHAR(32) NOT NULL,
    `expires_at` VARCHAR(32) NOT NULL,
    `revoked` BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`),
    KEY `idx_shares_interview` (`interview_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `job_templates` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `title` LONGTEXT NOT NULL,
    `jd_text` LONGTEXT NOT NULL DEFAULT (''),
    `skills_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `builtin` BIGINT NOT NULL DEFAULT 0,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `training_plans` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `interview_id` BIGINT NOT NULL,
    `knowledge_point` LONGTEXT NOT NULL,
    `day_index` BIGINT NOT NULL,
    `task_text` LONGTEXT NOT NULL,
    `status` BIGINT NOT NULL DEFAULT 0,
    `done_at` VARCHAR(32),
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_training_plans_interview` (`interview_id`),
    UNIQUE KEY `uk_training_plan_item` (`interview_id`, `knowledge_point`(191), `day_index`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `wrong_questions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `question_hash` CHAR(64) NOT NULL,
    `question_text` LONGTEXT NOT NULL,
    `category` VARCHAR(255) NOT NULL DEFAULT '',
    `skill_tags_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `source_interview_id` BIGINT,
    `source_question_idx` BIGINT,
    `wrong_count` BIGINT NOT NULL DEFAULT 1,
    `last_score` BIGINT,
    `status` VARCHAR(32) NOT NULL DEFAULT 'open',
    `review_due_at` VARCHAR(32) DEFAULT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_wrong_user_hash` (`user_id`, `question_hash`),
    KEY `idx_wrong_user_status` (`user_id`, `status`, `updated_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 兼容既有库：错题复习到期时间（1/3/7/14 天间隔）。
SET @wrong_review_due_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `wrong_questions` ADD COLUMN `review_due_at` VARCHAR(32) DEFAULT NULL',
        'SET @wrong_review_due_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'wrong_questions'
      AND COLUMN_NAME = 'review_due_at'
);
PREPARE wrong_review_due_stmt FROM @wrong_review_due_ddl;
EXECUTE wrong_review_due_stmt;
DEALLOCATE PREPARE wrong_review_due_stmt;

CREATE TABLE IF NOT EXISTS `batches` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `job_title` LONGTEXT NOT NULL,
    `jd_text` LONGTEXT NOT NULL DEFAULT (''),
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `status` VARCHAR(255) NOT NULL DEFAULT 'running',
    `total` BIGINT NOT NULL DEFAULT 0,
    `finished_count` BIGINT NOT NULL DEFAULT 0,
    `pass_count` BIGINT NOT NULL DEFAULT 0,
    `hold_count` BIGINT NOT NULL DEFAULT 0,
    `reject_count` BIGINT NOT NULL DEFAULT 0,
    `engine` VARCHAR(255) NOT NULL DEFAULT 'fallback',
    `created_at` VARCHAR(32) NOT NULL,
    `finished_at` VARCHAR(32),
    PRIMARY KEY (`id`),
    KEY `idx_batches_user` (`user_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `batch_items` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `batch_id` BIGINT NOT NULL,
    `resume_id` BIGINT,
    `filename` LONGTEXT NOT NULL,
    `status` VARCHAR(255) NOT NULL DEFAULT 'pending',
    `score` BIGINT,
    `verdict` VARCHAR(255),
    `summary` LONGTEXT NOT NULL DEFAULT (''),
    `screening_id` BIGINT,
    `error` LONGTEXT,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_batch_items_batch` (`batch_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `positions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `title` LONGTEXT NOT NULL,
    `company` VARCHAR(255) NOT NULL DEFAULT '',
    `industry` VARCHAR(255) NOT NULL DEFAULT '',
    `city` VARCHAR(255) NOT NULL DEFAULT '',
    `education` VARCHAR(255) NOT NULL DEFAULT '',
    `experience` VARCHAR(255) NOT NULL DEFAULT '',
    `jd_text` LONGTEXT NOT NULL DEFAULT (''),
    `skills_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `status` VARCHAR(255) NOT NULL DEFAULT 'active',
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    `source` VARCHAR(64) NOT NULL DEFAULT 'generated',
    `source_ref` VARCHAR(191) NOT NULL DEFAULT '',
    `source_url` VARCHAR(512) NOT NULL DEFAULT '',
    `salary` VARCHAR(64) NOT NULL DEFAULT '',
    `published_at` VARCHAR(32) NOT NULL DEFAULT '',
    `dedup_key` VARCHAR(64) NOT NULL DEFAULT '',
    `raw_json` LONGTEXT,
    PRIMARY KEY (`id`),
    KEY `idx_positions_status` (`status`),
    KEY `idx_positions_source` (`source`),
    KEY `idx_positions_dedup` (`dedup_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `position_sync_runs` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `source` VARCHAR(64) NOT NULL,
    `status` VARCHAR(16) NOT NULL DEFAULT 'running',
    `fetched` BIGINT NOT NULL DEFAULT 0,
    `inserted` BIGINT NOT NULL DEFAULT 0,
    `updated` BIGINT NOT NULL DEFAULT 0,
    `skipped` BIGINT NOT NULL DEFAULT 0,
    `replaced` BIGINT NOT NULL DEFAULT 0,
    `error` LONGTEXT NOT NULL DEFAULT (''),
    `detail_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `operator_id` BIGINT,
    `started_at` VARCHAR(32) NOT NULL,
    `finished_at` VARCHAR(32) NOT NULL DEFAULT '',
    PRIMARY KEY (`id`),
    KEY `idx_position_sync_source` (`source`),
    KEY `idx_position_sync_started` (`started_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `resume_analysis` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `resume_id` BIGINT NOT NULL,
    `user_id` BIGINT,
    `overall_score` BIGINT NOT NULL DEFAULT 0,
    `dimensions_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `strengths_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `weaknesses_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `highlights_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `summary` LONGTEXT NOT NULL DEFAULT (''),
    `engine` VARCHAR(255) NOT NULL DEFAULT 'rule',
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_resume_analysis_resume` (`resume_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `classes` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `name` VARCHAR(128) NOT NULL,
    `owner_id` BIGINT NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_classes_owner` (`owner_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `class_members` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `class_id` BIGINT NOT NULL,
    `user_id` BIGINT NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    UNIQUE KEY `uk_class_member` (`class_id`, `user_id`),
    KEY `idx_class_members_user` (`user_id`),
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `push_subscriptions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `endpoint` VARCHAR(512) NOT NULL,
    `p256dh` VARCHAR(255) NOT NULL,
    `auth` VARCHAR(255) NOT NULL,
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    `last_reminded_at` VARCHAR(32),
    UNIQUE KEY `uk_push_endpoint` (`endpoint`),
    KEY `idx_push_user` (`user_id`),
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `notifications` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `type` VARCHAR(255) NOT NULL DEFAULT 'system',
    `title` LONGTEXT NOT NULL,
    `body` LONGTEXT NOT NULL DEFAULT (''),
    `link` LONGTEXT NOT NULL DEFAULT (''),
    `is_read` BIGINT NOT NULL DEFAULT 0,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_notifications_user` (`user_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `user_consents` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `consent_type` VARCHAR(255) NOT NULL,
    `granted` BIGINT NOT NULL DEFAULT 0,
    `version` LONGTEXT NOT NULL DEFAULT ('v1.0'),
    `granted_at` VARCHAR(32),
    `revoked_at` VARCHAR(32),
    `created_at` VARCHAR(32) NOT NULL,
    UNIQUE KEY `uk_user_consents_user_id_consent_type` (`user_id`, `consent_type`),
    PRIMARY KEY (`id`),
    KEY `idx_consents_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `feedback` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `category` VARCHAR(255) NOT NULL DEFAULT '',
    `content` LONGTEXT NOT NULL,
    `contact` VARCHAR(255) NOT NULL DEFAULT '',
    `status` VARCHAR(255) NOT NULL DEFAULT 'pending',
    `admin_reply` LONGTEXT NOT NULL DEFAULT (''),
    -- 是否允许展示到免登录反馈墙：0 否 / 1 是（沿用 BIGINT 存布尔的风格）。
    `show_on_wall` BIGINT NOT NULL DEFAULT 0,
    `created_at` VARCHAR(32) NOT NULL,
    `replied_at` VARCHAR(32),
    PRIMARY KEY (`id`),
    KEY `idx_feedback_status` (`status`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 兼容既有库：feedback 已存在时上面的 CREATE TABLE 不会补列。
-- 先查 information_schema，无该列才动态执行 ALTER；已有列则走空操作，
-- 这样每次启动重复执行也安全，无需改动 db.init_db 的执行流程。
SET @feedback_wall_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `feedback` ADD COLUMN `show_on_wall` BIGINT NOT NULL DEFAULT 0',
        'SET @feedback_wall_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'feedback'
      AND COLUMN_NAME = 'show_on_wall'
);
PREPARE feedback_wall_stmt FROM @feedback_wall_ddl;
EXECUTE feedback_wall_stmt;
DEALLOCATE PREPARE feedback_wall_stmt;

-- 题目级反馈：按 (user_id, interview_id, question_idx, type) 去重，重复提交幂等。
CREATE TABLE IF NOT EXISTS `question_feedback` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `interview_id` BIGINT NOT NULL,
    `question_idx` BIGINT NOT NULL,
    `type` VARCHAR(32) NOT NULL,           -- irrelevant | too_high | too_low
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_qfb` (`user_id`, `interview_id`, `question_idx`, `type`),
    KEY `idx_qfb_type` (`type`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `knowledge_points` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `parent_id` BIGINT,
    `name` LONGTEXT NOT NULL,
    `description` LONGTEXT NOT NULL DEFAULT (''),
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `tags_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_knowledge_points_parent` (`parent_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `question_bank_items` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `knowledge_point_id` BIGINT,
    `type` VARCHAR(255) NOT NULL DEFAULT '',
    `difficulty` VARCHAR(255) NOT NULL DEFAULT 'mid',
    `text` LONGTEXT NOT NULL,
    `hint` LONGTEXT NOT NULL DEFAULT (''),
    `reference_answer` LONGTEXT NOT NULL DEFAULT (''),
    `skill_tags_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `industry` VARCHAR(255) NOT NULL DEFAULT '',
    `job_family` VARCHAR(64) NOT NULL DEFAULT '',
    `status` VARCHAR(255) NOT NULL DEFAULT 'pending',
    `source` VARCHAR(255) NOT NULL DEFAULT 'manual',
    `version` BIGINT NOT NULL DEFAULT 1,
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_question_bank_status` (`status`, `type`),
    KEY `idx_question_bank_family` (`domain`, `job_family`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 兼容既有库：题库补充行业与岗位族字段（仅加列，不删旧字段）。
SET @qb_industry_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `question_bank_items` ADD COLUMN `industry` VARCHAR(255) NOT NULL DEFAULT ''''',
        'SET @qb_industry_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'question_bank_items'
      AND COLUMN_NAME = 'industry'
);
PREPARE qb_industry_stmt FROM @qb_industry_ddl;
EXECUTE qb_industry_stmt;
DEALLOCATE PREPARE qb_industry_stmt;

SET @qb_family_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `question_bank_items` ADD COLUMN `job_family` VARCHAR(64) NOT NULL DEFAULT ''''',
        'SET @qb_family_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'question_bank_items'
      AND COLUMN_NAME = 'job_family'
);
PREPARE qb_family_stmt FROM @qb_family_ddl;
EXECUTE qb_family_stmt;
DEALLOCATE PREPARE qb_family_stmt;

SET @qb_family_index_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `question_bank_items` ADD INDEX `idx_question_bank_family` (`domain`, `job_family`)',
        'SET @qb_family_index_noop = 1'
    )
    FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'question_bank_items'
      AND INDEX_NAME = 'idx_question_bank_family'
);
PREPARE qb_family_index_stmt FROM @qb_family_index_ddl;
EXECUTE qb_family_index_stmt;
DEALLOCATE PREPARE qb_family_index_stmt;

CREATE TABLE IF NOT EXISTS `interview_templates` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `name` LONGTEXT NOT NULL,
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `job_family` VARCHAR(64) NOT NULL DEFAULT '',
    `question_count` BIGINT NOT NULL DEFAULT 6,
    `duration_minutes` BIGINT NOT NULL DEFAULT 20,
    `difficulty` VARCHAR(255) NOT NULL DEFAULT 'adaptive',
    `followup_layers` BIGINT NOT NULL DEFAULT 1,
    `dimension_weights_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `opening_text` LONGTEXT NOT NULL DEFAULT (''),
    `closing_text` LONGTEXT NOT NULL DEFAULT (''),
    `status` VARCHAR(255) NOT NULL DEFAULT 'draft',
    `version` BIGINT NOT NULL DEFAULT 1,
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 兼容既有库：面试模板补充岗位族字段。
SET @tpl_family_ddl := (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `interview_templates` ADD COLUMN `job_family` VARCHAR(64) NOT NULL DEFAULT ''''',
        'SET @tpl_family_noop = 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'interview_templates'
      AND COLUMN_NAME = 'job_family'
);
PREPARE tpl_family_stmt FROM @tpl_family_ddl;
EXECUTE tpl_family_stmt;
DEALLOCATE PREPARE tpl_family_stmt;

CREATE TABLE IF NOT EXISTS `scoring_rules` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `name` LONGTEXT NOT NULL,
    `dimension_weights_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `grade_ranges_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `report_modules_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `is_active` BIGINT NOT NULL DEFAULT 0,
    `version` BIGINT NOT NULL DEFAULT 1,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_scoring_rules_active` (`is_active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `interview_template_versions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `template_id` BIGINT NOT NULL,
    `version` BIGINT NOT NULL,
    `name` LONGTEXT NOT NULL,
    `domain` VARCHAR(255) NOT NULL DEFAULT 'it',
    `question_count` BIGINT NOT NULL DEFAULT 6,
    `duration_minutes` BIGINT NOT NULL DEFAULT 20,
    `difficulty` VARCHAR(255) NOT NULL DEFAULT 'adaptive',
    `followup_layers` BIGINT NOT NULL DEFAULT 1,
    `dimension_weights_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `opening_text` LONGTEXT NOT NULL DEFAULT (''),
    `closing_text` LONGTEXT NOT NULL DEFAULT (''),
    `status` VARCHAR(255) NOT NULL DEFAULT 'draft',
    `snapshot_at` VARCHAR(32) NOT NULL,
    `created_by` BIGINT,
    `created_by_name` LONGTEXT NOT NULL DEFAULT (''),
    `change_note` LONGTEXT NOT NULL DEFAULT (''),
    UNIQUE KEY `uk_interview_template_versions_template_id_version` (`template_id`, `version`),
    PRIMARY KEY (`id`),
    KEY `idx_template_versions_template` (`template_id`, `version`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `roles` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `code` VARCHAR(255) NOT NULL,
    UNIQUE KEY `uk_roles_code` (`code`),
    `name` LONGTEXT NOT NULL,
    `description` LONGTEXT NOT NULL DEFAULT (''),
    `permissions_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `builtin` BIGINT NOT NULL DEFAULT 0,
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_roles_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `audit_logs` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `action` VARCHAR(255) NOT NULL,
    `target_type` VARCHAR(255) NOT NULL DEFAULT '',
    `target_id` BIGINT,
    `detail_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_audit_logs_created` (`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `analytics_events` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT,
    `name` VARCHAR(191) NOT NULL,
    `props_json` LONGTEXT NOT NULL DEFAULT ('{}'),
    `interview_id` BIGINT,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_analytics_events_name` (`name`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `sensitive_words` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `word` VARCHAR(255) NOT NULL,
    UNIQUE KEY `uk_sensitive_words_word` (`word`),
    `action` VARCHAR(255) NOT NULL DEFAULT 'block',
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_sensitive_words_word` (`word`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `moderation_items` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `kind` VARCHAR(255) NOT NULL,
    `item_id` BIGINT NOT NULL,
    `ref_id` BIGINT,
    `title` LONGTEXT NOT NULL DEFAULT (''),
    `excerpt` LONGTEXT NOT NULL DEFAULT (''),
    `hit_words` LONGTEXT NOT NULL DEFAULT ('[]'),
    `status` VARCHAR(255) NOT NULL DEFAULT 'pending',
    `created_at` VARCHAR(32) NOT NULL,
    `reviewed_at` VARCHAR(32),
    `reviewer_id` BIGINT,
    UNIQUE KEY `uk_moderation_items_kind_item_id` (`kind`, `item_id`),
    PRIMARY KEY (`id`),
    KEY `idx_moderation_items_status` (`kind`, `status`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `capability_dimensions` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `name` VARCHAR(191) NOT NULL,
    UNIQUE KEY `uk_capability_dimensions_name` (`name`),
    `description` LONGTEXT NOT NULL DEFAULT (''),
    `scoring_standard` LONGTEXT NOT NULL DEFAULT (''),
    `weight_min` DOUBLE NOT NULL DEFAULT 0,
    `weight_max` DOUBLE NOT NULL DEFAULT 100,
    `status` VARCHAR(255) NOT NULL DEFAULT 'active',
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `capability_models` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `name` LONGTEXT NOT NULL,
    `job_family` VARCHAR(255) NOT NULL,
    `items_json` LONGTEXT NOT NULL DEFAULT ('[]'),
    `version` BIGINT NOT NULL DEFAULT 1,
    `status` VARCHAR(255) NOT NULL DEFAULT 'draft',
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_capability_models_family` (`job_family`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `sys_dicts` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `dict_type` VARCHAR(255) NOT NULL,
    `dict_key` VARCHAR(255) NOT NULL,
    `label` LONGTEXT NOT NULL,
    `value` LONGTEXT NOT NULL DEFAULT (''),
    `sort` BIGINT NOT NULL DEFAULT 0,
    `status` VARCHAR(255) NOT NULL DEFAULT 'active',
    `created_at` VARCHAR(32) NOT NULL,
    UNIQUE KEY `uk_sys_dicts_dict_type_dict_key` (`dict_type`, `dict_key`),
    PRIMARY KEY (`id`),
    KEY `idx_sys_dicts_type` (`dict_type`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `scheduled_jobs` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `name` LONGTEXT NOT NULL,
    `job_type` VARCHAR(255) NOT NULL,
    `enabled` BIGINT NOT NULL DEFAULT 1,
    `interval_minutes` BIGINT NOT NULL DEFAULT 60,
    `last_run_at` VARCHAR(32),
    `last_result` LONGTEXT,
    `claim_token` LONGTEXT,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `job_runs` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `job_id` BIGINT NOT NULL,
    `started_at` VARCHAR(32) NOT NULL,
    `finished_at` VARCHAR(32),
    `result` LONGTEXT,
    `detail` LONGTEXT NOT NULL DEFAULT (''),
    PRIMARY KEY (`id`),
    KEY `idx_job_runs_job` (`job_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `ai_call_logs` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `scene` VARCHAR(255) NOT NULL,
    `model` VARCHAR(255) NOT NULL DEFAULT '',
    `prompt_version` VARCHAR(255) NOT NULL DEFAULT '',
    `input_summary` LONGTEXT NOT NULL DEFAULT (''),
    `output_summary` LONGTEXT NOT NULL DEFAULT (''),
    `latency_ms` BIGINT,
    `tokens` BIGINT,
    `status` VARCHAR(255) NOT NULL DEFAULT 'success',
    `interview_id` BIGINT,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_ai_logs_scene` (`scene`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `announcements` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `title` VARCHAR(200) NOT NULL DEFAULT '',
    `content` LONGTEXT NOT NULL DEFAULT (''),
    `level` VARCHAR(32) NOT NULL DEFAULT 'info',
    `status` VARCHAR(32) NOT NULL DEFAULT 'draft',
    `pinned` BIGINT NOT NULL DEFAULT 0,
    `starts_at` VARCHAR(32) NOT NULL DEFAULT '',
    `ends_at` VARCHAR(32) NOT NULL DEFAULT '',
    `created_by` BIGINT,
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_announcements_status` (`status`, `pinned`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 智能体决策轨迹：记录每场面试中角色分工、工具调用、引擎来源与降级原因。
CREATE TABLE IF NOT EXISTS `interview_agent_traces` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `interview_id` BIGINT NOT NULL,
    `question_idx` BIGINT NOT NULL DEFAULT 0,
    `role` VARCHAR(64) NOT NULL,
    `stage` VARCHAR(64) NOT NULL,
    `engine` VARCHAR(32) NOT NULL DEFAULT '',
    `model` VARCHAR(128) NOT NULL DEFAULT '',
    `tool_name` VARCHAR(64) NOT NULL DEFAULT '',
    `tool_query` LONGTEXT NOT NULL DEFAULT (''),
    `hits` BIGINT,
    `summary` LONGTEXT NOT NULL DEFAULT (''),
    `fallback_reason` VARCHAR(255) NOT NULL DEFAULT '',
    `latency_ms` BIGINT,
    `created_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_agent_traces_interview` (`interview_id`, `id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 开放 API 用量：按调用方与日期累计次数，用于配额校验与后续计费对账。
CREATE TABLE IF NOT EXISTS `agent_usage` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `identity` VARCHAR(64) NOT NULL,
    `day` VARCHAR(10) NOT NULL,
    `calls` BIGINT NOT NULL DEFAULT 0,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_agent_usage` (`identity`, `day`),
    KEY `idx_agent_usage_day` (`day`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 跨场次智能体记忆：沉淀知识点掌握度、错误模式与上次原话，供下一场出题复用。
CREATE TABLE IF NOT EXISTS `user_agent_memory` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `user_id` BIGINT NOT NULL,
    `memory_type` VARCHAR(32) NOT NULL DEFAULT 'knowledge',
    `memory_key` VARCHAR(128) NOT NULL,
    `score` BIGINT NOT NULL DEFAULT 0,
    `count` BIGINT NOT NULL DEFAULT 0,
    `quote` LONGTEXT NOT NULL DEFAULT (''),
    `interview_id` BIGINT,
    `job_title` VARCHAR(128) NOT NULL DEFAULT '',
    `created_at` VARCHAR(32) NOT NULL,
    `updated_at` VARCHAR(32) NOT NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_agent_memory_user_key` (`user_id`, `memory_type`, `memory_key`),
    KEY `idx_agent_memory_user` (`user_id`, `updated_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
