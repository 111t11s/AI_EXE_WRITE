-- 剧情模板库。
CREATE TABLE IF NOT EXISTS app_plot_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '剧情模板主键',
  account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
  name VARCHAR(160) NOT NULL COMMENT '作品/剧情名称',
  source VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源作品',
  genre VARCHAR(40) NOT NULL DEFAULT '' COMMENT '题材',
  summary TEXT NOT NULL COMMENT '核心冲突概括',
  initiation TEXT NOT NULL COMMENT '剧情发起',
  progression TEXT NOT NULL COMMENT '剧情推进',
  ending TEXT NOT NULL COMMENT '结局与余波',
  analysis TEXT NOT NULL COMMENT '结构分析',
  nodes LONGTEXT NOT NULL COMMENT '关键节点 JSON',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_plot_template (account_id, name, source),
  CONSTRAINT fk_plot_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='剧情模板库';
