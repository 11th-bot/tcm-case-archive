-- =============================================================
-- 中医医案文献检索馆 · 建表脚本
-- 适用：MySQL 5.7 / 8.0
-- 执行：mysql -u root -p < sql/schema.sql
-- 说明：重复执行会先删表再建表，开发期可直接重跑；演示前请勿在有数据时执行
-- =============================================================

CREATE DATABASE IF NOT EXISTS tcm_cases
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE tcm_cases;

-- 依赖顺序：先删子表，再删主表
DROP TABLE IF EXISTS case_notes;
DROP TABLE IF EXISTS favorites;
DROP TABLE IF EXISTS cases;
DROP TABLE IF EXISTS users;

-- -------------------------------------------------------------
-- 1. 用户表
-- -------------------------------------------------------------
CREATE TABLE users (
  id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  username      VARCHAR(50)  NOT NULL COMMENT '登录名',
  password_hash VARCHAR(255) NOT NULL COMMENT 'werkzeug 生成的哈希，不存明文',
  created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_username (username)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '用户';

-- -------------------------------------------------------------
-- 2. 医案表（核心台账）
--    content 存原文，是全文检索的字段，必须 TEXT
--    dynasty / category / physician 建普通索引，检索页的筛选走这三列
-- -------------------------------------------------------------
CREATE TABLE cases (
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
  title      VARCHAR(120) NOT NULL COMMENT '病名或医案名',
  physician  VARCHAR(50)  DEFAULT NULL COMMENT '医家',
  dynasty    VARCHAR(20)  DEFAULT NULL COMMENT '朝代（汉/唐/宋/金/元/明/清）',
  category   VARCHAR(20)  DEFAULT NULL COMMENT '科别（内科/妇科/儿科/外科）',
  syndrome   VARCHAR(120) DEFAULT NULL COMMENT '证型',
  source     VARCHAR(200) DEFAULT NULL COMMENT '出处',
  content    TEXT         NOT NULL COMMENT '医案原文',
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_dynasty (dynasty),
  KEY idx_category (category),
  KEY idx_physician (physician)
  -- 如需 MySQL 侧的中文降级检索，可自行开启（需 ngram 插件，8.0 默认内置）：
  -- , FULLTEXT KEY ft_content (content) WITH PARSER ngram
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '医案文献';

-- -------------------------------------------------------------
-- 3. 收藏表：一个用户对一条医案只能收藏一次，用联合唯一键约束
-- -------------------------------------------------------------
CREATE TABLE favorites (
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id    INT UNSIGNED NOT NULL,
  case_id    INT UNSIGNED NOT NULL,
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_user_case (user_id, case_id),
  KEY idx_case (case_id),
  CONSTRAINT fk_fav_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT fk_fav_case FOREIGN KEY (case_id) REFERENCES cases (id) ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '收藏';

-- -------------------------------------------------------------
-- 4. 批注表：同一用户对同一医案可写多条，不做唯一约束
-- -------------------------------------------------------------
CREATE TABLE case_notes (
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id    INT UNSIGNED NOT NULL,
  case_id    INT UNSIGNED NOT NULL,
  note       TEXT         NOT NULL COMMENT '批注内容',
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_user (user_id),
  KEY idx_case (case_id),
  CONSTRAINT fk_note_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT fk_note_case FOREIGN KEY (case_id) REFERENCES cases (id) ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '批注';
