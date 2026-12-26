"""Shared SQL table expressions for the API and account ownership checks."""

from sqlalchemy import JSON, Boolean, DateTime, Integer, column, table

from api.novel_contracts import CRUD_RESOURCES


_sql_types = {"collected_data": JSON(), "template": JSON(), "foreshadow_categories": JSON(),
              "is_current": Boolean(), "is_public": Boolean(), "target_word_count": Integer(),
              "style_baseline": JSON(), "fact_conflicts": JSON(), "plan": JSON()}
tables = {
    resource.table_name: table(
        resource.table_name, column("id"),
        *(column(key, _sql_types.get(key)) for key in resource.create_schema.model_fields),
        *(column(key) for key in resource.timestamps),
        *([column("account_id")] if resource.account_owned else []),
        *(column(key, DateTime()) for key in ("deleted_at", "purge_at")
          if resource.table_name == "novel_project"),
    ) for resource in CRUD_RESOURCES
}

# 分卷的规划简报不在 CRUD create schema 里，单独补进轻量表定义（P1/P2 规划流程写入）。
tables["novel_outline_volume"].append_column(column("plan_brief", JSON()))
# 章节的检查状态不在 CRUD create schema 里，由正文生成/审读/体检直接读写。
tables["novel_chapter"].append_column(column("check_state", JSON()))
tables["novel_book_plan"] = table(
    "novel_book_plan", column("id"), column("project_id"), column("version_no"),
    column("end_condition"), column("required_end_phrases", JSON()),
    column("forbidden_end_phrases", JSON()), column("created_at"), column("updated_at"))
