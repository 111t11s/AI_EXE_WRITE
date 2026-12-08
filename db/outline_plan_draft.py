"""大纲规划草稿：保存方向、骨架、需求单、简报的中间状态，支持刷新或换设备后继续。"""

from sqlalchemy import (BigInteger, Column, DateTime, ForeignKey, Integer, JSON, MetaData, String,
                        Table, UniqueConstraint, func)
from sqlalchemy.dialects.mysql import BIGINT


metadata = MetaData()
row_id = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
Table("novel_project", metadata, Column("id", row_id, primary_key=True))

outline_plan_draft = Table(
    "app_outline_plan_draft", metadata,
    Column("id", row_id, primary_key=True, autoincrement=True, comment="规划草稿主键"),
    Column("project_id", row_id, ForeignKey("novel_project.id", ondelete="CASCADE"),
           nullable=False, index=True, comment="所属小说项目"),
    Column("volume_number", Integer, nullable=False, comment="目标卷号"),
    Column("stage", String(20), nullable=False, comment="进度：direction/skeleton/requirements/brief/done"),
    Column("state", JSON, nullable=False, comment="方向/骨架/需求单/简报快照"),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp()),
    Column("updated_at", DateTime, nullable=False, server_default=func.current_timestamp()),
    UniqueConstraint("project_id", "volume_number", name="uk_outline_plan_draft_volume"),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", comment="大纲规划草稿",
)
