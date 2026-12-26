"""Request contracts for persisted rows, separate from generated blueprints."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from api.volume_budget import VolumeBudgetError, normalize_ratio
from core.faction_alignment import FactionAlignment, FactionBehavior


RowId = Annotated[int, Field(gt=0, le=2**64 - 1)]
Sequence = Annotated[int, Field(ge=1, le=2**32 - 1)]
Count = Annotated[int, Field(ge=0, le=2**32 - 1)]
Name = Annotated[str, Field(min_length=1, max_length=160)]
Title = Annotated[str, Field(min_length=1, max_length=200)]
SessionId = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]


class RowInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(RowInput):
    title: Title = "待命名小说"
    author: str = Field(default="", max_length=120)
    imported_from: str = Field(default="", max_length=260)
    genre: str = Field(min_length=1, max_length=80)
    setting: str = Field(min_length=1, max_length=500)
    tone: str = Field(min_length=1, max_length=200)
    target_length: str = Field(min_length=1, max_length=120)
    target_word_count: Count = 0
    # 分卷字数权重串（如 343/352/3223）；空表示按卷数等分。
    volume_ratio: str = Field(default="", max_length=20)
    premise: str | None = None
    protagonist_goal: str = Field(min_length=1, max_length=500)
    status: Literal["planning", "writing", "completed", "paused"] = "planning"
    is_public: bool = False
    protagonist_mode: Literal["dual", "single_male", "single_female", "ensemble"] = "dual"
    # 全书文风基准：由 STYLE_BASELINE 角色生成，正文生成时注入 prompt。
    style_baseline: dict[str, JsonValue] | None = None

    @field_validator("volume_ratio")
    @classmethod
    def valid_volume_ratio(cls, value: str) -> str:
        try:
            return normalize_ratio(value)
        except VolumeBudgetError as exc:
            raise ValueError(str(exc)) from exc


class DesignSessionCreate(RowInput):
    project_id: RowId | None = None
    status: Literal["collecting", "ready", "generating", "completed", "failed"] = "collecting"
    collected_data: dict[str, JsonValue] = Field(default_factory=dict)


class DesignMessageCreate(RowInput):
    session_id: SessionId
    sequence_no: Sequence
    speaker: Literal["user", "assistant", "system"]
    content: str = Field(min_length=1)


class WorldCreate(RowInput):
    project_id: RowId
    version_no: Sequence = 1
    title: Title = "世界观设定"
    summary: str
    era: str = Field(max_length=500)
    history: str | None = None
    rules: str = ""
    cultures: str = ""
    template: dict[str, JsonValue] | None = None
    is_current: bool = True


class RegionCreate(RowInput):
    world_id: RowId
    name: Name
    description: str
    climate: str = Field(default="", max_length=160)
    resources: str = ""
    locations: str = ""


class PowerSystemCreate(RowInput):
    world_id: RowId
    name: Name
    source: str
    rules: str = ""
    limitations: str = ""
    growth_rules: str = ""


class PowerRankCreate(RowInput):
    power_system_id: RowId
    rank_order: Sequence
    name: Name
    description: str = ""
    breakthrough_condition: str = ""
    capabilities: str = ""


class CheatSystemCreate(RowInput):
    world_id: RowId
    name: Name
    cheat_type: str = Field(min_length=1, max_length=120)
    origin: str = ""
    functions: str = ""
    limitations: str = ""
    costs: str = ""
    growth_path: str = ""
    story_secret: str = ""


class FactionCreate(RowInput):
    world_id: RowId
    name: Name
    faction_type: str = Field(default="", max_length=120)
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    summary: str
    goal: str = ""
    leader: str = Field(default="", max_length=160)
    territory: str = Field(default="", max_length=300)
    strengths: str = ""
    weaknesses: str = ""
    relationships: str = ""


class CharacterCreate(RowInput):
    project_id: RowId
    faction_id: RowId | None = None
    name: Name
    role: str = Field(min_length=1, max_length=80)
    summary: str
    personality: str = ""
    background: str = ""
    goal: str = ""
    motivation: str = ""
    weakness: str = ""
    character_arc: str = ""
    abilities: str = ""
    gender: str = Field(default="", max_length=8)
    age: str = Field(default="", max_length=40)
    appearance: str = Field(default="", max_length=2000)
    speech_style: str = Field(default="", max_length=1000)
    arc_stage: str = Field(default="", max_length=40)
    profile_stale: bool = False
    first_appearance_chapter: Sequence | None = None
    status: Literal["active", "departed", "dead"] = "active"


class CharacterAliasCreate(RowInput):
    project_id: RowId
    character_id: RowId
    alias: Name

class CharacterRelationshipCreate(RowInput):
    source_character_id: RowId
    target_character_id: RowId
    relationship_type: str = Field(min_length=1, max_length=100)
    description: str
    changed_at_chapter: Sequence | None = None
    status: Literal["active", "ended"] = "active"


class OutlineCreate(RowInput):
    project_id: RowId
    version_no: Sequence = 1
    summary: str
    central_conflict: str
    themes: str = ""
    status: Literal["draft", "approved", "active", "archived"] = "draft"


class OutlineVolumeCreate(RowInput):
    outline_id: RowId
    volume_number: Sequence
    title: Title
    summary: str
    protagonist_goal: str = ""
    main_conflict: str = ""
    climax: str = ""
    ending_hook: str = ""
    min_foreshadows: Count = 0
    foreshadow_categories: list[str] | None = None
    target_word_min: Count = 0
    target_word_max: Count = 0
    plot_progression: str | None = ""
    # 由章节规划写入的覆盖区间；读出来供「补齐缺号」使用。
    planned_chapter_start: int | None = Field(default=None, ge=0, le=2**32 - 1)
    planned_chapter_end: int | None = Field(default=None, ge=0, le=2**32 - 1)


class FactCreate(RowInput):
    """设定与事实词典条目：跨章节不能改口的硬事实。"""
    project_id: RowId
    name: Name
    category: Literal["number", "timeline", "item", "term", "promise", "other"] = "number"
    value: str = Field(default="", max_length=500)
    first_chapter: Sequence | None = None
    known: str = Field(default="", max_length=1000)
    truth: str | None = None
    reveal_chapter: Sequence | None = None
    status: Literal["active", "revealed", "abandoned"] = "active"
    source: str = Field(default="chapter", max_length=16)

class PlotBeatCreate(RowInput):
    volume_id: RowId
    sort_order: Sequence
    title: Title
    summary: str
    beat_type: str = Field(default="plot", min_length=1, max_length=80)
    foreshadowing: str = ""
    phase: str = Field(default="过渡", min_length=1, max_length=20)
    target_words: int = Field(default=0, ge=0, le=10_000_000)
    next_volume_foreshadow: str = ""


class VolumeCharacterCreate(RowInput):
    volume_id: RowId
    character_id: RowId
    scenes: str = Field(min_length=1, max_length=4000)


class ChapterCreate(RowInput):
    project_id: RowId
    volume_id: RowId | None = None
    plot_beat_id: RowId | None = None
    chapter_number: Sequence
    title: str = Field(default="", max_length=200)
    summary: str = ""
    plan: dict | None = None
    # 正文写完后由总结角色生成，记录"实际发生了什么"，供后续章节承接；为空时回退到 summary。
    actual_summary: str | None = ""
    # 规划阶段定下的开篇/钩子形态，写作与核对都按它执行。
    opening_type: str = Field(default="", max_length=32)
    hook_type: str = Field(default="", max_length=32)
    hook_strength: int = Field(default=0, ge=0, le=5)
    # 本章与已登记事实的矛盾（事后摘要时比对得到）。
    fact_conflicts: list[dict] | None = None
    content: str = ""
    status: Literal["planned", "draft", "reviewed", "published"] = "planned"
    word_count: Count = 0
