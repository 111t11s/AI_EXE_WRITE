-- Novel project schema v1.2 (MySQL 8.0+, InnoDB, utf8mb4)
-- For existing installations run: python -m db.migrate_accounts

CREATE TABLE IF NOT EXISTS app_account (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '账号主键',
    username VARCHAR(32) NOT NULL COMMENT '登录用户名，统一小写',
    display_name VARCHAR(80) NOT NULL COMMENT '显示昵称',
    password_hash VARCHAR(255) NOT NULL COMMENT '加盐密码哈希',
    is_active BOOLEAN NOT NULL DEFAULT TRUE COMMENT '账号是否启用',
    is_admin BOOLEAN NOT NULL DEFAULT FALSE COMMENT '管理员可查看全部小说',
    default_model VARCHAR(40) NULL COMMENT '账号主模型配置 ID，NULL 表示跟随系统默认',
    preferences JSON NULL COMMENT '创作偏好：题材/风格/基调/篇幅/不喜欢的元素/常用章数',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_account_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作账号';

CREATE TABLE IF NOT EXISTS app_auth_session (
    token_hash CHAR(64) NOT NULL COMMENT '登录令牌 SHA256 摘要',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    expires_at DATETIME NOT NULL COMMENT 'UTC 过期时间',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (token_hash),
    KEY ix_app_auth_session_account_id (account_id),
    KEY ix_app_auth_session_expires_at (expires_at),
    CONSTRAINT fk_auth_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='登录会话';

CREATE TABLE IF NOT EXISTS app_health_snapshot (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    account_id BIGINT UNSIGNED NOT NULL,
    project_id BIGINT UNSIGNED NOT NULL,
    report LONGTEXT NOT NULL COMMENT '体检报告 JSON',
    chapters INT UNSIGNED NOT NULL DEFAULT 0,
    written INT UNSIGNED NOT NULL DEFAULT 0,
    words BIGINT UNSIGNED NOT NULL DEFAULT 0,
    fix_count INT UNSIGNED NOT NULL DEFAULT 0,
    advise_count INT UNSIGNED NOT NULL DEFAULT 0,
    note_count INT UNSIGNED NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_health_account (account_id),
    KEY idx_health_project_created (project_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全书体检快照';
CREATE TABLE IF NOT EXISTS app_generation_job (
    id VARCHAR(32) NOT NULL PRIMARY KEY COMMENT '任务主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    job_key VARCHAR(200) NOT NULL COMMENT '去重键，同一目标生成中不重复创建',
    kind VARCHAR(40) NOT NULL COMMENT '任务类型：worldbuilding/outline/characters/plan/draft/review/consistency/trends',
    title VARCHAR(200) NOT NULL COMMENT '任务标题',
    project_id BIGINT UNSIGNED NULL COMMENT '关联小说项目 ID，新小说生成时为空',
    resource_id VARCHAR(80) NULL COMMENT '关联资源 ID',
    status VARCHAR(20) NOT NULL COMMENT '任务状态：running/completed/failed',
    message VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '最近一条进度说明',
    text LONGTEXT NULL COMMENT '生成正文的实时快照',
    thinking LONGTEXT NULL COMMENT '模型思考内容快照',
    truncated BOOLEAN NOT NULL DEFAULT FALSE COMMENT '快照是否被截断',
    request LONGTEXT NULL COMMENT '原始请求 JSON 文本，失败后用于恢复填写',
    result LONGTEXT NULL COMMENT '任务结果 JSON 文本',
    error LONGTEXT NULL COMMENT '失败原因 JSON 文本',
    event_sequence INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '事件序号',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    finished_at DATETIME NULL COMMENT '完成时间',
    KEY idx_generation_job_account_created (account_id, created_at),
    KEY idx_generation_job_status (status),
    CONSTRAINT fk_generation_job_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='后台生成任务表';

CREATE TABLE IF NOT EXISTS app_document_topic (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '选题记录主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    source_type VARCHAR(20) NOT NULL COMMENT '来源类型：files/text/mixed',
    file_names TEXT NOT NULL COMMENT '文件名 JSON 数组',
    input_chars INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '读取的字符数',
    instruction VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '补充要求',
    genre_preference VARCHAR(40) NOT NULL DEFAULT '' COMMENT '类型偏好',
    audience VARCHAR(40) NOT NULL DEFAULT '' COMMENT '目标读者',
    report LONGTEXT NOT NULL COMMENT '选题报告 JSON',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (id),
    KEY idx_document_topic_account_created (account_id, created_at),
    CONSTRAINT fk_document_topic_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='文件选题分析结果表';

CREATE TABLE IF NOT EXISTS app_setting_expansion (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '补全记录主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    file_names TEXT NOT NULL COMMENT '文件名 JSON 数组',
    input_chars INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '读取的字符数',
    instruction VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '补全要求',
    report LONGTEXT NOT NULL COMMENT '补全报告 JSON',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (id),
    KEY idx_setting_expansion_account_created (account_id, created_at),
    CONSTRAINT fk_setting_expansion_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='设定补全结果表';

CREATE TABLE IF NOT EXISTS novel_project (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '项目主键',
    account_id BIGINT UNSIGNED NULL COMMENT '所属账号，旧项目待迁移',
    title VARCHAR(200) NOT NULL DEFAULT '待命名小说' COMMENT '小说名称',
    author VARCHAR(120) NOT NULL DEFAULT '' COMMENT '作者署名（导入 txt 时从文件读取）',
    imported_from VARCHAR(260) NOT NULL DEFAULT '' COMMENT '从 txt 导入时的原文件名；空表示自建作品',
    genre VARCHAR(80) NOT NULL COMMENT '小说类型',
    setting VARCHAR(500) NOT NULL COMMENT '时代与背景',
    tone VARCHAR(200) NOT NULL COMMENT '故事基调',
    target_length VARCHAR(120) NOT NULL COMMENT '篇幅规划',
    target_word_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '全书预期字数',
    volume_ratio VARCHAR(20) NOT NULL DEFAULT '' COMMENT '分卷字数权重串，如343/352/3223',
    premise TEXT NULL COMMENT '故事前提或一句话梗概',
    protagonist_goal VARCHAR(500) NOT NULL COMMENT '主角核心目标',
    status ENUM('planning','writing','completed','paused') NOT NULL DEFAULT 'planning' COMMENT '项目状态：规划中/写作中/已完成/暂停',
    is_public BOOLEAN NOT NULL DEFAULT FALSE COMMENT '是否发布到公共书架，发布后正文更新自动同步',
    style_baseline JSON NULL COMMENT '全书文风基准：指纹/基准段落/负面清单/第1章校准段落',
    protagonist_mode VARCHAR(24) NOT NULL DEFAULT 'dual' COMMENT '主角配置：dual/single_male/single_female/ensemble',
    deleted_at DATETIME NULL COMMENT '移入回收站时间',
    purge_at DATETIME NULL COMMENT '计划彻底清理时间',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (id),
    KEY idx_project_status_updated (status, updated_at),
    KEY idx_project_public_updated (is_public, updated_at),
    KEY idx_project_purge_at (purge_at),
    KEY idx_project_account (account_id),
    CONSTRAINT fk_project_account FOREIGN KEY (account_id) REFERENCES app_account(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='小说项目表';

CREATE TABLE IF NOT EXISTS novel_design_session (
    id CHAR(36) NOT NULL COMMENT '会话 UUID',
    account_id BIGINT UNSIGNED NULL COMMENT '所属账号，旧会话待迁移',
    project_id BIGINT UNSIGNED NULL COMMENT '关联小说项目 ID',
    status ENUM('collecting','ready','generating','completed','failed') NOT NULL DEFAULT 'collecting' COMMENT '会话状态：收集中/待生成/生成中/已完成/失败',
    collected_data JSON NOT NULL COMMENT '问答阶段收集的设定 JSON',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (id),
    KEY idx_design_project (project_id),
    KEY idx_design_account (account_id),
    KEY idx_design_status_updated (status, updated_at),
    CONSTRAINT fk_design_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE SET NULL,
    CONSTRAINT fk_design_account FOREIGN KEY (account_id) REFERENCES app_account(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='设定问答会话表';

CREATE TABLE IF NOT EXISTS novel_design_message (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '消息主键',
    session_id CHAR(36) NOT NULL COMMENT '所属问答会话 UUID',
    sequence_no INT UNSIGNED NOT NULL COMMENT '会话内消息序号',
    speaker ENUM('user','assistant','system') NOT NULL COMMENT '发言者：用户/助手/系统',
    content TEXT NOT NULL COMMENT '消息内容',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '发送时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_design_message_sequence (session_id, sequence_no),
    CONSTRAINT fk_design_message_session FOREIGN KEY (session_id) REFERENCES novel_design_session(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='设定问答消息表';

CREATE TABLE IF NOT EXISTS novel_world (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '世界观主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '关联小说项目 ID',
    version_no INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '世界观版本号',
    title VARCHAR(200) NOT NULL COMMENT '世界观名称',
    summary TEXT NOT NULL COMMENT '世界观简介',
    era VARCHAR(500) NOT NULL COMMENT '时代背景',
    history LONGTEXT NULL COMMENT '历史沿革',
    rules LONGTEXT NOT NULL COMMENT '世界运行规则与约束说明',
    cultures LONGTEXT NOT NULL COMMENT '文化与社会结构说明',
    template JSON NULL COMMENT '结构化世界观模板',
    is_current BOOLEAN NOT NULL DEFAULT TRUE COMMENT '是否为当前版本',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_world_version (project_id, version_no),
    KEY idx_world_current (project_id, is_current),
    CONSTRAINT fk_world_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='世界观版本表';

CREATE TABLE IF NOT EXISTS novel_region (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '地域主键',
    world_id BIGINT UNSIGNED NOT NULL COMMENT '所属世界观 ID',
    name VARCHAR(160) NOT NULL COMMENT '地域名称',
    description TEXT NOT NULL COMMENT '地域描述',
    climate VARCHAR(160) NOT NULL DEFAULT '' COMMENT '气候特征',
    resources LONGTEXT NOT NULL COMMENT '地域资源说明',
    locations LONGTEXT NOT NULL COMMENT '重要地点与地理说明',
    PRIMARY KEY (id),
    UNIQUE KEY uk_region_name (world_id, name),
    CONSTRAINT fk_region_world FOREIGN KEY (world_id) REFERENCES novel_world(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='世界地域表';

CREATE TABLE IF NOT EXISTS novel_power_system (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '力量体系主键',
    world_id BIGINT UNSIGNED NOT NULL COMMENT '所属世界观 ID',
    name VARCHAR(160) NOT NULL COMMENT '力量体系名称',
    source TEXT NOT NULL COMMENT '力量来源',
    rules LONGTEXT NOT NULL COMMENT '力量运行规则与机制说明',
    limitations LONGTEXT NOT NULL COMMENT '力量体系限制说明',
    growth_rules LONGTEXT NOT NULL COMMENT '力量成长规则说明',
    PRIMARY KEY (id),
    UNIQUE KEY uk_power_name (world_id, name),
    CONSTRAINT fk_power_world FOREIGN KEY (world_id) REFERENCES novel_world(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='力量体系表';

CREATE TABLE IF NOT EXISTS novel_power_rank (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '力量等级主键',
    power_system_id BIGINT UNSIGNED NOT NULL COMMENT '所属力量体系 ID',
    rank_order INT UNSIGNED NOT NULL COMMENT '等级顺序，从低到高',
    name VARCHAR(160) NOT NULL COMMENT '等级名称',
    description TEXT NOT NULL COMMENT '等级描述',
    breakthrough_condition TEXT NOT NULL COMMENT '突破条件',
    capabilities LONGTEXT NOT NULL COMMENT '该等级能力说明',
    PRIMARY KEY (id),
    UNIQUE KEY uk_power_rank_order (power_system_id, rank_order),
    UNIQUE KEY uk_power_rank_name (power_system_id, name),
    CONSTRAINT fk_rank_power FOREIGN KEY (power_system_id) REFERENCES novel_power_system(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='力量等级表';

CREATE TABLE IF NOT EXISTS novel_cheat_system (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '金手指主键',
    world_id BIGINT UNSIGNED NOT NULL COMMENT '所属世界观 ID',
    name VARCHAR(160) NOT NULL COMMENT '金手指名称',
    cheat_type VARCHAR(120) NOT NULL COMMENT '金手指类型',
    origin TEXT NOT NULL COMMENT '金手指来源',
    functions LONGTEXT NOT NULL COMMENT '功能与使用方式说明',
    limitations LONGTEXT NOT NULL COMMENT '使用限制说明',
    costs LONGTEXT NOT NULL COMMENT '使用代价说明',
    growth_path LONGTEXT NOT NULL COMMENT '成长路径说明',
    story_secret TEXT NOT NULL COMMENT '与主线相关的隐藏秘密',
    PRIMARY KEY (id),
    UNIQUE KEY uk_cheat_name (world_id, name),
    CONSTRAINT fk_cheat_world FOREIGN KEY (world_id) REFERENCES novel_world(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='金手指设定表';

CREATE TABLE IF NOT EXISTS novel_faction (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '势力主键',
    world_id BIGINT UNSIGNED NOT NULL COMMENT '所属世界观 ID',
    name VARCHAR(160) NOT NULL COMMENT '势力名称',
    faction_type VARCHAR(200) NOT NULL DEFAULT '' COMMENT '势力类型',
    alignment VARCHAR(20) NOT NULL DEFAULT '' COMMENT '势力立场：绝对正义/结果正义/中立/利己之恶/绝对邪恶',
    behavior VARCHAR(16) NOT NULL DEFAULT '' COMMENT '行事方式：守序/务实/混乱',
    summary TEXT NOT NULL COMMENT '势力简介',
    goal TEXT NOT NULL COMMENT '势力目标',
    leader VARCHAR(300) NOT NULL DEFAULT '' COMMENT '势力领袖',
    territory VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '势力领地',
    strengths LONGTEXT NOT NULL COMMENT '势力优势说明',
    weaknesses LONGTEXT NOT NULL COMMENT '势力弱点说明',
    relationships LONGTEXT NOT NULL COMMENT '与其他势力的关系说明',
    PRIMARY KEY (id),
    UNIQUE KEY uk_faction_name (world_id, name),
    CONSTRAINT fk_faction_world FOREIGN KEY (world_id) REFERENCES novel_world(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='势力阵营表';

CREATE TABLE IF NOT EXISTS novel_character (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '角色主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    faction_id BIGINT UNSIGNED NULL COMMENT '所属势力 ID',
    name VARCHAR(160) NOT NULL COMMENT '角色姓名',
    role VARCHAR(160) NOT NULL COMMENT '角色定位',
    summary TEXT NOT NULL COMMENT '角色简介',
    personality LONGTEXT NOT NULL COMMENT '性格特征与行为倾向说明',
    background LONGTEXT NOT NULL COMMENT '角色背景经历',
    goal TEXT NOT NULL COMMENT '角色目标',
    motivation TEXT NOT NULL COMMENT '行动动机',
    weakness TEXT NOT NULL COMMENT '角色弱点',
    character_arc TEXT NOT NULL COMMENT '角色成长弧线',
    abilities LONGTEXT NOT NULL COMMENT '角色能力与技能说明',    gender VARCHAR(8) NOT NULL DEFAULT '' COMMENT '性别：男/女/空',
    age VARCHAR(80) NOT NULL DEFAULT '' COMMENT '年龄或年龄段',
    appearance VARCHAR(4000) NOT NULL DEFAULT '' COMMENT '外貌与辨识特征',
    speech_style VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '说话方式与口头禅',
    arc_stage VARCHAR(80) NOT NULL DEFAULT '' COMMENT '当前处于成长弧线哪一步',
    profile_stale BOOLEAN NOT NULL DEFAULT FALSE COMMENT '档案改动后分卷档案/进展可能过期',
    first_appearance_chapter INT UNSIGNED NULL COMMENT '首次出场章节号',
    status ENUM('active','departed','dead') NOT NULL DEFAULT 'active' COMMENT '角色状态：活跃/退场/死亡',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_character_project_name (project_id, name),
    KEY idx_character_role (project_id, role),
    CONSTRAINT fk_character_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_character_faction FOREIGN KEY (faction_id) REFERENCES novel_faction(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='小说角色表';

CREATE TABLE IF NOT EXISTS app_character_alias (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id BIGINT UNSIGNED NOT NULL,
    character_id BIGINT UNSIGNED NOT NULL,
    alias VARCHAR(160) NOT NULL COMMENT '别名/称谓/称号',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_alias_project_alias (project_id, alias),
    KEY idx_alias_character (character_id),
    CONSTRAINT fk_alias_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_alias_character FOREIGN KEY (character_id) REFERENCES novel_character(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色别名/称谓';
CREATE TABLE IF NOT EXISTS novel_character_relationship (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '关系记录主键',
    source_character_id BIGINT UNSIGNED NOT NULL COMMENT '关系发起角色 ID',
    target_character_id BIGINT UNSIGNED NOT NULL COMMENT '关系目标角色 ID',
    relationship_type VARCHAR(200) NOT NULL COMMENT '关系类型',
    description TEXT NOT NULL COMMENT '关系描述',
    changed_at_chapter INT UNSIGNED NULL COMMENT '关系变化所在章节号',
    status VARCHAR(16) NOT NULL DEFAULT 'active' COMMENT 'active/ended（关系已结束或反转）',
    PRIMARY KEY (id),
    UNIQUE KEY uk_character_relationship (source_character_id, target_character_id, relationship_type),
    CONSTRAINT fk_relationship_source FOREIGN KEY (source_character_id) REFERENCES novel_character(id) ON DELETE CASCADE,
    CONSTRAINT fk_relationship_target FOREIGN KEY (target_character_id) REFERENCES novel_character(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色关系表';

CREATE TABLE IF NOT EXISTS novel_outline (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '大纲主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    version_no INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '大纲版本号',
    summary LONGTEXT NOT NULL COMMENT '整体大纲摘要',
    central_conflict TEXT NOT NULL COMMENT '全书核心冲突',
    themes LONGTEXT NOT NULL COMMENT '作品主题与表达方向说明',
    status ENUM('draft','approved','active','archived') NOT NULL DEFAULT 'draft' COMMENT '大纲状态：草稿/已确认/执行中/已归档',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_outline_version (project_id, version_no),
    KEY idx_outline_status (project_id, status),
    CONSTRAINT fk_outline_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='小说大纲版本表';

CREATE TABLE IF NOT EXISTS novel_outline_volume (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '分卷主键',
    outline_id BIGINT UNSIGNED NOT NULL COMMENT '所属大纲版本 ID',
    volume_number INT UNSIGNED NOT NULL COMMENT '卷序号',
    title VARCHAR(200) NOT NULL COMMENT '卷标题',
    summary LONGTEXT NOT NULL COMMENT '本卷内容摘要',
    protagonist_goal TEXT NOT NULL COMMENT '本卷主角目标',
    main_conflict TEXT NOT NULL COMMENT '本卷主要冲突',
    climax TEXT NOT NULL COMMENT '本卷高潮事件',
    ending_hook TEXT NOT NULL COMMENT '本卷结尾悬念',
    min_foreshadows INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '本卷最低伏笔数量',
    foreshadow_categories JSON NULL COMMENT '本卷要求伏笔类型',
    target_word_min INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '本卷目标字数下限',
    target_word_max INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '本卷目标字数上限',
    plot_progression LONGTEXT NULL COMMENT '本卷剧情进展规划',
    plan_brief JSON NULL COMMENT '本卷规划简报（方向/骨架/必含事件/角色与势力需求）',
    planned_chapter_start INT UNSIGNED NULL COMMENT '本卷章节规划起始章号',
    planned_chapter_end INT UNSIGNED NULL COMMENT '本卷章节规划结束章号',
    PRIMARY KEY (id),
    UNIQUE KEY uk_outline_volume_number (outline_id, volume_number),
    CONSTRAINT fk_volume_outline FOREIGN KEY (outline_id) REFERENCES novel_outline(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='大纲分卷表';

CREATE TABLE IF NOT EXISTS novel_plot_beat (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '剧情节点主键',
    volume_id BIGINT UNSIGNED NOT NULL COMMENT '所属分卷 ID',
    sort_order INT UNSIGNED NOT NULL COMMENT '本卷内排序序号',
    title VARCHAR(200) NOT NULL COMMENT '剧情节点标题',
    summary TEXT NOT NULL COMMENT '剧情节点内容',
    beat_type VARCHAR(80) NOT NULL DEFAULT 'plot' COMMENT '节点类型',
    foreshadowing LONGTEXT NOT NULL COMMENT '相关伏笔及回收计划说明',
  phase VARCHAR(20) NOT NULL DEFAULT '过渡' COMMENT '起始/过渡/高潮/结尾',
  target_words INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '本节点预估字数',
  next_volume_foreshadow TEXT NULL COMMENT '为下一卷埋设的伏笔',
    PRIMARY KEY (id),
    UNIQUE KEY uk_volume_beat_order (volume_id, sort_order),
    CONSTRAINT fk_beat_volume FOREIGN KEY (volume_id) REFERENCES novel_outline_volume(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='剧情节点表';

CREATE TABLE IF NOT EXISTS novel_volume_character (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '分卷角色戏份主键',
    volume_id BIGINT UNSIGNED NOT NULL COMMENT '所属分卷 ID',
    character_id BIGINT UNSIGNED NOT NULL COMMENT '复用的角色档案 ID',
    scenes TEXT NOT NULL COMMENT '角色在本卷的戏份与剧情作用',
    PRIMARY KEY (id),
    UNIQUE KEY uk_volume_character (volume_id, character_id),
    CONSTRAINT fk_volume_character_volume FOREIGN KEY (volume_id) REFERENCES novel_outline_volume(id) ON DELETE CASCADE,
    CONSTRAINT fk_volume_character_person FOREIGN KEY (character_id) REFERENCES novel_character(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='分卷角色戏份表';

CREATE TABLE IF NOT EXISTS novel_chapter (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '章节主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    volume_id BIGINT UNSIGNED NULL COMMENT '所属分卷 ID',
    plot_beat_id BIGINT UNSIGNED NULL COMMENT '绑定的剧情节点 ID',
    chapter_number INT UNSIGNED NOT NULL COMMENT '全书章节序号',
    title VARCHAR(200) NOT NULL DEFAULT '' COMMENT '章节标题',
    summary TEXT NOT NULL COMMENT '章节摘要（章节规划）',
    plan JSON NULL COMMENT '章节结构化规划：theme/contract/cast/scenes',
    actual_summary TEXT NULL COMMENT '正文写完后生成的事后摘要（实际发生了什么）',
    opening_type VARCHAR(32) NOT NULL DEFAULT '' COMMENT '章首引子类型（规划填）',
    hook_type VARCHAR(32) NOT NULL DEFAULT '' COMMENT '章末钩子类型（规划填）',
    hook_strength INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '钩子强度 1-5，0 表示未标注',
    fact_conflicts JSON NULL COMMENT '本章与事实词典的矛盾（name/fact_value/conflict）',
    check_state JSON NULL COMMENT '正文生成后的检查状态（word_range/self_check/review/conformance）',
    content LONGTEXT NOT NULL COMMENT '章节正文',
    status ENUM('planned','draft','reviewed','published') NOT NULL DEFAULT 'planned' COMMENT '章节状态：计划中/草稿/已审阅/已发布',
    word_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '正文总字数',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_project_chapter_number (project_id, chapter_number),
    KEY idx_chapter_volume (volume_id, chapter_number),
    CONSTRAINT fk_chapter_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_chapter_volume FOREIGN KEY (volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL,
    CONSTRAINT fk_chapter_plot_beat FOREIGN KEY (plot_beat_id) REFERENCES novel_plot_beat(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='小说章节表';

CREATE TABLE IF NOT EXISTS novel_chapter_character (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    chapter_id BIGINT UNSIGNED NOT NULL,
    character_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_chapter_character (chapter_id, character_id),
    CONSTRAINT fk_chapter_character_chapter FOREIGN KEY (chapter_id) REFERENCES novel_chapter(id) ON DELETE CASCADE,
    CONSTRAINT fk_chapter_character_person FOREIGN KEY (character_id) REFERENCES novel_character(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='章节出场角色表';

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

CREATE TABLE IF NOT EXISTS app_entity_review (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '审核记录主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说',
    chapter_id BIGINT UNSIGNED NOT NULL COMMENT '来源章节',
    entity_type VARCHAR(16) NOT NULL COMMENT 'character/faction',
    name VARCHAR(160) NOT NULL COMMENT '正文中的新名称',
    details LONGTEXT NOT NULL COMMENT '候选详情 JSON',
    evidence LONGTEXT NOT NULL COMMENT '正文证据 JSON',
    status VARCHAR(10) NOT NULL DEFAULT 'pending' COMMENT 'pending/approved/replaced/rejected',
    existing_id BIGINT UNSIGNED NULL COMMENT '替换时使用的现有角色/势力 ID',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at DATETIME NULL,
    PRIMARY KEY (id),
    KEY idx_entity_review_project_status (project_id, status),
    KEY idx_entity_review_chapter (chapter_id),
    CONSTRAINT fk_entity_review_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_entity_review_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_entity_review_chapter FOREIGN KEY (chapter_id) REFERENCES novel_chapter(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='正文新角色/新势力审核表';

CREATE TABLE IF NOT EXISTS novel_fact (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id BIGINT UNSIGNED NOT NULL,
    name VARCHAR(200) NOT NULL COMMENT '事实名：年龄/时间线/物品归属等',
    category VARCHAR(32) NOT NULL DEFAULT 'number' COMMENT '分类：number/timeline/item/term/promise/other',
    value VARCHAR(500) NOT NULL DEFAULT '' COMMENT '具体数值或表述',
    first_chapter BIGINT UNSIGNED NULL COMMENT '首现章节号',
    known VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '读者已知',
    truth LONGTEXT NULL COMMENT '完整真相',
    reveal_chapter BIGINT UNSIGNED NULL COMMENT '计划揭示章节号',
    status VARCHAR(16) NOT NULL DEFAULT 'active' COMMENT 'active/revealed/abandoned',
    source VARCHAR(16) NOT NULL DEFAULT 'chapter' COMMENT 'chapter/manual',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_fact_project_name (project_id, name),
    KEY idx_fact_project_category (project_id, category),
    CONSTRAINT fk_fact_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='设定与事实词典';
CREATE TABLE IF NOT EXISTS novel_foreshadow (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id BIGINT UNSIGNED NOT NULL,
    title VARCHAR(200) NOT NULL,
    category VARCHAR(32) NOT NULL DEFAULT 'other',
    level VARCHAR(16) NOT NULL DEFAULT 'book',
    target_volume_id BIGINT UNSIGNED NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'planned',
    source VARCHAR(16) NOT NULL DEFAULT 'preset',
    summary TEXT NOT NULL,
    details LONGTEXT NOT NULL,
    planted_outline_id BIGINT UNSIGNED NULL,
    planted_volume_id BIGINT UNSIGNED NULL,
    planted_chapter_id BIGINT UNSIGNED NULL,
    consumed_outline_id BIGINT UNSIGNED NULL,
    consumed_volume_id BIGINT UNSIGNED NULL,
    consumed_chapter_id BIGINT UNSIGNED NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_foreshadow_project_status (project_id, status),
    KEY idx_foreshadow_project_category (project_id, category),
    KEY idx_foreshadow_project_level (project_id, level),
    CONSTRAINT fk_foreshadow_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_foreshadow_planted_outline FOREIGN KEY (planted_outline_id) REFERENCES novel_outline(id) ON DELETE SET NULL,
    CONSTRAINT fk_foreshadow_planted_volume FOREIGN KEY (planted_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL,
    CONSTRAINT fk_foreshadow_target_volume FOREIGN KEY (target_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL,
    CONSTRAINT fk_foreshadow_planted_chapter FOREIGN KEY (planted_chapter_id) REFERENCES novel_chapter(id) ON DELETE SET NULL,
    CONSTRAINT fk_foreshadow_consumed_outline FOREIGN KEY (consumed_outline_id) REFERENCES novel_outline(id) ON DELETE SET NULL,
    CONSTRAINT fk_foreshadow_consumed_volume FOREIGN KEY (consumed_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL,
    CONSTRAINT fk_foreshadow_consumed_chapter FOREIGN KEY (consumed_chapter_id) REFERENCES novel_chapter(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='伏笔档案表';

CREATE TABLE IF NOT EXISTS novel_misc_note (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id BIGINT UNSIGNED NOT NULL,
    note_type VARCHAR(32) NOT NULL,
    scope VARCHAR(16) NOT NULL DEFAULT 'global',
    volume_id BIGINT UNSIGNED NULL,
    title VARCHAR(200) NOT NULL,
    summary TEXT NOT NULL,
    details LONGTEXT NOT NULL,
    source VARCHAR(16) NOT NULL DEFAULT 'analysis',
    first_chapter_id BIGINT UNSIGNED NULL,
    last_chapter_id BIGINT UNSIGNED NULL,
    merged_global_id BIGINT UNSIGNED NULL,
    merged_volume_id BIGINT UNSIGNED NULL,
    merged_at DATETIME NULL,
    manual_override TINYINT(1) NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_misc_note_project_scope_volume_type_title (project_id, scope, volume_id, note_type, title),
    KEY idx_misc_note_project_type (project_id, note_type),
    CONSTRAINT fk_misc_note_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_misc_note_volume FOREIGN KEY (volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL,
    CONSTRAINT fk_misc_note_merged_volume FOREIGN KEY (merged_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL,
    CONSTRAINT fk_misc_note_first_chapter FOREIGN KEY (first_chapter_id) REFERENCES novel_chapter(id) ON DELETE SET NULL,
    CONSTRAINT fk_misc_note_last_chapter FOREIGN KEY (last_chapter_id) REFERENCES novel_chapter(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='小说杂记表';

CREATE TABLE IF NOT EXISTS novel_character_progress (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '正文人物进展主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    chapter_id BIGINT UNSIGNED NOT NULL COMMENT '来源章节 ID',
    character_id BIGINT UNSIGNED NOT NULL COMMENT '对应人物 ID',
    content_hash CHAR(64) NOT NULL COMMENT '来源正文 SHA256，防止旧事实用于已改正文',
    actions TEXT NOT NULL COMMENT '本章已发生的行动与结果',
    current_state TEXT NOT NULL COMMENT '截至本章的人物状态',
    relationships TEXT NOT NULL COMMENT '截至本章的人物关系与本章变化',
    evidence TEXT NOT NULL COMMENT '本章正文原句数组的 JSON 文本',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '记录创建时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_progress_chapter_character (chapter_id, character_id),
    KEY ix_novel_character_progress_project_id (project_id),
    KEY ix_novel_character_progress_character_id (character_id),
    CONSTRAINT fk_progress_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_progress_chapter FOREIGN KEY (chapter_id) REFERENCES novel_chapter(id) ON DELETE CASCADE,
    CONSTRAINT fk_progress_character FOREIGN KEY (character_id) REFERENCES novel_character(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='正文人物进展档案表';

CREATE TABLE IF NOT EXISTS novel_book_plan (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '全书蓝图版本主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    version_no INT UNSIGNED NOT NULL COMMENT '蓝图版本号',
    end_condition TEXT NOT NULL COMMENT '全书完结条件（自然语言）',
    required_end_phrases JSON NOT NULL COMMENT '终章必须出现的短语 JSON 数组',
    forbidden_end_phrases JSON NOT NULL COMMENT '终章禁止出现的短语 JSON 数组',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_book_plan_version (project_id, version_no),
    KEY idx_book_plan_project (project_id),
    CONSTRAINT fk_book_plan_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全书蓝图版本与终章检查约束';

CREATE TABLE IF NOT EXISTS novel_canon_assertion (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '正典断言主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    entity_type VARCHAR(32) NOT NULL COMMENT '实体类型 character/item/place/faction/promise/timeline/fact/term',
    entity_key VARCHAR(200) NOT NULL COMMENT '实体稳定键：人物 ID 或业务键',
    entity_name VARCHAR(200) NOT NULL DEFAULT '' COMMENT '实体展示名',
    attribute VARCHAR(64) NOT NULL COMMENT '属性：life_status/owner/quantity/deadline_chapter/current_state 等',
    value LONGTEXT NOT NULL COMMENT '属性值；按 attribute 约定语义',
    valid_from_chapter INT NULL COMMENT '生效起始章号',
    valid_to_chapter INT NULL COMMENT '失效章号；空表示尚未失效',
    source_chapter_id BIGINT UNSIGNED NULL COMMENT '证据来源章节 ID',
    source_quote LONGTEXT NOT NULL COMMENT '证据正文原句',
    origin VARCHAR(32) NOT NULL DEFAULT 'manual' COMMENT 'blueprint/outline/summary/progress/fact/chapter/manual',
    validity_kind VARCHAR(32) NOT NULL DEFAULT 'fact' COMMENT 'fact/belief/rumor/plan',
    status VARCHAR(16) NOT NULL DEFAULT 'candidate' COMMENT 'candidate/established/superseded/rejected',
    confidence FLOAT NOT NULL DEFAULT 1 COMMENT '抽取置信度',
    supersedes_id BIGINT UNSIGNED NULL COMMENT '替代的旧断言 ID',
    fingerprint CHAR(64) NOT NULL COMMENT '幂等指纹',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_canon_project_fingerprint (project_id, fingerprint),
    KEY idx_canon_project_entity (project_id, entity_type, entity_key),
    KEY idx_canon_project_status (project_id, status),
    CONSTRAINT fk_canon_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_canon_source_chapter FOREIGN KEY (source_chapter_id) REFERENCES novel_chapter(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全书正典状态账本断言';

CREATE TABLE IF NOT EXISTS app_consistency_approval (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    account_id BIGINT UNSIGNED NOT NULL,
    project_id BIGINT UNSIGNED NOT NULL,
    job_id VARCHAR(64) NOT NULL,
    issue_index INT NOT NULL,
    payload LONGTEXT NOT NULL,
    status VARCHAR(10) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_consistency_issue (account_id, job_id, issue_index),
    KEY idx_consistency_pending (account_id, status, created_at),
    CONSTRAINT fk_consistency_approval_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_consistency_approval_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='一致性修复意见审批记录';
CREATE TABLE IF NOT EXISTS app_consistency_issue (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '一致性问题生命周期主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    fingerprint CHAR(64) NOT NULL COMMENT '问题去重指纹',
    source VARCHAR(16) NOT NULL DEFAULT 'model' COMMENT 'model/canon',
    severity VARCHAR(16) NOT NULL COMMENT 'major/minor',
    category VARCHAR(64) NOT NULL DEFAULT '' COMMENT '问题类别',
    title VARCHAR(500) NOT NULL COMMENT '问题标题',
    payload LONGTEXT NOT NULL COMMENT '完整问题快照 JSON',
    evidence_chapter_ids LONGTEXT NOT NULL COMMENT '证据章节 ID JSON',
    status VARCHAR(16) NOT NULL DEFAULT 'open' COMMENT 'open/accepted/fixing/resolved/waived/stale',
    first_seen_job_id VARCHAR(64) NOT NULL COMMENT '首次发现任务 ID',
    last_seen_job_id VARCHAR(64) NOT NULL COMMENT '最近验证任务 ID',
    first_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP NULL,
    waived_by BIGINT UNSIGNED NULL COMMENT '豁免操作人',
    waived_reason LONGTEXT NULL COMMENT '豁免原因',
    waived_at TIMESTAMP NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_consistency_issue_project_fingerprint (project_id, fingerprint),
    KEY idx_consistency_issue_status (project_id, status, severity),
    CONSTRAINT fk_consistency_issue_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_consistency_issue_waiver FOREIGN KEY (waived_by) REFERENCES app_account(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='一致性问题持久化与生命周期';
CREATE TABLE IF NOT EXISTS app_outline_ledger (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '台账快照主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目',
    volume_number INT UNSIGNED NOT NULL COMMENT '目标卷号',
    ledger JSON NOT NULL COMMENT '规划时抽取的上一卷台账',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_outline_ledger_volume (project_id, volume_number),
    CONSTRAINT fk_outline_ledger_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='大纲规划台账快照';

CREATE TABLE IF NOT EXISTS app_outline_plan_draft (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '规划草稿主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目',
    volume_number INT UNSIGNED NOT NULL COMMENT '目标卷号',
    stage VARCHAR(20) NOT NULL COMMENT '进度：direction/skeleton/requirements/brief/done',
    state JSON NOT NULL COMMENT '方向/骨架/需求单/简报快照',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_outline_plan_draft_volume (project_id, volume_number),
    CONSTRAINT fk_outline_plan_draft_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='大纲规划草稿';

CREATE TABLE IF NOT EXISTS app_character_template (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '角色模板主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    name VARCHAR(160) NOT NULL COMMENT '角色名或原型名',
    source VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源作品',
  genre VARCHAR(40) NOT NULL DEFAULT '' COMMENT '出处作品类型',
  category VARCHAR(20) NOT NULL DEFAULT '其他' COMMENT '模板分类：主角/反派/女主/配角/其他',
    role_position VARCHAR(20) NOT NULL DEFAULT '配角' COMMENT '角色定位：主角/核心角色/配角/背景群像',
    role_functions TEXT NOT NULL COMMENT '角色功能标签 JSON',
    lead_candidate TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否可作主角候选',
    archetype VARCHAR(80) NOT NULL DEFAULT '' COMMENT '原型类型',
    summary TEXT NOT NULL COMMENT '模板简介',
    traits TEXT NOT NULL COMMENT '性格与行为特征 JSON',
    motivation TEXT NOT NULL COMMENT '核心动机',
    conflict TEXT NOT NULL COMMENT '核心冲突',
    arc TEXT NOT NULL COMMENT '成长/变化弧线',
    appeal TEXT NOT NULL COMMENT '读者记忆点',
    charm TEXT NOT NULL COMMENT '角色魅力',
    skills TEXT NOT NULL COMMENT '技能档案',
    tags TEXT NOT NULL COMMENT '标签 JSON',
    factions TEXT NOT NULL COMMENT '所属势力 JSON',
    source_url TEXT NOT NULL COMMENT '检索来源链接',
  analysis TEXT NOT NULL COMMENT '人物分析思路',
    injected_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '注入生成次数',
  is_shared TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否共享给全账号',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_character_template (account_id, name, source),
    CONSTRAINT fk_character_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='网文角色模板库';

CREATE TABLE IF NOT EXISTS app_creation_plan (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '创作工作台主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目',
    stage VARCHAR(20) NOT NULL DEFAULT 'world_seed' COMMENT '阶段：world_seed/factions/characters/discuss/allocate/done',
    total_word_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '全书总字数',
    volume_ratio VARCHAR(20) NOT NULL DEFAULT '' COMMENT '分卷比例，如343',
    world_seed LONGTEXT NULL COMMENT '世界观种子 JSON',
    allocation LONGTEXT NULL COMMENT '剧情分配方案 JSON',
    seed_draft LONGTEXT NULL COMMENT '世界观种子逐题草稿 JSON',
    stage_constructs LONGTEXT NULL COMMENT '新建小说五阶段构造与设置 JSON',
    template_refs LONGTEXT NULL COMMENT '选中的角色/剧情模板 ID JSON',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_creation_plan_project (project_id),
    KEY idx_creation_plan_account (account_id),
    CONSTRAINT fk_creation_plan_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_plan_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作工作台计划';

CREATE TABLE IF NOT EXISTS app_creation_entity (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '创作实体草稿主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    plan_id BIGINT UNSIGNED NOT NULL COMMENT '创作计划主键',
    kind VARCHAR(20) NOT NULL COMMENT '类型：world/faction/character',
    name VARCHAR(160) NOT NULL COMMENT '实体名称',
    draft LONGTEXT NOT NULL COMMENT '实体草稿 JSON',
    version INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '草稿版本',
    locked TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否定稿；定稿后才参与剧情分配',
    finalized_id BIGINT UNSIGNED NULL COMMENT '定稿后写入的正式档案 ID',
    finalized_version INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '已同步到正式档案的草稿版本',
    sort_order INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '展示顺序',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_creation_entity_name (plan_id, kind, name),
    KEY idx_creation_entity_plan_kind (plan_id, kind),
    CONSTRAINT fk_creation_entity_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_entity_plan FOREIGN KEY (plan_id) REFERENCES app_creation_plan(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作工作台实体草稿';

CREATE TABLE IF NOT EXISTS app_creation_entity_version (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '实体版本主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    entity_id BIGINT UNSIGNED NOT NULL COMMENT '实体草稿主键',
    version INT UNSIGNED NOT NULL COMMENT '版本号',
    draft LONGTEXT NOT NULL COMMENT '该版本草稿 JSON',
    source VARCHAR(20) NOT NULL DEFAULT 'manual' COMMENT '来源：generated/manual/rewrite/discussion/restore',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_creation_entity_version (entity_id, version),
    KEY idx_creation_entity_version_account (account_id),
    CONSTRAINT fk_creation_entity_version_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_entity_version_entity FOREIGN KEY (entity_id) REFERENCES app_creation_entity(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作实体版本历史';

CREATE TABLE IF NOT EXISTS app_creation_message (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '讨论消息主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    plan_id BIGINT UNSIGNED NOT NULL COMMENT '创作计划主键',
    entity_id BIGINT UNSIGNED NOT NULL COMMENT '实体草稿主键',
    role VARCHAR(20) NOT NULL COMMENT '角色：user/assistant',
    content LONGTEXT NOT NULL COMMENT '消息内容',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_creation_message_entity (entity_id, id),
    CONSTRAINT fk_creation_message_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_message_plan FOREIGN KEY (plan_id) REFERENCES app_creation_plan(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_message_entity FOREIGN KEY (entity_id) REFERENCES app_creation_entity(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作实体讨论记录';

CREATE TABLE IF NOT EXISTS app_plot_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '剧情模板主键',
  account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
  name VARCHAR(160) NOT NULL COMMENT '作品/剧情名称',
  source VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源作品',
  genre VARCHAR(40) NOT NULL DEFAULT '' COMMENT '题材',
  plot_scope VARCHAR(20) NOT NULL DEFAULT '' COMMENT '剧情范围：整书主线/卷级主线/阶段篇章/支线副本',
  plot_functions LONGTEXT NOT NULL COMMENT '剧情作用 JSON',
  applicable_stages LONGTEXT NOT NULL COMMENT '适用阶段 JSON',
  conflict_scale VARCHAR(20) NOT NULL DEFAULT '' COMMENT '冲突层级：个人/组织/体制/世界/规则',
  expected_words_min INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '预计正文最少字数',
  expected_words_max INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '预计正文最多字数',
  expected_words_basis TEXT NOT NULL COMMENT '预计字数估算依据',
  template_type VARCHAR(20) NOT NULL DEFAULT '完整剧情' COMMENT '完整剧情/开头模板/过渡模板/副本探索模板',
  summary TEXT NOT NULL COMMENT '核心冲突概括',
  initiation TEXT NOT NULL COMMENT '剧情发起',
  progression TEXT NOT NULL COMMENT '剧情推进',
  ending TEXT NOT NULL COMMENT '结局与余波',
  foreshadowing TEXT NOT NULL COMMENT '伏笔构造',
  connections TEXT NOT NULL COMMENT '剧情关联（承上启下）',
  conflict_construction TEXT NOT NULL COMMENT '冲突构造',
  faction_analysis LONGTEXT NOT NULL COMMENT '出场势力 JSON',
  cast_analysis LONGTEXT NOT NULL COMMENT '出场人数与角色分工 JSON',
  usage_advice TEXT NOT NULL COMMENT '剧情使用建议',
  analysis TEXT NOT NULL COMMENT '结构分析',
  nodes LONGTEXT NOT NULL COMMENT '关键节点 JSON',
  story_threads LONGTEXT NOT NULL COMMENT '剧情线程 JSON',
  arcs LONGTEXT NOT NULL COMMENT '剧情篇章 JSON',
  promise LONGTEXT NOT NULL COMMENT '读者承诺 JSON',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_plot_template (account_id, name, source),
  CONSTRAINT fk_plot_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='剧情模板库';

CREATE TABLE IF NOT EXISTS app_world_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '世界观模板主键',
  account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
  name VARCHAR(160) NOT NULL COMMENT '世界名称',
  source VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源作品',
  genre VARCHAR(40) NOT NULL DEFAULT '' COMMENT '题材',
  era TEXT NOT NULL, main_regions TEXT NOT NULL, civilization_level TEXT NOT NULL,
  core_concept TEXT NOT NULL, special_feature TEXT NOT NULL,
  allowed TEXT NOT NULL, forbidden TEXT NOT NULL, power_core TEXT NOT NULL,
  use_conditions TEXT NOT NULL, costs TEXT NOT NULL, failure_consequences TEXT NOT NULL,
  countermeasures TEXT NOT NULL, summary TEXT NOT NULL, analysis TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_world_template (account_id, name, source),
  CONSTRAINT fk_world_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='世界观模板库';

CREATE TABLE IF NOT EXISTS app_faction_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '势力模板主键',
  account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
  name VARCHAR(160) NOT NULL COMMENT '势力名称',
  source VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源作品',
  genre VARCHAR(40) NOT NULL DEFAULT '' COMMENT '题材',
  faction_type VARCHAR(20) NOT NULL DEFAULT '其他' COMMENT '宗门/家族/王朝/组织/商盟/军队/其他',
  alignment VARCHAR(20) NOT NULL DEFAULT '' COMMENT '势力立场：绝对正义/结果正义/中立/利己之恶/绝对邪恶',
  behavior VARCHAR(16) NOT NULL DEFAULT '' COMMENT '行事方式：守序/务实/混乱',
  goal TEXT NOT NULL, doctrine TEXT NOT NULL, resources TEXT NOT NULL, territory TEXT NOT NULL,
  structure TEXT NOT NULL, history TEXT NOT NULL, allies TEXT NOT NULL, enemies TEXT NOT NULL,
  conflict TEXT NOT NULL, summary TEXT NOT NULL, members TEXT NOT NULL COMMENT '成员角色名 JSON', analysis TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_faction_template (account_id, name, source),
  CONSTRAINT fk_faction_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='势力模板库';

CREATE TABLE IF NOT EXISTS app_novel_creation_draft (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '新建小说草稿主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    title VARCHAR(200) NOT NULL DEFAULT '' COMMENT '作品名称（列表展示用，可为空）',
    stage TINYINT UNSIGNED NOT NULL DEFAULT 1 COMMENT '当前阶段 1-5',
    payload LONGTEXT NOT NULL COMMENT '五阶段草稿 JSON（表单、模板选择、对话、阶段构造）',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_novel_creation_draft_account (account_id, updated_at),
    CONSTRAINT fk_novel_creation_draft_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='新建小说流程草稿';
