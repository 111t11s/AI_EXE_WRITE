"""读者评审团的结构化输入、单读者报告与汇总报告。"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from api.novel_schemas import RowId
from api.writing_schemas import Generated, WritingInput


ReaderRoleId = Literal["passerby", "veteran", "character", "lore", "continuity", "editor"]
ReaderIssueSeverity = Literal["P0", "P1", "P2"]
ReaderIssueArea = Literal[
    "comprehension", "continuity", "character", "world", "plot", "pacing", "market", "emotion",
]

ReaderText = Annotated[str, Field(min_length=1, max_length=1200)]
ReaderShortText = Annotated[str, Field(min_length=1, max_length=500)]


class ReaderScores(Generated):
    """读者自评：都按 0—10 分，汇总时只做平均，不做跨角色强行统一解释。"""

    comprehension: float = Field(ge=0, le=10)
    opening: float = Field(ge=0, le=10)
    retention: float = Field(ge=0, le=10)
    payoff: float = Field(ge=0, le=10)
    freshness: float = Field(ge=0, le=10)


class ReaderDropOff(Generated):
    chapter_number: int = Field(default=0, ge=0, le=10000)
    evidence: ReaderShortText
    reason: ReaderShortText


class ReaderIssue(Generated):
    severity: ReaderIssueSeverity
    area: ReaderIssueArea
    chapter_number: int = Field(default=0, ge=0, le=10000)
    quote: ReaderShortText
    reader_impact: ReaderShortText
    suggestion: ReaderShortText


class ReaderReview(Generated):
    """一个读者智能体独立阅读后的报告；不包含作者内部 ID 和生成提示词。"""

    can_follow: bool
    verdict: ReaderText
    scores: ReaderScores
    drop_off_points: list[ReaderDropOff] = Field(default_factory=list, max_length=5)
    strongest_hook: str = Field(default="", max_length=600)
    issues: list[ReaderIssue] = Field(default_factory=list, max_length=10)
    top_suggestions: list[str] = Field(default_factory=list, max_length=5)


class ReaderConsensusIssue(Generated):
    severity: ReaderIssueSeverity
    area: ReaderIssueArea
    chapter_number: int = Field(default=0, ge=0, le=10000)
    problem: ReaderText
    evidence: ReaderShortText
    supporting_roles: list[str] = Field(default_factory=list, max_length=6)
    suggestion: ReaderText


class ReaderPanelSummary(Generated):
    overall_verdict: ReaderText
    top_issues: list[ReaderConsensusIssue] = Field(default_factory=list, max_length=10)
    top_strengths: list[str] = Field(default_factory=list, max_length=6)
    priority_actions: list[str] = Field(default_factory=list, max_length=6)
    reader_disagreements: list[str] = Field(default_factory=list, max_length=5)


class ReaderReviewItem(Generated):
    reader_id: ReaderRoleId
    reader_name: str = Field(min_length=1, max_length=80)
    review: ReaderReview


class ReaderPanelRequest(WritingInput):
    """章节优先用 chapter_ids；不传时取前 chapter_limit 个已有正文的章节。"""

    chapter_ids: list[RowId] = Field(default_factory=list, max_length=20)
    chapter_limit: int = Field(default=5, ge=1, le=20)
    reader_ids: list[ReaderRoleId] = Field(default_factory=list, max_length=6)

    @field_validator("chapter_ids")
    @classmethod
    def unique_chapters(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("评审章节不能重复")
        return values

    @field_validator("reader_ids")
    @classmethod
    def unique_readers(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("读者角色不能重复")
        return values


class ReaderPanelReport(Generated):
    """汇总结果；章节正文由读取接口按需返回，报告本身只保留读者意见。"""

    report_id: str
    project_id: int
    project_title: str
    chapter_numbers: list[int] = Field(default_factory=list, max_length=20)
    generated_at: str
    readers: list[ReaderReviewItem] = Field(default_factory=list)
    failed_readers: list[dict] = Field(default_factory=list)
    average_scores: ReaderScores
    summary: ReaderPanelSummary


class ReaderPanelLatest(BaseModel):
    checked_at: str | None = None
    report: ReaderPanelReport | None = None
