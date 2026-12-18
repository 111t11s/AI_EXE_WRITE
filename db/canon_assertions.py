"""Structured canonical assertions for the book-level consistency ledger."""

from sqlalchemy import BigInteger, Column, DateTime, Float, ForeignKey, Integer, MetaData, String, Table, Text, UniqueConstraint, func
from sqlalchemy.dialects.mysql import BIGINT


metadata = MetaData()
row_id = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
for name in ("novel_project", "novel_chapter"):
    Table(name, metadata, Column("id", row_id, primary_key=True))

canon_assertion = Table(
    "novel_canon_assertion", metadata,
    Column("id", row_id, primary_key=True, autoincrement=True, comment="正典断言主键"),
    Column("project_id", row_id, ForeignKey("novel_project.id", ondelete="CASCADE"), nullable=False,
           index=True, comment="所属小说项目 ID"),
    Column("entity_type", String(32), nullable=False, comment="实体类型 character/item/place/faction/promise/timeline/fact/term"),
    Column("entity_key", String(200), nullable=False, comment="实体稳定键：人物 ID 或业务键"),
    Column("entity_name", String(200), nullable=False, server_default="", comment="实体展示名"),
    Column("attribute", String(64), nullable=False, comment="属性：life_status/owner/quantity/deadline_chapter/current_state 等"),
    Column("value", Text, nullable=False, comment="属性值；按 attribute 约定语义"),
    Column("valid_from_chapter", Integer, nullable=True, comment="生效起始章号"),
    Column("valid_to_chapter", Integer, nullable=True, comment="失效章号；空表示尚未失效"),
    Column("source_chapter_id", row_id, ForeignKey("novel_chapter.id", ondelete="CASCADE"), nullable=True,
           comment="证据来源章节 ID"),
    Column("source_quote", Text, nullable=False, comment="证据正文原句"),
    Column("origin", String(32), nullable=False, server_default="manual",
           comment="blueprint/outline/summary/progress/fact/chapter/manual"),
    Column("validity_kind", String(32), nullable=False, server_default="fact",
           comment="fact/belief/rumor/plan；事实与角色认知/传闻分开"),
    Column("status", String(16), nullable=False, server_default="candidate",
           comment="candidate/established/superseded/rejected"),
    Column("confidence", Float, nullable=False, server_default="1", comment="抽取置信度"),
    Column("supersedes_id", row_id, nullable=True, comment="替代的旧断言 ID"),
    Column("fingerprint", String(64), nullable=False, comment="幂等指纹"),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp(), comment="创建时间"),
    Column("updated_at", DateTime, nullable=False, server_default=func.current_timestamp(),
           onupdate=func.current_timestamp(), comment="更新时间"),
    UniqueConstraint("project_id", "fingerprint", name="uk_canon_project_fingerprint"),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", comment="全书正典状态账本断言",
)
