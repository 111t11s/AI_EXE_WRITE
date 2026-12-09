-- 账号级网文角色模板库（联网检索后保存，供角色生成参考）。
-- 幂等：CREATE TABLE IF NOT EXISTS，可重复执行。
CREATE TABLE IF NOT EXISTS app_character_template (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '角色模板主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    name VARCHAR(160) NOT NULL COMMENT '角色名或原型名',
    source VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源作品',
    archetype VARCHAR(80) NOT NULL DEFAULT '' COMMENT '原型类型',
    summary TEXT NOT NULL COMMENT '模板简介',
    traits TEXT NOT NULL COMMENT '性格与行为特征 JSON',
    motivation TEXT NOT NULL COMMENT '核心动机',
    conflict TEXT NOT NULL COMMENT '核心冲突',
    arc TEXT NOT NULL COMMENT '成长/变化弧线',
    appeal TEXT NOT NULL COMMENT '读者记忆点',
    tags TEXT NOT NULL COMMENT '标签 JSON',
    source_url TEXT NOT NULL COMMENT '检索来源链接',
    injected_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '注入生成次数',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_character_template (account_id, name, source),
    CONSTRAINT fk_character_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='网文角色模板库';
