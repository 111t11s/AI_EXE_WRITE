"""大纲规划台账快照：记录某一卷规划时抽取到的上一卷状态。

台账本身仍可按需实时抽取；快照用于回答"这版大纲是基于哪些事实规划的"。
"""

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, JSON, MetaData, Table, UniqueConstraint, func
from sqlalchemy.dialects.mysql import BIGINT


metadata = MetaData()
row_id = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
Table("novel_project", metadata, Column("id", row_id, primary_key=True))

outline_ledger = Table(
    "app_outline_ledger", metadata,
    Column("id", row_id, primary_key=True, autoincrement=True, comment="台账快照主键"),
    Column("project_id", row_id, ForeignKey("novel_project.id", ondelete="CASCADE"),
           nullable=False, index=True, comment="所属小说项目"),
    Column("volume_number", Integer, nullable=False, comment="目标卷号"),
    Column("ledger", JSON, nullable=False, comment="规划时抽取的上一卷台账"),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp()),
    Column("updated_at", DateTime, nullable=False, server_default=func.current_timestamp()),
    UniqueConstraint("project_id", "volume_number", name="uk_outline_ledger_volume"),
    mysql_engine="InnoDB", mysql_charset="utf8mb4", comment="大纲规划台账快照",
)
