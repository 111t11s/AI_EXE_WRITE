-- 伏笔跨章埋设链路；数据库管理员执行一次。
CREATE TABLE IF NOT EXISTS novel_foreshadow_chapter (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    foreshadow_id BIGINT UNSIGNED NOT NULL,
    chapter_id BIGINT UNSIGNED NOT NULL,
    sort_order INT NOT NULL DEFAULT 1,
    PRIMARY KEY (id),
    UNIQUE KEY uk_foreshadow_chapter (foreshadow_id, chapter_id),
    CONSTRAINT fk_foreshadow_chapter_foreshadow FOREIGN KEY (foreshadow_id) REFERENCES novel_foreshadow(id) ON DELETE CASCADE,
    CONSTRAINT fk_foreshadow_chapter_chapter FOREIGN KEY (chapter_id) REFERENCES novel_chapter(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='伏笔跨章埋设链路';
