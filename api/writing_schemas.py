"""Inputs, generated artifacts and receipts for the novel writing workflow."""

import json
import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.novel_schemas import RowId, Sequence
from api.volume_budget import VolumeBudgetError, normalize_ratio, parse_ratio
from core.faction_alignment import FactionAlignment, FactionBehavior


Title = Annotated[str, Field(min_length=1, max_length=200)]
Detail = Annotated[str, Field(min_length=1, max_length=4000)]

OutlineTheme = Literal[
    "development", "comeback", "ending", "survival",
    "revenge", "mystery", "relationship", "custom",
]

OUTLINE_THEME_LABELS = {
    "development": "发育（成长推进）",
    "comeback": "逆袭",
    "ending": "结尾收束",
    "survival": "逃杀（生存竞逐）",
    "revenge": "复仇",
    "mystery": "揭秘",
    "relationship": "关系推进",
    "custom": "自定义主题",
}

FORESHADOW_CATEGORY_LABELS = {
    "identity": "身份秘密", "treasure": "秘宝奇物", "event": "事件真相",
    "relationship": "关系伏笔", "ability": "能力来历", "world": "世界规则",
    "prophecy": "预言征兆", "debt": "人情仇恨", "location": "地点秘密", "other": "其他",
}


class WritingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    instruction: str = Field(default="", max_length=2000)
    # 可选模型配置 ID（GET /api/v1/models）；省略时使用主模型。
    model: str | None = Field(default=None, max_length=40)
    # False = 请求模型尽量不输出思考过程（前端「深度思考」开关关闭时发送）。
    thinking: bool | None = None


class OutlineRequest(WritingInput):
    volume_count: int = Field(default=1, ge=1, le=5)
    volume_number: int = Field(default=0, ge=0, le=1000)
    volume_theme: str = Field(default="", max_length=500)
    outline_theme: OutlineTheme = "development"
    min_foreshadows: int = Field(default=0, ge=0, le=3)
    foreshadow_categories: list[str] = Field(default_factory=list, max_length=3)
    target_word_min: int = Field(default=0, ge=0, le=10_000_000)
    target_word_max: int = Field(default=0, ge=0, le=10_000_000)
    # 全书总字数与分卷比例：两者都给时按比例覆盖本卷 target_word_min/max。
    total_word_count: int = Field(default=0, ge=0, le=10_000_000)
    volume_ratio: str = Field(default="", max_length=20)
    plot_progression: str = Field(default="", max_length=4000)
    consume_foreshadow_ids: list[RowId] = Field(default_factory=list, max_length=30)
    plant_foreshadow_ids: list[RowId] = Field(default_factory=list, max_length=30)
    # P1 规划简报：用户确认过的方向/骨架/必含事件；不落库，随任务请求持久化。
    brief: dict[str, object] | None = None

    @field_validator("brief")
    @classmethod
    def limited_brief(cls, value):
        if value is None:
            return value
        if len(json.dumps(value, ensure_ascii=False)) > 30_000:
            raise ValueError("规划简报过大，请精简后再提交")
        return value

    @field_validator("foreshadow_categories")
    @classmethod
    def unique_foreshadow_categories(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("伏笔类型不能重复选择")
        if any(value not in FORESHADOW_CATEGORY_LABELS for value in values):
            raise ValueError("存在不支持的伏笔类型")
        return values

    @field_validator("volume_ratio")
    @classmethod
    def valid_volume_ratio(cls, value: str) -> str:
        try:
            return normalize_ratio(value)
        except VolumeBudgetError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def validate_outline_plan(self):
        if self.target_word_min and self.target_word_max and self.target_word_max < self.target_word_min:
            raise ValueError("大纲总体字数上限不能小于下限")
        if self.total_word_count:
            count = len(parse_ratio(self.volume_ratio)) or self.volume_count
            if self.total_word_count < count * 1000:
                raise ValueError(f"总字数至少需要 {count * 1000:,} 字才能切成 {count} 卷")
        return self

    @field_validator("consume_foreshadow_ids", "plant_foreshadow_ids")
    @classmethod
    def unique_foreshadows(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("伏笔不能重复选择")
        return values

    @model_validator(mode="after")
    def disjoint_foreshadows(self):
        if set(self.consume_foreshadow_ids) & set(self.plant_foreshadow_ids):
            raise ValueError("同一伏笔不能同时设为消费和预埋")
        return self

    @model_validator(mode="after")
    def require_custom_theme_description(self):
        if self.outline_theme == "custom" and not self.instruction.strip():
            raise ValueError("选择自定义主题时请在补充要求中说明主题")
        return self


class ChapterPlanRequest(WritingInput):
    start_chapter: Sequence = 1
    # Retained for old clients; planning now derives the whole-volume length
    # from the volume word budget and the 2500–3500 character target.
    chapter_count: int | None = Field(default=None, ge=1, le=80)
    # 只补齐本卷已有章节区间内的缺号，不重新规划已有章节。
    fill_gaps: bool = False


class DraftRequest(WritingInput):
    target_characters: int = Field(default=2000, ge=300, le=6000)


class BatchDraftRequest(DraftRequest):
    chapter_ids: list[RowId] = Field(min_length=1, max_length=20)

    @field_validator("chapter_ids")
    @classmethod
    def unique_chapters(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("批量生成的章节不能重复")
        return values


class CoreCharacterRequest(WritingInput):
    # 主角配置：不传时用项目上的 protagonist_mode；传了会写回项目。
    protagonist_mode: Literal["dual", "single_male", "single_female", "ensemble"] | None = None
    protagonist_count: Literal[2] = 2
    important_count: Literal[0] = 0
    outline_id: RowId | None = None
    volume_id: RowId | None = None

    @model_validator(mode="after")
    def require_outline_for_volume(self):
        if self.volume_id is not None and self.outline_id is None:
            raise ValueError("指定分卷时必须选择所属大纲")
        return self


class WorldGenerateRequest(WritingInput):
    instruction: str = Field(default="", max_length=4000)


class SupportingCharacterRequest(WritingInput):
    supporting_count: int | None = Field(default=None, ge=0)
    volume_id: RowId | None = None
    reuse_character_ids: list[RowId] = Field(default_factory=list, max_length=20)
    # 本卷角色需求单（P2）：给定时严格按槽位生成，数量必须等于槽位展开后的总数。
    requirements: list[dict[str, object]] = Field(default_factory=list, max_length=8)
    faction_names: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_selection(self):
        if len(self.reuse_character_ids) != len(set(self.reuse_character_ids)):
            raise ValueError("复用角色不能重复")
        if self.reuse_character_ids and self.volume_id is None:
            raise ValueError("复用角色必须选择目标分卷")
        if self.supporting_count == 0 and not self.reuse_character_ids:
            raise ValueError("请选择要复用的配角，或让 AI 自动决定新增人数")
        return self


class CharacterProfileRequest(WritingInput):
    character_ids: list[RowId] = Field(min_length=1, max_length=20)

    @field_validator("character_ids")
    @classmethod
    def unique_characters(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("角色不能重复选择")
        return values


class ConsistencyRequest(WritingInput):
    # 不指定时按所选章节的分卷反查大纲；保留字段以兼容旧客户端与 MCP 工具。
    outline_id: RowId | None = None
    chapter_ids: list[RowId] = Field(min_length=1, max_length=20)

    @field_validator("chapter_ids")
    @classmethod
    def unique_chapters(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("所选章节不能重复")
        return values


class ConsistencySuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    suggestion: Detail
    # 采纳修复时使用的模型配置；编辑意见可省略。
    model: str | None = Field(default=None, max_length=40)
    # 正文/依据已变化时也按当前内容修复（前端二次确认后才下发）。
    allow_stale: bool = False
    # 世界观/项目/大纲等全局修复必须显式确认。
    confirm_global: bool = False


class ConsistencyRepairRequest(BaseModel):
    """批量采纳：按问题序号依次修复，使用各问题当前的修复意见。"""

    model_config = ConfigDict(extra="forbid")

    issue_indexes: list[int] = Field(min_length=1, max_length=50)
    model: str | None = Field(default=None, max_length=40)
    allow_stale: bool = False
    confirm_global: bool = False


class Generated(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class WorldTemplateDraft(Generated):
    target_word_count: int = Field(default=0, ge=0)
    core_concept: str = ""
    special_feature: str = ""
    genre: str = ""
    tone: str = ""
    era: str = ""
    main_regions: str = ""
    civilization_level: str = ""
    allowed: str = ""
    forbidden: str = ""
    power_core: str = ""
    use_conditions: str = ""
    costs: str = ""
    failure_consequences: str = ""
    countermeasures: str = ""


class WorldDraft(Generated):
    title: Title
    summary: Detail
    era: str = ""
    history: str = ""
    rules: str = ""
    cultures: str = ""
    template: WorldTemplateDraft


class BeatDraft(Generated):
    title: Title
    summary: Detail
    beat_type: str = Field(default="plot", min_length=1, max_length=80)
    foreshadowing: str = Field(default="", max_length=4000)
    phase: Literal["起始", "过渡", "高潮", "结尾"] = "过渡"
    target_words: int = Field(default=0, ge=0, le=10_000_000)
    next_volume_foreshadow: str = Field(default="", max_length=1000)
    # 规划简报里第几阶段；有 brief 时用于校验"每阶段至少一个节点"。
    stage_index: int | None = Field(default=None, ge=1, le=6)


class OutlineSuggestion(Generated):
    volume_theme: str = Field(min_length=1, max_length=500)
    plot_progression: str = Field(min_length=1, max_length=4000)
    rationale: str = Field(default="", max_length=1200)


class OutlineSuggestRequest(WritingInput):
    volume_number: int = Field(default=1, ge=1, le=1000)
    volume_theme: str = Field(default="", max_length=500)
    target_word_min: int = Field(default=0, ge=0, le=10_000_000)
    target_word_max: int = Field(default=0, ge=0, le=10_000_000)


class OutlineForeshadow(Generated):
    title: Title
    category: str = Field(default="other", max_length=32)
    level: Literal["short", "volume", "book"] = "volume"
    summary: Detail
    details: str = Field(default="", max_length=4000)
    payoff: str = Field(min_length=1, max_length=2000)
    scope: str = Field(min_length=1, max_length=1000)


class DirectionBasis(Generated):
    """候选方向的依据：来自哪一维度的哪个事实。"""

    dimension: str = Field(min_length=1, max_length=40)
    detail: str = Field(min_length=1, max_length=500)


class DirectionCandidate(Generated):
    id: str = Field(min_length=1, max_length=8)
    function: str = Field(min_length=1, max_length=60)
    headline: str = Field(min_length=1, max_length=300)
    main_conflict: str = Field(min_length=1, max_length=1000)
    opponent: str = Field(default="", max_length=300)
    key_events: list[str] = Field(default_factory=list, max_length=8)
    ending_hook: str = Field(default="", max_length=1000)
    basis: list[DirectionBasis] = Field(default_factory=list, max_length=8)
    risk: str = Field(default="", max_length=500)


class DirectionCandidates(Generated):
    digest: str = Field(default="", max_length=2000)
    candidates: list[DirectionCandidate] = Field(min_length=1, max_length=4)


class SkeletonStage(Generated):
    index: int = Field(ge=1, le=6)
    goal: str = Field(min_length=1, max_length=1000)
    obstacle: str = Field(min_length=1, max_length=1000)
    result: str = Field(min_length=1, max_length=1000)
    payoff: list[str] = Field(default_factory=list, max_length=8)
    hook: str = Field(default="", max_length=1000)


class SkeletonDraft(Generated):
    function: str = Field(min_length=1, max_length=60)
    theme: str = Field(min_length=1, max_length=500)
    opening_strategy: str = Field(default="", max_length=300)
    stages: list[SkeletonStage] = Field(min_length=1, max_length=6)
    ending_state: str = Field(default="", max_length=1000)


class CastSlot(Generated):
    """本卷需要的一个角色槽位：先要"1 个反派"，再交给角色生成补全。"""

    slot: str = Field(min_length=1, max_length=40)
    count: int = Field(default=1, ge=1, le=4)
    function: str = Field(min_length=1, max_length=300)
    faction: str = Field(default="", max_length=160)
    stages: list[int] = Field(default_factory=list, max_length=6)
    traits: list[str] = Field(default_factory=list, max_length=6)


class FactionNeed(Generated):
    """本卷需要补的势力：优先复用已有势力，新建最多 2 个。"""

    mode: Literal["reuse", "new"] = "new"
    name: str = Field(default="", max_length=160)
    faction_type: str = Field(default="", max_length=120)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    goal: str = Field(default="", max_length=500)
    relation: str = Field(default="", max_length=500)


class CastRequirements(Generated):
    characters: list[CastSlot] = Field(default_factory=list, max_length=8)
    factions: list[FactionNeed] = Field(default_factory=list, max_length=6)


class VolumeDraft(Generated):
    title: Title
    summary: Detail
    protagonist_goal: Detail
    main_conflict: Detail
    climax: Detail
    ending_hook: Detail
    beats: list[BeatDraft] = Field(min_length=1, max_length=10)
    foreshadows: list[OutlineForeshadow] = Field(default_factory=list, max_length=3)


class OutlineDraft(Generated):
    summary: Detail
    central_conflict: Detail
    themes: Detail
    volumes: list[VolumeDraft] = Field(min_length=1, max_length=5)


class ChapterPlanCast(Generated):
    character_id: RowId | None = None
    name: str = Field(default="", max_length=160)
    importance: Literal["protagonist", "important", "supporting", "passerby"] = "supporting"
    presence: Literal["present", "mentioned"] = "present"
    mention_type: Literal["speech", "memory", "record", "other"] = "other"
    action: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def has_identity(self):
        if self.character_id is None and not self.name.strip():
            raise ValueError("出场角色必须提供 character_id 或 name")
        return self


class ChapterSceneDialogue(Generated):
    speaker: str = Field(min_length=1, max_length=160)
    line: str = Field(min_length=1, max_length=300)


class ChapterPlanScene(Generated):
    name: str = Field(min_length=1, max_length=160)
    action: str = Field(default="", max_length=1000)
    dialogue: list[ChapterSceneDialogue] = Field(default_factory=list, max_length=3)
    scene_goal: str = Field(default="", max_length=600)
    opposing_force: str = Field(default="", max_length=600)
    information_gap: str = Field(default="", max_length=600)
    scene_turn: str = Field(default="", max_length=600)
    scene_exit: str = Field(default="", max_length=600)
    beats: list["ChapterSceneBeat"] = Field(default_factory=list, max_length=8)


class ChapterSceneBeat(Generated):
    beat_type: str = Field(default="", max_length=30)
    who: str = Field(default="", max_length=160)
    want: str = Field(default="", max_length=300)
    obstacle: str = Field(default="", max_length=300)
    action: str = Field(default="", max_length=400)
    reaction: str = Field(default="", max_length=400)
    information: str = Field(default="", max_length=400)
    emotion: str = Field(default="", max_length=120)
    result: str = Field(default="", max_length=300)


ChapterPlanScene.model_rebuild()


class ChapterPlan(Generated):
    title: Title
    theme: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=4000)
    cast: list[ChapterPlanCast] = Field(default_factory=list, max_length=30)
    scenes: list[ChapterPlanScene] = Field(default_factory=list, max_length=10)
    plot_beat_id: int | None = Field(default=None, ge=1)
    parent_node_id: str = Field(default="", max_length=80)
    arc_id: str = Field(default="", max_length=80)
    chapter_function: str = Field(default="", max_length=80)
    thread_ids: list[str] = Field(default_factory=list, max_length=20)
    # 规划阶段定下的开篇与钩子形态：写作照着写，符合度核对与体检按它检查。
    opening_type: str = Field(default="scene", max_length=32)
    hook_type: str = Field(default="unfinished", max_length=32)
    hook_strength: int = Field(default=3, ge=1, le=5)
    character_ids: list[RowId] = Field(default_factory=list, max_length=30)
    foreshadow_ids: list[RowId] = Field(default_factory=list, max_length=20)
    consume_foreshadow_ids: list[RowId] = Field(default_factory=list, max_length=20)
    new_foreshadows: list[OutlineForeshadow] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def disjoint_foreshadows(self):
        if set(self.foreshadow_ids) & set(self.consume_foreshadow_ids):
            raise ValueError("同一伏笔不能在同一章同时埋设和回收")
        return self


class ChapterPlanDraft(Generated):
    chapters: list[ChapterPlan] = Field(min_length=1, max_length=80)


class ChapterContractDraft(Generated):
    previous: str = Field(default="", max_length=2000)
    current: str = Field(default="", max_length=2000)
    next: str = Field(default="", max_length=2000)
    goal: str = Field(default="", max_length=2000)
    must_events: list[str] = Field(default_factory=list, max_length=10)
    forbidden_events: list[str] = Field(default_factory=list, max_length=10)
    reader_learns: list[str] = Field(default_factory=list, max_length=10)
    exit_state: str = Field(default="", max_length=2000)
    emotion_target: str = Field(default="", max_length=500)
    must_not_repeat: list[str] = Field(default_factory=list, max_length=10)


class CharacterChapterUpdate(Generated):
    character_id: RowId
    actions: str = Field(min_length=1, max_length=1600)
    current_state: str = Field(min_length=1, max_length=1600)
    relationships: str = Field(default="", max_length=1600)
    evidence: list[Annotated[str, Field(min_length=1, max_length=600)]] = Field(min_length=1, max_length=6)


class ChapterDraft(Generated):
    """Legacy combined draft payload retained for compatibility."""
    content: str = Field(min_length=100, max_length=30000)
    character_updates: list[CharacterChapterUpdate] = Field(max_length=40)


class ChapterFact(Generated):
    """本章首次出现、后续不能改口的硬事实。"""
    name: str = Field(min_length=1, max_length=200)
    category: Literal["number", "timeline", "item", "term", "promise", "other"] = "number"
    value: str = Field(min_length=1, max_length=500)


class FactConflict(Generated):
    """本章正文与已登记事实的矛盾；只记真的对不上的，不要推测。"""
    name: str = Field(min_length=1, max_length=200)
    fact_value: str = Field(default="", max_length=500)
    conflict: str = Field(min_length=1, max_length=600)


class ChapterSummaryDraft(Generated):
    """正文写完后的事后摘要：只记实际发生了什么，供下一章承接。"""
    summary: str = Field(min_length=100, max_length=2000)
    facts: list[ChapterFact] = Field(default_factory=list, max_length=8)
    # 与 context.facts 里已登记事实的矛盾；没有矛盾时返回空数组。
    fact_conflicts: list[FactConflict] = Field(default_factory=list, max_length=5)


class StyleBaselineDraft(Generated):
    """全书文风基准：指纹 + 两段正文范例 + 负面清单。"""
    fingerprint: str = Field(min_length=50, max_length=1200)
    opening_sample: str = Field(min_length=200, max_length=1600)
    tension_sample: str = Field(min_length=200, max_length=1600)
    negative_list: list[str] = Field(min_length=3, max_length=12)


class StyleCalibrationDraft(Generated):
    """第 1 章定稿后，从正文里摘出的校准段落。"""
    paragraphs: list[str] = Field(min_length=1, max_length=3)


class ChapterContentDraft(Generated):
    """A body-only draft; character progress is analyzed separately."""
    # Ignore the field emitted by older model prompts so existing stream
    # clients can be upgraded without mixing progress back into the body task.
    model_config = ConfigDict(extra="ignore")
    content: str = Field(min_length=100, max_length=30000)


class CharacterProgressAnalysis(Generated):
    character_updates: list[CharacterChapterUpdate] = Field(max_length=40)


class CharacterProgressEntry(CharacterChapterUpdate):
    id: RowId
    chapter_id: RowId
    chapter_number: Sequence
    title: str
    volume_id: RowId | None


class CharacterProgressPage(BaseModel):
    project_id: RowId
    items: list[CharacterProgressEntry]
    limit: int
    offset: int
    has_more: bool


class ReviewIssue(Generated):
    severity: Literal["minor", "major"]
    evidence: Detail
    suggestion: Detail


class ReviewScores(Generated):
    """八维自评，各 0—10 分；总分为八项之和（0—80）。"""
    opening: int = Field(ge=0, le=10)
    plot: int = Field(ge=0, le=10)
    character: int = Field(ge=0, le=10)
    dialogue: int = Field(ge=0, le=10)
    suspense: int = Field(ge=0, le=10)
    rhythm: int = Field(ge=0, le=10)
    showing: int = Field(ge=0, le=10)
    language: int = Field(ge=0, le=10)

    @property
    def total(self) -> int:
        return sum(self.model_dump().values())


class ReviewReport(Generated):
    verdict: Literal["ready", "revise"]
    summary: Detail
    issues: list[ReviewIssue] = Field(max_length=12)
    # 模型自评；允许缺省（旧调用/模型未给），缺失时不参与判定。
    scores: ReviewScores | None = None


class ChapterCheck(BaseModel):
    """确定性检查的结论，与模型给的建议分开呈现。"""
    code: str
    level: Literal["fix", "advise"]
    message: str


class ReviewReceipt(ReviewReport):
    # 机械检查（引号/字数/章末钩子），为空表示没有发现问题。
    checks: list[ChapterCheck] = Field(default_factory=list)


class ChapterContract(BaseModel):
    schema_version: int = 1
    chapter_id: RowId
    chapter_number: Sequence
    title: str = ""
    theme: str = ""
    previous: str = ""
    current: str = ""
    next: str = ""
    goal: str = ""
    must_events: list[str] = Field(default_factory=list, max_length=12)
    forbidden_events: list[str] = Field(default_factory=list, max_length=12)
    cast: list[dict] = Field(default_factory=list, max_length=40)
    planner_cast: list[dict] = Field(default_factory=list, max_length=40)
    foreshadows: list[dict] = Field(default_factory=list, max_length=30)
    entry_state: list[dict] = Field(default_factory=list, max_length=40)
    exit_state: str = ""
    must_not_repeat: list[str] = Field(default_factory=list, max_length=10)
    reader_learns: list[str] = Field(default_factory=list, max_length=12)
    emotion_target: str = ""
    word_range: dict = Field(default_factory=dict)
    hook: str = ""
    volume: dict | None = None
    previous_chapter: dict | None = None
    source: str = "derived_from_chapter_plan"
    confirmed: bool = False
    limitations: list[str] = Field(default_factory=list, max_length=12)
    manifest: dict = Field(default_factory=dict)


class ChapterConformanceIssue(Generated):
    severity: Literal["minor", "major"]
    category: Literal["missing_event", "extra_event", "forbidden_event", "state", "foreshadow", "goal", "other"]
    title: Title
    evidence: Detail
    suggestion: Detail


class ChapterConformanceReport(Generated):
    verdict: Literal["aligned", "partial", "off_track"]
    summary: Detail
    issues: list[ChapterConformanceIssue] = Field(default_factory=list, max_length=12)
    limitations: list[Detail] = Field(default_factory=list, max_length=8)


class CharacterVolumeProfile(Generated):
    volume_id: RowId
    plot_beat_ids: list[RowId] = Field(default_factory=list, max_length=30)
    actions: str = Field(min_length=1, max_length=900)
    outcome: str = Field(min_length=1, max_length=900)
    progress_relation: str = Field(min_length=1, max_length=900)


class CharacterRelationshipDraft(Generated):
    target_name: Annotated[str, Field(min_length=1, max_length=160)]
    relationship_type: Annotated[str, Field(min_length=1, max_length=100)]
    description: Detail


class CharacterFactionDraft(Generated):
    name: Annotated[str, Field(min_length=1, max_length=160)]
    faction_type: str = Field(default="", max_length=120)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    summary: Detail
    goal: str = ""
    leader: str = Field(default="", max_length=160)
    territory: str = Field(default="", max_length=300)
    strengths: str = ""
    weaknesses: str = ""
    relationships: str = ""


class FactionDraftList(Generated):
    """按本卷势力需求单生成的势力档案；只允许需求单里 mode=new 的势力。"""

    factions: list[CharacterFactionDraft] = Field(default_factory=list, max_length=6)


class CharacterRevision(Generated):
    summary: Detail
    personality: Detail
    background: Detail
    goal: Detail
    motivation: Detail
    weakness: Detail
    character_arc: Detail
    abilities: Detail
    # 重写时同步维护人物声音与外观（可留空表示不修改）
    age: str = Field(default="", max_length=40)
    appearance: str = Field(default="", max_length=1000)
    speech_style: str = Field(default="", max_length=600)
    arc_stage: str = Field(default="", max_length=40)


class CreationSuggestion(Generated):
    text: str = Field(min_length=1, max_length=5000)


class CharacterDraft(Generated):
    category: Literal["protagonist", "important", "supporting"]
    gender: Literal["男", "女"] | None = None
    name: Annotated[str, Field(min_length=1, max_length=160)]
    role: str = Field(min_length=1, max_length=70)
    summary: Detail
    personality: Detail
    background: Detail
    goal: Detail
    motivation: Detail
    weakness: Detail
    character_arc: Detail
    abilities: Detail
    # 人物声音与外观：写作与体检都用得到
    age: str = Field(default="", max_length=40)
    appearance: str = Field(default="", max_length=1000)
    speech_style: str = Field(default="", max_length=600)
    arc_stage: str = Field(default="", max_length=40)
    aliases: list[str] = Field(default_factory=list, max_length=6)
    faction_name: str = Field(default="", max_length=160)
    relationships: list[CharacterRelationshipDraft] = Field(default_factory=list, max_length=20)
    volume_profiles: list[CharacterVolumeProfile] = Field(default_factory=list, max_length=5)


class ReusedCharacterDraft(Generated):
    character_id: RowId
    scenes: Detail
    volume_profiles: list[CharacterVolumeProfile] = Field(default_factory=list, max_length=5)


class ExistingCharacterProfile(Generated):
    character_id: RowId
    volume_profiles: list[CharacterVolumeProfile] = Field(min_length=1, max_length=5)


class CharacterProfileList(Generated):
    profiles: list[ExistingCharacterProfile] = Field(min_length=1, max_length=20)


class CharacterTemplateDraft(Generated):
    """联网检索整理出的经典角色模板；只保留原型与功能，不复制原文。"""

    name: Annotated[str, Field(min_length=1, max_length=160)]
    source: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=40)
    # category 仅为旧客户端/旧数据兼容字段，新分类使用下面三个字段。
    category: str = Field(default="其他", max_length=20)
    role_position: str = Field(default="", max_length=20)
    role_functions: list[str] = Field(default_factory=list, max_length=8)
    lead_candidate: bool = False
    archetype: str = Field(default="", max_length=80)
    summary: Annotated[str, Field(min_length=1, max_length=2500)]
    traits: list[str] = Field(default_factory=list, max_length=8)
    motivation: str = Field(default="", max_length=2500)
    conflict: str = Field(default="", max_length=2500)
    arc: str = Field(default="", max_length=2500)
    appeal: str = Field(default="", max_length=2500)
    charm: str = Field(default="", max_length=2500)
    skills: str = Field(default="", max_length=2500)
    factions: list[str] = Field(default_factory=list, max_length=8)
    tags: list[str] = Field(default_factory=list, max_length=8)
    source_url: str = Field(default="", max_length=500)
    analysis: str = Field(default="", max_length=2500)


class CharacterTemplateList(Generated):
    templates: list[CharacterTemplateDraft] = Field(default_factory=list, max_length=8)


class CharacterTemplateChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=3000)


class CharacterTemplateChatRequest(WritingInput):
    character: str = Field(min_length=1, max_length=80)
    work: str = Field(default="", max_length=120)
    genre: str = Field(default="", max_length=40)
    messages: list[CharacterTemplateChatMessage] = Field(min_length=1, max_length=24)
    template: CharacterTemplateDraft | None = None


class CharacterTemplateChatReply(Generated):
    reply: str = Field(min_length=1, max_length=1500)
    template: CharacterTemplateDraft | None = None


class CharacterDraftList(Generated):
    characters: list[CharacterDraft] = Field(default_factory=list)
    new_factions: list[CharacterFactionDraft] = Field(default_factory=list, max_length=12)
    reused_characters: list[ReusedCharacterDraft] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def require_cast(self):
        if not self.characters and not self.reused_characters:
            raise ValueError("角色和复用戏份不能同时为空")
        return self


class ChapterEvidence(Generated):
    chapter_id: RowId
    quote: str = Field(min_length=1, max_length=1000)


class ConsistencyBasis(Generated):
    kind: Literal["project", "outline", "volume", "plot_beat", "character", "character_relationship",
                  "volume_character", "world", "region", "power_system", "power_rank",
                  "cheat_system", "faction", "chapter", "foreshadow"]
    record_id: RowId
    field: str = Field(min_length=1, max_length=80)
    quote: str = Field(min_length=1, max_length=1000)


class ConsistencyIssue(Generated):
    severity: Literal["minor", "major"]
    category: Literal["plot", "character", "world", "continuity"]
    title: Title
    evidence: list[ChapterEvidence] = Field(min_length=1, max_length=5)
    basis: ConsistencyBasis
    explanation: Detail
    suggestion: Detail


class ConsistencyChunkFact(Generated):
    chapter_id: RowId
    chapter_number: Sequence
    summary: Detail
    characters: list[Annotated[str, Field(max_length=160)]] = Field(default_factory=list, max_length=20)
    plot_events: list[Annotated[str, Field(max_length=400)]] = Field(default_factory=list, max_length=12)
    foreshadows: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=12)


class ConsistencyChunkReport(Generated):
    chunk_id: str = Field(min_length=1, max_length=40)
    chapter_ids: list[RowId] = Field(min_length=1, max_length=10)
    facts: list[ConsistencyChunkFact] = Field(default_factory=list, max_length=10)
    issues: list[ConsistencyIssue] = Field(default_factory=list, max_length=10)
    limitations: list[Detail] = Field(default_factory=list, max_length=8)


class ConsistencyReport(Generated):
    verdict: Literal["consistent", "drifted", "insufficient"]
    summary: Detail
    # Book-level reports must not silently lose issues beyond the old 30 cap.
    issues: list[ConsistencyIssue] = Field(default_factory=list, max_length=600)
    limitations: list[Detail] = Field(default_factory=list, max_length=12)


class ConsistencyReference(BaseModel):
    kind: str
    record_id: RowId
    label: str


class ConsistencyReceipt(ConsistencyReport):
    project_id: RowId
    outline_id: RowId
    outline_version: Sequence
    checked_at: str
    chapters: list["ChapterPlanEntry"]
    references: list[ConsistencyReference]
    reference_materials: list[ConsistencyReference] = Field(default_factory=list)
    limitations: list[Detail] = Field(max_length=20)
    job_id: str | None = None
    chapter_fingerprints: dict[str, str] = Field(default_factory=dict)
    entity_auto_approved: int = 0
    entity_pending: int = 0
    auto_scope: Literal["full", "incremental", "book"] | None = None
    audited_chapter_ids: list[RowId] = Field(default_factory=list)
    baseline_job_id: str | None = None
    chapter_entities: dict[str, list[str]] = Field(default_factory=dict)
    audit_mode: Literal["book", "final"] | None = None
    audit_passes: int = 1


class EntityEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    chapter_id: RowId
    quote: str = Field(min_length=2, max_length=1000)


class NewCharacterCandidate(Generated):
    name: str = Field(min_length=1, max_length=160)
    role: str = Field(default="新登场角色", max_length=80)
    summary: str = Field(default="", max_length=2000)
    personality: str = Field(default="", max_length=2000)
    background: str = Field(default="", max_length=2000)
    goal: str = Field(default="", max_length=2000)
    motivation: str = Field(default="", max_length=2000)
    weakness: str = Field(default="", max_length=2000)
    character_arc: str = Field(default="", max_length=2000)
    abilities: str = Field(default="", max_length=2000)
    faction_name: str = Field(default="", max_length=160)
    evidence: list[EntityEvidence] = Field(min_length=1, max_length=5)


class NewFactionCandidate(Generated):
    name: str = Field(min_length=1, max_length=160)
    faction_type: str = Field(default="", max_length=120)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    summary: str = Field(default="", max_length=2000)
    goal: str = Field(default="", max_length=2000)
    leader: str = Field(default="", max_length=160)
    territory: str = Field(default="", max_length=300)
    strengths: str = Field(default="", max_length=2000)
    weaknesses: str = Field(default="", max_length=2000)
    relationships: str = Field(default="", max_length=2000)
    evidence: list[EntityEvidence] = Field(min_length=1, max_length=5)


class EntityDiscoveryReport(Generated):
    characters: list[NewCharacterCandidate] = Field(default_factory=list, max_length=20)
    factions: list[NewFactionCandidate] = Field(default_factory=list, max_length=20)
    misc_notes: list["MiscNoteCandidate"] = Field(default_factory=list, max_length=30)


ForeshadowCategory = Literal["identity", "treasure", "event", "relationship", "ability",
                             "world", "prophecy", "debt", "location", "other"]
MiscNoteType = Literal["event", "item", "beast", "passerby", "technique", "location", "custom"]


class ForeshadowCandidate(Generated):
    title: str = Field(min_length=1, max_length=200)
    category: ForeshadowCategory = "other"
    level: Literal["short", "volume", "book"] = "volume"
    summary: str = Field(default="", max_length=4000)
    details: str = Field(default="", max_length=20000)
    evidence: list[EntityEvidence] = Field(min_length=1, max_length=5)


class MiscNoteCandidate(Generated):
    note_type: MiscNoteType = "event"
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=4000)
    details: str = Field(default="", max_length=20000)
    evidence: list[EntityEvidence] = Field(min_length=1, max_length=5)


class MergedMiscNote(Generated):
    note_type: MiscNoteType = "event"
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=4000)
    details: str = Field(default="", max_length=20000)


class VolumeMiscMerge(Generated):
    notes: list[MergedMiscNote] = Field(default_factory=list, max_length=80)


class ForeshadowCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    category: ForeshadowCategory = "other"
    level: Literal["short", "volume", "book"] | None = None
    target_volume_id: int | None = Field(default=None, ge=1)
    summary: str = Field(default="", max_length=4000)
    details: str = Field(default="", max_length=20000)


class MiscNoteCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    note_type: MiscNoteType = "event"
    scope: Literal["volume", "global"] = "global"
    volume_id: int | None = Field(default=None, ge=1)
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=4000)
    details: str = Field(default="", max_length=20000)


class MiscNoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_type: MiscNoteType | None = None
    scope: Literal["volume", "global"] | None = None
    volume_id: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=4000)
    details: str | None = Field(default=None, max_length=20000)
    manual_override: bool | None = None


EntityDiscoveryReport.model_rebuild()


class BookPlanRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    end_condition: str = Field(default="", max_length=4000)
    required_end_phrases: list[str] = Field(default_factory=list, max_length=50)
    forbidden_end_phrases: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("required_end_phrases", "forbidden_end_phrases")
    @classmethod
    def clean_phrases(cls, values):
        return list(dict.fromkeys(value.strip() for value in values if value.strip()))[:50]


class BookPlanReceipt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    version_no: int
    end_condition: str
    required_end_phrases: list[str]
    forbidden_end_phrases: list[str]
    created_at: datetime
    updated_at: datetime


class ExistingEntityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    existing_id: RowId
    model: str | None = Field(default=None, max_length=40)


DEFAULT_TREND_INSTRUCTION = ("优先参考各小说网站最新热门榜单中的作品类型、题材设定和读者偏好，"
                            "提炼原创网文选题，不直接改编真实人物或事件；避开政治、时政、外交、军事、选举和政策争议。")


class TrendBook(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=500)
    source: str | None = Field(default=None, max_length=80)


class TrendRequest(WritingInput):
    """热点选题分析：可手动提供热点，也可使用服务端抓取的列表。"""

    topics: list[Annotated[str, Field(min_length=2, max_length=200)]] = Field(default_factory=list, max_length=40)
    # 手动粘贴的选题要求（不是热点标题时），先理解要求再从热点中挑选相关条目。
    brief: str = Field(default="", max_length=1000)
    genre_preference: str = Field(default="都市、玄幻、言情、悬疑等网文类型", max_length=40)
    audience: str = Field(default="关注热门网络小说的读者", max_length=40)
    sources: list[Annotated[str, Field(min_length=1, max_length=80)]] | None = Field(default=None, max_length=20)
    books: list[TrendBook] = Field(default_factory=list, max_length=40)
    instruction: str = Field(default=DEFAULT_TREND_INSTRUCTION, max_length=2000)
    idea_count: int = Field(default=4, ge=2, le=5)


class TrendIdea(Generated):
    # 热点推荐由模型自由发挥：字段先全部收下，再由业务层丢弃缺字段的半成品，
    # 避免一条不完整的方案让整份结果作废。
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    genre: str = Field(default="", max_length=40)
    setting: str = Field(default="", max_length=300)
    power_system: str = Field(default="", max_length=400)
    cheat: str = Field(default="", max_length=240)
    protagonist: str = Field(default="", max_length=400)
    goal: str = Field(default="", max_length=240)
    tone: str = Field(default="", max_length=60)
    length: str = Field(default="", max_length=80)
    title: str = Field(default="", max_length=80)
    premise: str = Field(default="", max_length=600)
    core_conflict: str = Field(default="", max_length=600)
    # 热梗/可讨论点：为什么有人愿意转发、站队或玩梗。
    discussion_hook: str = Field(default="", max_length=400)
    selling_points: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(default_factory=list, max_length=5)
    reference_topics: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=5)
    risks: str = Field(default="", max_length=400)

    @field_validator("selling_points", "reference_topics", mode="before")
    @classmethod
    def wrap_single_value(cls, value):
        """模型偶尔把列表写成一段文字；按行拆分后仍可使用。"""
        if isinstance(value, str):
            parts = [part.strip() for part in re.split(r"[\n;；]+", value) if part.strip()]
            return parts or [value.strip()]
        return value

    @field_validator("risks", mode="before")
    @classmethod
    def empty_risks(cls, value):
        return "" if value is None else value


class TrendReport(Generated):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    overview: str = Field(min_length=1, max_length=800)
    # 对手动选题要求（brief）的解读；没有 brief 时为空。
    requirement_summary: str = Field(default="", max_length=400)
    ideas: list[TrendIdea] = Field(min_length=2, max_length=6)

    @model_validator(mode="before")
    @classmethod
    def accept_common_shapes(cls, value):
        """兼容模型只返回方案数组、或漏写总览的常见写法。"""
        fallback = "以下方案根据本次热点提炼，可按需调整。"
        if isinstance(value, list):
            return {"overview": fallback, "ideas": value}
        if isinstance(value, dict):
            data = dict(value)
            if "ideas" not in data:
                for key in ("recommendations", "results", "plans"):
                    if isinstance(data.get(key), list):
                        data["ideas"] = data[key]
                        break
            data.setdefault("overview", fallback)
            return data
        return value


class TrendReceipt(TrendReport):
    generated_at: str
    topics: list[str]
    sources: list[str] = Field(default_factory=list)
    record_id: int | None = None


AnalysisDimensionName = Literal["character", "profession", "world", "plot", "prose"]


class SettingExpansionReport(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    core_concept: str = Field(min_length=1, max_length=4000)
    world_overview: str = Field(min_length=1, max_length=5000)
    power_system: str = Field(min_length=1, max_length=5000)
    profession_system: str = Field(default="", max_length=4000)
    society: str = Field(default="", max_length=4000)
    factions: str = Field(default="", max_length=4000)
    story_hooks: list[str] = Field(default_factory=list, max_length=12)
    preserved_elements: list[str] = Field(default_factory=list, max_length=20)
    additions: list[str] = Field(default_factory=list, max_length=20)
    open_questions: list[str] = Field(default_factory=list, max_length=12)


class SettingExpansionReceipt(SettingExpansionReport):
    file_names: list[str] = Field(default_factory=list)
    generated_at: str
    record_id: int | None = None


class OutlineReceipt(BaseModel):
    project_id: RowId
    outline_id: RowId
    version_no: Sequence
    volume_ids: list[RowId]
    plot_beat_count: int
    foreshadow_count: int = 0
    # 规划简报的对照结果：阶段覆盖、必含事件、违禁项；没有简报时为 None。
    brief_check: dict[str, object] | None = None


class ChapterPlanEntry(BaseModel):
    chapter_id: RowId
    chapter_number: Sequence
    title: str


class ChapterPlanReceipt(BaseModel):
    project_id: RowId
    volume_id: RowId
    chapters: list[ChapterPlanEntry]
    foreshadow_count: int = 0
    # 逐章规划时未通过校验、已跳过的章节数；为空表示整卷一次规划成功。
    failed_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class DraftReceipt(BaseModel):
    chapter_id: RowId
    status: Literal["draft"] = "draft"
    word_count: int
    # 字数未落在分卷预算折算出的区间时给出的提示；为空表示无需处理。
    warning: str = ""


class CharacterProgressReceipt(BaseModel):
    chapter_id: RowId
    updated_count: int
    skipped_count: int = 0
    warning: str = ""


class BatchDraftChapterReceipt(BaseModel):
    chapter_id: RowId
    chapter_number: Sequence
    title: str
    word_count: int
    progress_count: int


class BatchDraftReceipt(BaseModel):
    project_id: RowId
    completed_count: int
    chapters: list[BatchDraftChapterReceipt]
    warning: str = ""
    # 批量生成中失败、已跳过的章节数；为空表示所选章节全部成功。
    failed_count: int = 0


class CharacterReceipt(BaseModel):
    project_id: RowId
    outline_id: RowId | None = None
    character_ids: list[RowId]
    counts: dict[str, int]
    volume_id: RowId | None = None
    reused_character_ids: list[RowId] = Field(default_factory=list)
    profile_character_ids: list[RowId] = Field(default_factory=list)

class HealthFindingRef(BaseModel):
    """前端提交的一条体检结论：按章号定位，交给修复角色处理。"""

    kind: str = Field(min_length=1, max_length=40)
    level: Literal["fix", "advise", "note"] = "advise"
    chapter: int | None = Field(default=None, ge=0, le=2**32 - 1)
    chapter_id: RowId | None = None
    detail: str = Field(min_length=1, max_length=600)


class HealthFixRequest(WritingInput):
    items: list[HealthFindingRef] = Field(min_length=1, max_length=20)


class HealthFixDraft(Generated):
    """按体检结论修复后的整章正文 + 本次改了什么。"""

    content: str = Field(min_length=100, max_length=30000)
    notes: list[str] = Field(default_factory=list, max_length=10)

class HumanizeChange(Generated):
    """一处改动的对照：原句、改后、原因。"""

    kind: str = Field(min_length=1, max_length=40)
    before: str = Field(min_length=1, max_length=240)
    after: str = Field(min_length=1, max_length=240)
    reason: str = Field(default="", max_length=200)


class HumanizeDraft(Generated):
    """去 AI 味后的整章正文 + 主要改动。"""

    content: str = Field(min_length=100, max_length=30000)
    changes: list[HumanizeChange] = Field(default_factory=list, max_length=12)
    summary: str = Field(default="", max_length=500)


class BatchHumanizeRequest(WritingInput):
    """批量消痕：一次处理多章（每章单独调用模型，单章失败不影响其他章）。"""

    chapter_ids: list[RowId] = Field(min_length=1, max_length=20)
    strength: Literal["light", "standard"] = "standard"

class HumanizeRequest(WritingInput):
    strength: Literal["light", "standard"] = "standard"


class CreationWorldSeed(BaseModel):
    """创作工作台的世界观种子：只放最小可用规则，不写势力、人物和剧情。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    core_concept: str = Field(min_length=2, max_length=400)
    era: str = Field(min_length=2, max_length=300)
    tone: str = Field(min_length=1, max_length=200)
    rules: list[Annotated[str, Field(min_length=2, max_length=600)]] = Field(min_length=3, max_length=6)
    power_system: str = Field(default="", max_length=1200)
    constraints: list[Annotated[str, Field(min_length=2, max_length=400)]] = Field(default_factory=list, max_length=5)
    taboo: str = Field(default="", max_length=600)
    hook: str = Field(min_length=2, max_length=600)
    summary: str = Field(min_length=10, max_length=1000)


class CreationWorldSeedList(Generated):
    seeds: list[CreationWorldSeed] = Field(min_length=3, max_length=3)


class CreationStageSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    summary: str = Field(default="", max_length=4000)
    key_points: list[str] = Field(default_factory=list, max_length=20)


class CreationStageConstructs(BaseModel):
    """新建小说五阶段确认后带进创作工作台的构造与设置。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    world: CreationStageSummary | None = None
    faction: CreationStageSummary | None = None
    character: CreationStageSummary | None = None
    plot: CreationStageSummary | None = None
    outline_mode: Literal["guided", "free", "strict"] = "guided"
    outline_notes: str = Field(default="", max_length=5000)
    perspective: Literal["first", "third"] = "third"
    audience: Literal["male", "female", "neutral"] = "neutral"
    character_mode: Literal["auto", "single", "dual", "ensemble"] = "auto"
    plot_skeleton: dict[str, object] | None = None
    factions: list[dict[str, object]] = Field(default_factory=list, max_length=12)
    characters: list[dict[str, object]] = Field(default_factory=list, max_length=30)
    lifecycle_plan: dict[str, object] | None = None


class CreationPlanReceipt(BaseModel):
    id: int
    project_id: int
    stage: str
    total_word_count: int = 0
    volume_ratio: str = ""
    world_seed: CreationWorldSeed | None = None
    seed_draft: dict[str, object] | None = None
    stage_constructs: CreationStageConstructs | None = None
    template_refs: dict[str, object] | None = None
    allocation: dict[str, object] | None = None
    created_at: str
    updated_at: str


class CreationEntityReceipt(BaseModel):
    id: int
    plan_id: int
    kind: str
    name: str
    draft: dict[str, object] = Field(default_factory=dict)
    version: int = 1
    locked: bool = False
    finalized_id: int | None = None
    sort_order: int = 0
    updated_at: str


class CreationRelation(Generated):
    target: str = Field(min_length=1, max_length=80)
    relation: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=300)


class CreationFactionDraft(Generated):
    """势力草稿：目标、部分历史与可被剧情利用的矛盾。"""

    name: str = Field(min_length=1, max_length=80)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    goal: str = Field(min_length=2, max_length=600)
    structure: str = Field(default="", max_length=3000)
    history: str = Field(min_length=30, max_length=2000)
    resources: str = Field(default="", max_length=800)
    internal_conflicts: str = Field(default="", max_length=600)
    current_pressure: str = Field(default="", max_length=400)
    relations: list[CreationRelation] = Field(default_factory=list, max_length=5)
    hooks: list[Annotated[str, Field(min_length=2, max_length=300)]] = Field(default_factory=list, max_length=4)


class CreationFactionDraftList(Generated):
    factions: list[CreationFactionDraft] = Field(min_length=3, max_length=6)


class CreationCharacterDraft(Generated):
    """角色自传草稿：只写会进剧情的部分，不写完整履历。"""

    name: str = Field(min_length=1, max_length=80)
    is_protagonist: bool = False
    debut_volume: int = Field(default=1, ge=1, le=20)
    setup_volume: int = Field(default=0, ge=0, le=20)
    appearance_plan: str = Field(default="", max_length=800)
    foreshadow_plan: str = Field(default="", max_length=800)
    role: str = Field(min_length=1, max_length=80)
    gender: str = Field(default="", max_length=20)
    age: str = Field(default="", max_length=40)
    faction: str = Field(default="", max_length=80)
    motivation: str = Field(min_length=2, max_length=600)
    conflict: str = Field(min_length=2, max_length=600)
    arc: str = Field(default="", max_length=800)
    secret: str = Field(default="", max_length=600)
    appearance: str = Field(default="", max_length=600)
    speech_style: str = Field(default="", max_length=600)
    autobiography: str = Field(min_length=600, max_length=2500)
    relations: list[CreationRelation] = Field(default_factory=list, max_length=5)
    hooks: list[Annotated[str, Field(min_length=2, max_length=300)]] = Field(default_factory=list, max_length=4)


class CreationCharacterDraftList(Generated):
    characters: list[CreationCharacterDraft] = Field(min_length=3, max_length=8)


class CreationEntityUpdate(BaseModel):
    """手动保存实体草稿；具体字段由服务端按 kind 校验。"""

    draft: dict[str, object]


class CreationEntityLock(BaseModel):
    locked: bool


class CreationEntityVersionReceipt(BaseModel):
    version: int
    draft: dict[str, object] = Field(default_factory=dict)
    source: str = "manual"
    created_at: str


class CreationMessageReceipt(BaseModel):
    id: int
    entity_id: int
    role: str
    content: str
    created_at: str


class CreationMessageRequest(WritingInput):
    message: str = Field(min_length=1, max_length=4000)


class StageConstruction(Generated):
    """确认对话后落下的阶段构造：只保留可执行结论，不再提问。"""

    summary: str = Field(min_length=20, max_length=4000)
    key_points: list[str] = Field(default_factory=list, max_length=8)


class CreationDiscussionReply(Generated):
    reply: str = Field(min_length=1, max_length=3000)
    questions: list[Annotated[str, Field(min_length=2, max_length=300)]] = Field(default_factory=list, max_length=3)
    draft: dict[str, object] | None = None


class CreationRosterCharacter(Generated):
    """角色生成阶段：系统只采用一位主角，其余角色直接进入大纲成为配角。"""

    name: str = Field(min_length=1, max_length=80)
    is_protagonist: bool = False
    role: str = Field(default="", max_length=120)
    template_source: str = Field(default="", max_length=160)
    template_category: str = Field(default="", max_length=20)
    template_role_position: str = Field(default="", max_length=20)
    template_functions: list[str] = Field(default_factory=list, max_length=8)
    can_be_protagonist: bool = False
    identity: str = Field(default="", max_length=500)
    motivation: str = Field(default="", max_length=500)
    conflict: str = Field(default="", max_length=500)
    arc: str = Field(default="", max_length=500)
    traits: list[str] = Field(default_factory=list, max_length=8)
    faction: str = Field(default="", max_length=80)


class CreationRosterFaction(Generated):
    name: str = Field(min_length=1, max_length=80)
    template_source: str = Field(default="", max_length=160)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    power_rank: str = Field(default="", max_length=80)
    base_power: str = Field(default="", max_length=800)
    special_power: str = Field(default="", max_length=800)
    special_limit: str = Field(default="", max_length=800)
    goal: str = Field(default="", max_length=500)
    structure: str = Field(default="", max_length=3000)
    resources: str = Field(default="", max_length=500)
    conflict: str = Field(default="", max_length=500)
    relation: str = Field(default="", max_length=500)


class CreationCharacterRoster(Generated):
    characters: list[CreationRosterCharacter] = Field(min_length=1, max_length=30)
    factions: list[CreationRosterFaction] = Field(default_factory=list, max_length=12)
    summary: str = Field(default="", max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=10)


class CreationFactionRoster(Generated):
    """关键势力构造阶段：只生成势力，供后续角色构造引用。"""

    factions: list[CreationRosterFaction] = Field(min_length=1, max_length=12)
    summary: str = Field(default="", max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=10)


class CreationCharacterOnlyRoster(Generated):
    """关键角色构造阶段：只生成角色，势力必须来自已构造的关键势力。"""

    characters: list[CreationRosterCharacter] = Field(min_length=1, max_length=30)
    summary: str = Field(default="", max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=10)


class CreationFactionAuditEvidence(Generated):
    source: str = Field(min_length=1, max_length=80)
    field: str = Field(min_length=1, max_length=80)
    quote: str = Field(min_length=1, max_length=1000)


class CreationFactionAuditFinding(Generated):
    category: Literal["basic_power", "special_power", "alignment_behavior"]
    severity: Literal["fix", "advise"]
    title: str = Field(min_length=2, max_length=200)
    detail: str = Field(min_length=2, max_length=1500)
    factions: list[str] = Field(default_factory=list, max_length=12)
    evidence: list[CreationFactionAuditEvidence] = Field(min_length=1, max_length=6)
    suggestion: str = Field(default="", max_length=1000)


class CreationFactionAudit(Generated):
    summary: str = Field(min_length=2, max_length=2000)
    findings: list[CreationFactionAuditFinding] = Field(default_factory=list, max_length=40)


class CreationFactionAuditReceipt(Generated):
    verdict: Literal["pass", "needs_revision"]
    summary: str
    findings: list[CreationFactionAuditFinding] = Field(default_factory=list, max_length=60)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    factions_hash: str = ""


class CreationFlowCharacterPath(Generated):
    name: str = Field(min_length=1, max_length=80)
    presence: Literal["全程", "阶段", "过客"] = "阶段"
    volumes: list[str] = Field(default_factory=list, max_length=8)
    note: str = Field(default="", max_length=400)


class StoryPromise(Generated):
    """L0 读者承诺：这本书持续卖什么、核心悬念是什么。"""

    type: Literal["升级", "复仇", "打脸", "探案", "恋爱", "权谋", "生存", "解谜", "事业", "群像"] = "升级"
    text: str = Field(default="", max_length=800)
    core_question: str = Field(default="", max_length=800)
    payoff_rhythm: str = Field(default="", max_length=800)


class StoryThread(Generated):
    """贯穿多个剧情节点的线程；节点/章节通过 thread_ids 引用。"""

    id: str = Field(default="", max_length=80)
    type: Literal["主线", "成长", "关系", "感情", "势力", "悬疑", "伏笔", "日常"] = "主线"
    name: str = Field(min_length=1, max_length=120)
    goal: str = Field(default="", max_length=800)
    start_node: str = Field(default="", max_length=120)
    active_nodes: list[str] = Field(default_factory=list, max_length=80)
    current_state: str = Field(default="", max_length=800)
    payoff_node: str = Field(default="", max_length=120)


class StoryArc(Generated):
    """卷/阶段内的篇章单元；node_ids 指向同层或下层剧情节点。"""

    id: str = Field(default="", max_length=80)
    title: str = Field(min_length=1, max_length=120)
    goal: str = Field(default="", max_length=800)
    entry_state: str = Field(default="", max_length=800)
    exit_state: str = Field(default="", max_length=800)
    main_obstacle: str = Field(default="", max_length=800)
    escalation: str = Field(default="", max_length=800)
    turning_point: str = Field(default="", max_length=800)
    reward: str = Field(default="", max_length=800)
    cost: str = Field(default="", max_length=800)
    thread_ids: list[str] = Field(default_factory=list, max_length=20)
    node_ids: list[str] = Field(default_factory=list, max_length=40)


class CreationFlowNode(Generated):
    id: str = Field(default="", max_length=80)
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=1200)
    phase: str = Field(default="", max_length=40)
    node_type: Literal["小剧情", "大剧情", "转折切换"] = "小剧情"
    characters: list[str] = Field(default_factory=list, max_length=20)
    factions: list[str] = Field(default_factory=list, max_length=12)
    cause: str = Field(default="", max_length=600)
    effect: str = Field(default="", max_length=600)
    foreshadowing: str = Field(default="", max_length=600)
    children: list["CreationFlowNode"] = Field(default_factory=list, max_length=10)
    node_level: Literal["全书", "卷", "篇章", "节点", "支线", "章节"] = "节点"
    node_function: str = Field(default="", max_length=80)
    arc_id: str = Field(default="", max_length=80)
    importance: Literal["小", "大", "转折"] = "小"
    goal: str = Field(default="", max_length=800)
    obstacle: str = Field(default="", max_length=800)
    cost: str = Field(default="", max_length=800)
    turn: str = Field(default="", max_length=800)
    result: str = Field(default="", max_length=800)
    information_change: str = Field(default="", max_length=800)
    relationship_change: str = Field(default="", max_length=800)
    foreshadow_plant: str = Field(default="", max_length=800)
    foreshadow_payoff: str = Field(default="", max_length=800)
    chapter_span: str = Field(default="", max_length=80)
    thread_ids: list[str] = Field(default_factory=list, max_length=20)
    next_hook: str = Field(default="", max_length=600)
    arcs: list[StoryArc] = Field(default_factory=list, max_length=6)


class CreationOutlineFlow(Generated):
    start: CreationFlowNode
    end: CreationFlowNode
    volumes: list[CreationFlowNode] = Field(default_factory=list, max_length=8)
    paths: list[CreationFlowCharacterPath] = Field(default_factory=list, max_length=30)
    summary: str = Field(default="", max_length=2500)
    key_points: list[str] = Field(default_factory=list, max_length=10)
    story_threads: list[StoryThread] = Field(default_factory=list, max_length=20)


class CreationOutlineAuditEvidence(Generated):
    source: str = Field(min_length=1, max_length=120)
    field: str = Field(min_length=1, max_length=80)
    quote: str = Field(min_length=1, max_length=1000)


class CreationOutlineAuditFinding(Generated):
    category: Literal["opening_hook", "golden_finger", "character_function",
                      "faction_antagonist", "escalation_route", "ending", "name_swap", "world_fusion"]
    severity: Literal["fix", "advise"]
    title: str = Field(min_length=2, max_length=200)
    detail: str = Field(min_length=2, max_length=1500)
    template_refs: list[str] = Field(default_factory=list, max_length=12)
    node_titles: list[str] = Field(default_factory=list, max_length=12)
    evidence: list[CreationOutlineAuditEvidence] = Field(min_length=1, max_length=8)
    suggestion: str = Field(default="", max_length=1000)


class CreationOutlineAudit(Generated):
    summary: str = Field(min_length=2, max_length=2000)
    findings: list[CreationOutlineAuditFinding] = Field(default_factory=list, max_length=40)


class CreationOutlineAuditReceipt(Generated):
    verdict: Literal["pass", "needs_revision"]
    summary: str
    findings: list[CreationOutlineAuditFinding] = Field(default_factory=list, max_length=60)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    outline_hash: str = ""


class CreationPlotSkeletonNode(Generated):
    """宏观三阶段剧情骨架中的一个节点。"""

    id: str = Field(default="", max_length=80)
    size: Literal["小", "大"] = "小"
    importance: Literal["小", "大", "转折"] = "小"
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=1200)
    goal: str = Field(min_length=2, max_length=800)
    obstacle: str = Field(min_length=2, max_length=800)
    cost: str = Field(min_length=2, max_length=800)
    relationship_change: str = Field(min_length=2, max_length=800)
    foreshadowing: str = Field(min_length=2, max_length=800)
    characters: list[str] = Field(default_factory=list, max_length=20)
    factions: list[str] = Field(default_factory=list, max_length=12)
    node_level: Literal["全书", "卷", "篇章", "节点", "支线"] = "节点"
    node_function: str = Field(default="", max_length=80)
    arc_id: str = Field(default="", max_length=80)
    turn: str = Field(default="", max_length=800)
    result: str = Field(default="", max_length=800)
    information_change: str = Field(default="", max_length=800)
    foreshadow_plant: str = Field(default="", max_length=800)
    foreshadow_payoff: str = Field(default="", max_length=800)
    chapter_span: str = Field(default="", max_length=80)
    thread_ids: list[str] = Field(default_factory=list, max_length=20)
    next_hook: str = Field(default="", max_length=600)


class CreationPlotSkeletonPhase(Generated):
    phase: Literal["前期", "中期", "后期"]
    goal: str = Field(min_length=2, max_length=1000)
    nodes: list[CreationPlotSkeletonNode] = Field(min_length=2, max_length=8)
    arcs: list[StoryArc] = Field(default_factory=list, max_length=4)


class CreationPlotSkeletonEnding(Generated):
    final_battle: str = Field(min_length=2, max_length=1000)
    result: str = Field(min_length=2, max_length=1000)
    foreshadowing_resolution: str = Field(min_length=2, max_length=1000)
    new_balance: str = Field(min_length=2, max_length=1000)
    hook: str = Field(default="", max_length=600)


class CreationPlotSkeleton(Generated):
    phases: list[CreationPlotSkeletonPhase] = Field(min_length=3, max_length=3)
    ending: CreationPlotSkeletonEnding
    summary: str = Field(default="", max_length=2500)
    key_points: list[str] = Field(default_factory=list, max_length=10)
    story_threads: list[StoryThread] = Field(default_factory=list, max_length=20)
    promise: StoryPromise | None = None


class CreationPlotSkeletonAuditFinding(Generated):
    category: Literal["phase_structure", "node_content", "character_line", "foreshadowing",
                      "faction_antagonist", "ending", "template_originality", "world_fusion"] = "phase_structure"
    severity: Literal["fix", "advise"] = "advise"
    title: str = Field(min_length=2, max_length=200)
    detail: str = Field(min_length=2, max_length=1500)
    phase: Literal["前期", "中期", "后期", "整体"] = "整体"
    node_titles: list[str] = Field(default_factory=list, max_length=12)
    suggestion: str = Field(default="", max_length=1000)


class CreationPlotSkeletonAudit(Generated):
    summary: str = Field(min_length=2, max_length=2000)
    findings: list[CreationPlotSkeletonAuditFinding] = Field(default_factory=list, max_length=40)


class CreationPlotSkeletonAuditReceipt(Generated):
    verdict: Literal["pass", "needs_revision"]
    summary: str
    findings: list[CreationPlotSkeletonAuditFinding] = Field(default_factory=list, max_length=60)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    skeleton_hash: str = ""
    phase_verdicts: dict[str, Literal["pass", "needs_revision"]] = Field(default_factory=dict)


class CreationLifecycleAssignment(Generated):
    """一个势力或角色在剧情生命周期中的位置。"""

    name: str = Field(min_length=1, max_length=80)
    lifecycle_stage: Literal["前期", "前中期", "中后期", "贯穿全文"]
    active_nodes: list[str] = Field(default_factory=list, max_length=20)
    function: str = Field(default="", max_length=600)
    first_node: str = Field(default="", max_length=200)
    last_node: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=600)


class CreationLifecyclePlan(Generated):
    factions: list[CreationLifecycleAssignment] = Field(default_factory=list, max_length=12)
    characters: list[CreationLifecycleAssignment] = Field(default_factory=list, max_length=30)
    summary: str = Field(default="", max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=10)


class CreationCastTemplateChoice(Generated):
    """AI 从模板库中挑选的势力/角色模板。"""

    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    reason: str = Field(default="", max_length=600)


class CreationCastNodeNeed(Generated):
    """一个骨架节点需要的势力/角色数量与预期模板。"""

    phase: Literal["前期", "中期", "后期"]
    node_title: str = Field(min_length=1, max_length=160)
    faction_count: int = Field(default=0, ge=0, le=12)
    character_count: int = Field(default=0, ge=0, le=30)
    expected_faction_templates: list[str] = Field(default_factory=list, max_length=12)
    expected_character_templates: list[str] = Field(default_factory=list, max_length=30)
    reason: str = Field(default="", max_length=600)


class CreationCastPlan(Generated):
    faction_templates: list[CreationCastTemplateChoice] = Field(default_factory=list, max_length=12)
    character_templates: list[CreationCastTemplateChoice] = Field(default_factory=list, max_length=30)
    nodes: list[CreationCastNodeNeed] = Field(default_factory=list, max_length=60)
    summary: str = Field(default="", max_length=2000)
    key_points: list[str] = Field(default_factory=list, max_length=20)


CreationFlowNode.model_rebuild()


class CreationCharacterArc(Generated):
    character: str = Field(min_length=1, max_length=80)
    stage: str = Field(min_length=1, max_length=80)
    change: str = Field(min_length=2, max_length=500)
    cost: str = Field(default="", max_length=400)


class CreationFactionGoal(Generated):
    faction: str = Field(min_length=1, max_length=80)
    goal: str = Field(min_length=2, max_length=500)
    obstruction: str = Field(default="", max_length=400)
    result: str = Field(default="", max_length=400)


class CreationVolumeStage(Generated):
    index: int = Field(ge=1, le=8)
    goal: str = Field(min_length=1, max_length=500)
    obstacle: str = Field(default="", max_length=500)
    result: str = Field(default="", max_length=500)
    hook: str = Field(default="", max_length=400)


class CreationVolumePlan(Generated):
    volume_number: int = Field(ge=1, le=20)
    title: str = Field(min_length=1, max_length=120)
    goal: str = Field(min_length=2, max_length=800)
    main_conflict: str = Field(min_length=2, max_length=800)
    climax: str = Field(min_length=2, max_length=800)
    ending_hook: str = Field(min_length=2, max_length=600)
    pacing: str = Field(default="", max_length=600)
    # 定稿角色/势力较多时，模型可能把多头角色/势力集中到同一卷；
    # 这里保留上限但不因超过 6 个而让整次剧情分配失败。
    character_arcs: list[CreationCharacterArc] = Field(min_length=1, max_length=30)
    faction_goals: list[CreationFactionGoal] = Field(min_length=1, max_length=12)
    must_events: list[Annotated[str, Field(min_length=2, max_length=300)]] = Field(default_factory=list, max_length=6)
    stages: list[CreationVolumeStage] = Field(default_factory=list, max_length=4)
    # 由服务端按总字数/比例回填，模型输出 0 即可。
    word_budget: int = 0
    target_word_min: int = 0
    target_word_max: int = 0
    chapter_min: int = 0
    chapter_max: int = 0
    chapter_target: int = 0


class CreationAllocation(Generated):
    summary: str = Field(min_length=10, max_length=1200)
    volumes: list[CreationVolumePlan] = Field(min_length=2, max_length=5)


class CreationAllocationRequest(WritingInput):
    volume_count: int = Field(default=3, ge=2, le=5)
    total_word_count: int = Field(default=0, ge=0, le=10_000_000)
    volume_ratio: str = Field(default="", max_length=20)

    @field_validator("volume_ratio")
    @classmethod
    def valid_ratio(cls, value: str) -> str:
        try:
            return normalize_ratio(value)
        except VolumeBudgetError as exc:
            raise ValueError(str(exc)) from exc


class CreationCalibrationFinding(Generated):
    area: str = Field(min_length=1, max_length=80)
    planned: str = Field(default="", max_length=600)
    actual: str = Field(default="", max_length=600)
    verdict: Literal["on_track", "behind", "ahead", "off_track"] = "on_track"
    suggestion: str = Field(default="", max_length=600)


class CreationCalibrationAdjustment(Generated):
    volume_number: int = Field(ge=1, le=20)
    reason: str = Field(min_length=2, max_length=600)
    goal: str = Field(default="", max_length=800)
    main_conflict: str = Field(default="", max_length=800)
    climax: str = Field(default="", max_length=800)
    ending_hook: str = Field(default="", max_length=600)
    notes: str = Field(default="", max_length=600)


class CreationCalibration(Generated):
    summary: str = Field(min_length=10, max_length=1200)
    findings: list[CreationCalibrationFinding] = Field(min_length=1, max_length=8)
    adjustments: list[CreationCalibrationAdjustment] = Field(default_factory=list, max_length=5)
    next_actions: list[Annotated[str, Field(min_length=2, max_length=300)]] = Field(default_factory=list, max_length=5)


class CreationCalibrationRequest(WritingInput):
    chapter_limit: int = Field(default=10, ge=1, le=30)


class CreationSeedOptionRequest(WritingInput):
    field: Literal["core_concept", "era", "tone", "rules", "power_system",
                   "constraints", "taboo", "hook", "summary"]
    seed: dict[str, object] = Field(default_factory=dict)
    count: int = Field(default=4, ge=3, le=4)


class CreationSeedOptionList(Generated):
    options: list[Annotated[str, Field(min_length=2, max_length=1200)]] = Field(min_length=3, max_length=4)


class CreationSeedDraft(BaseModel):
    seed: dict[str, object] = Field(default_factory=dict)
    step: int = Field(default=0, ge=0, le=20)
    direction: str = Field(default="", max_length=500)


class CreationContinuationOption(Generated):
    title: str = Field(min_length=2, max_length=100)
    premise: str = Field(min_length=2, max_length=800)
    bridge: str = Field(min_length=2, max_length=800)
    hook: str = Field(min_length=2, max_length=500)


class CreationContinuationOptionList(Generated):
    options: list[CreationContinuationOption] = Field(min_length=3, max_length=4)


class PlotTemplateNode(Generated):
    id: str = Field(default="", max_length=80)
    node_level: Literal["卷", "篇章", "节点", "支线", "章节"] = "节点"
    node_function: str = Field(default="", max_length=80)
    arc_id: str = Field(default="", max_length=80)
    importance: Literal["小", "大", "转折"] = "小"
    phase: Literal["发起", "推进", "转折", "高潮", "结局"]
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=2, max_length=1000)
    character_motives: str = Field(default="", max_length=600)
    goal: str = Field(default="", max_length=800)
    obstacle: str = Field(default="", max_length=800)
    cost: str = Field(default="", max_length=800)
    turn: str = Field(default="", max_length=800)
    result: str = Field(default="", max_length=800)
    information_change: str = Field(default="", max_length=800)
    relationship_change: str = Field(default="", max_length=800)
    foreshadow_plant: str = Field(default="", max_length=800)
    foreshadow_payoff: str = Field(default="", max_length=800)
    chapter_span: str = Field(default="", max_length=80)
    thread_ids: list[str] = Field(default_factory=list, max_length=20)
    next_hook: str = Field(default="", max_length=600)


class PlotTemplateFaction(Generated):
    name: str = Field(min_length=1, max_length=160)
    role: str = Field(default="", max_length=80)
    goal: str = Field(default="", max_length=300)
    function: str = Field(default="", max_length=400)
    plot_use: str = Field(default="", max_length=400)


class PlotTemplateCastGroup(Generated):
    role: Literal["主角", "核心角色", "配角", "背景群像"] = "主角"
    count: str = Field(default="", max_length=40)
    function: str = Field(default="", max_length=400)
    plot_use: str = Field(default="", max_length=400)


class PlotTemplateCastAnalysis(Generated):
    summary: str = Field(default="", max_length=800)
    groups: list[PlotTemplateCastGroup] = Field(default_factory=list, max_length=8)


class PlotTemplateDraft(Generated):
    name: str = Field(min_length=1, max_length=160)
    template_type: Literal["完整剧情", "开头模板", "过渡模板", "副本探索模板"] = "完整剧情"
    source: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=40)
    plot_scope: Literal["整书主线", "卷级主线", "阶段篇章", "支线副本", ""] = ""
    plot_functions: list[Literal["开局建置", "团队组建", "势力经营", "试炼成长", "公开立威",
                                 "赛事夺魁", "转折揭秘", "危机反噬", "高潮决战", "收束余波",
                                 "感情关系", "日常过渡"]] = Field(default_factory=list, max_length=8)
    applicable_stages: list[Literal["开局", "前期", "中期", "后期", "通用", "卷级"]] = Field(default_factory=list, max_length=4)
    conflict_scale: Literal["个人", "组织", "体制", "世界", "规则", ""] = ""
    expected_words_min: int = Field(default=0, ge=0, le=50_000_000)
    expected_words_max: int = Field(default=0, ge=0, le=50_000_000)
    expected_words_basis: str = Field(default="", max_length=1200)
    summary: str = Field(min_length=1, max_length=1000)
    initiation: str = Field(min_length=1, max_length=1200)
    progression: str = Field(min_length=1, max_length=1800)
    ending: str = Field(min_length=1, max_length=1200)
    foreshadowing: str = Field(default="", max_length=1800)
    connections: str = Field(default="", max_length=1800)
    conflict_construction: str = Field(default="", max_length=1800)
    faction_analysis: list[PlotTemplateFaction] = Field(default_factory=list, max_length=20)
    cast_analysis: PlotTemplateCastAnalysis = Field(default_factory=PlotTemplateCastAnalysis)
    usage_advice: str = Field(default="", max_length=2000)
    analysis: str = Field(default="", max_length=2000)
    nodes: list[PlotTemplateNode] = Field(min_length=4, max_length=12)
    story_threads: list[StoryThread] = Field(default_factory=list, max_length=20)
    arcs: list[StoryArc] = Field(default_factory=list, max_length=12)
    promise: StoryPromise | None = None

    @model_validator(mode="after")
    def _validate_expected_words(self):
        if self.expected_words_min and self.expected_words_max \
                and self.expected_words_min > self.expected_words_max:
            raise ValueError("expected_words_min 不能大于 expected_words_max")
        return self


class PlotTemplateList(Generated):
    templates: list[PlotTemplateDraft] = Field(default_factory=list, max_length=4)


class PlotTemplateAnalyzeRequest(WritingInput):
    novel: str = Field(min_length=1, max_length=160)
    plot_info: str = Field(min_length=1, max_length=6000)
    genre: str = Field(default="", max_length=40)
    source: str = Field(default="", max_length=200)
    template_type: Literal["完整剧情", "开头模板", "过渡模板", "副本探索模板"] = "完整剧情"


class CreationTemplateRefs(BaseModel):
    world_ids: list[int] = Field(default_factory=list, max_length=30)
    character_ids: list[int] = Field(default_factory=list, max_length=30)
    plot_ids: list[int] = Field(default_factory=list, max_length=30)
    faction_ids: list[int] = Field(default_factory=list, max_length=30)


class WorldTemplateDraft(Generated):
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=40)
    era: str = Field(default="", max_length=500)
    main_regions: str = Field(default="", max_length=800)
    civilization_level: str = Field(default="", max_length=500)
    core_concept: str = Field(default="", max_length=1200)
    special_feature: str = Field(default="", max_length=800)
    allowed: str = Field(default="", max_length=1000)
    forbidden: str = Field(default="", max_length=1000)
    power_core: str = Field(default="", max_length=1000)
    use_conditions: str = Field(default="", max_length=800)
    costs: str = Field(default="", max_length=800)
    failure_consequences: str = Field(default="", max_length=800)
    countermeasures: str = Field(default="", max_length=800)
    summary: str = Field(default="", max_length=1000)
    analysis: str = Field(default="", max_length=2000)


class WorldTemplateChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=3000)


class WorldTemplateChatRequest(WritingInput):
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    analysis_mode: str = Field(default="", max_length=200)
    messages: list[WorldTemplateChatMessage] = Field(min_length=1, max_length=24)
    template: WorldTemplateDraft | None = None


class WorldTemplateBatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    analysis_mode: str = Field(default="", max_length=200)
    world_info: str = Field(default="", max_length=2000)


class WorldTemplateBatchAnalyzeRequest(WritingInput):
    items: list[WorldTemplateBatchItem] = Field(min_length=1, max_length=30)


class WorldTemplateChatReply(Generated):
    reply: str = Field(min_length=1, max_length=1500)
    template: WorldTemplateDraft | None = None


class FactionTemplateDraft(Generated):
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=40)
    faction_type: str = Field(default="其他", max_length=20)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    goal: str = Field(default="", max_length=800)
    doctrine: str = Field(default="", max_length=800)
    resources: str = Field(default="", max_length=800)
    territory: str = Field(default="", max_length=800)
    structure: str = Field(default="", max_length=3000)
    history: str = Field(default="", max_length=1200)
    allies: str = Field(default="", max_length=600)
    enemies: str = Field(default="", max_length=600)
    conflict: str = Field(default="", max_length=1000)
    summary: str = Field(default="", max_length=1000)
    members: list[str] = Field(default_factory=list, max_length=60)
    analysis: str = Field(default="", max_length=2000)


class FactionTemplateChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=3000)


class FactionTemplateChatRequest(WritingInput):
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    faction_info: str = Field(default="", max_length=2000)
    cut_in_goal: str = Field(default="", max_length=200)
    messages: list[FactionTemplateChatMessage] = Field(min_length=1, max_length=24)
    template: FactionTemplateDraft | None = None


class FactionTemplateBatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    cut_in_goal: str = Field(default="", max_length=200)
    faction_info: str = Field(default="", max_length=2000)


class FactionTemplateBatchAnalyzeRequest(WritingInput):
    items: list[FactionTemplateBatchItem] = Field(min_length=1, max_length=30)


class FactionTemplateChatReply(Generated):
    reply: str = Field(min_length=1, max_length=1500)
    template: FactionTemplateDraft | None = None


class ChapterSelfCheck(Generated):
    summary: str = Field(default="", max_length=1200)
    consistency_notes: list[str] = Field(default_factory=list, max_length=12)
    misc_notes: list[MiscNoteCandidate] = Field(default_factory=list, max_length=20)
