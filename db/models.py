"""Canonical, validated data structures for a novel project blueprint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.faction_alignment import FactionAlignment, FactionBehavior


class NovelModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NovelProject(NovelModel):
    title: str = Field(default="待命名小说", min_length=1, max_length=200)
    genre: str = Field(min_length=1, max_length=80)
    setting: str = Field(min_length=1, max_length=500)
    tone: str = Field(min_length=1, max_length=200)
    target_length: str = Field(min_length=1, max_length=120)
    target_word_count: int = Field(default=0, ge=0)
    premise: str = ""
    protagonist_goal: str = Field(min_length=1, max_length=500)
    status: Literal["planning", "writing", "completed", "paused"] = "planning"


class Region(NovelModel):
    name: str
    description: str
    climate: str = ""
    resources: str = ""
    locations: str = ""


class WorldTemplate(NovelModel):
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


class WorldSetting(NovelModel):
    title: str = Field(default="世界观设定", min_length=1, max_length=200)
    summary: str
    era: str = Field(max_length=500)
    history: str = ""
    rules: str = ""
    regions: list[Region] = Field(default_factory=list)
    cultures: str = ""
    template: WorldTemplate | None = None


class PowerRank(NovelModel):
    order: int = Field(ge=1)
    name: str
    description: str = ""
    breakthrough_condition: str = ""
    capabilities: str = ""


class PowerSystem(NovelModel):
    name: str
    source: str
    rules: str = ""
    ranks: list[PowerRank] = Field(default_factory=list)
    limitations: str = ""
    growth_rules: str = ""


class CheatSystem(NovelModel):
    name: str
    cheat_type: str
    origin: str = ""
    functions: str = ""
    limitations: str = ""
    costs: str = ""
    growth_path: str = ""
    story_secret: str = ""


class Faction(NovelModel):
    name: str
    faction_type: str = ""
    alignment: FactionAlignment = ""
    behavior: FactionBehavior = ""
    summary: str
    goal: str = ""
    leader: str = ""
    territory: str = ""
    strengths: str = ""
    weaknesses: str = ""
    relationships: str = ""


class Character(NovelModel):
    name: str
    role: str
    summary: str
    personality: str = ""
    background: str = ""
    goal: str = ""
    motivation: str = ""
    weakness: str = ""
    character_arc: str = ""
    abilities: str = ""
    faction_name: str = ""
    relationships: str = ""


class PlotBeat(NovelModel):
    order: int = Field(ge=1)
    title: str
    summary: str
    beat_type: str = "plot"
    foreshadowing: str = ""


class OutlineVolume(NovelModel):
    volume_number: int = Field(ge=1)
    title: str
    summary: str
    protagonist_goal: str = ""
    main_conflict: str = ""
    key_events: list[PlotBeat] = Field(default_factory=list)
    climax: str = ""
    ending_hook: str = ""
    target_word_min: int = Field(default=0, ge=0)
    target_word_max: int = Field(default=0, ge=0)


class NovelOutline(NovelModel):
    summary: str
    central_conflict: str
    themes: str = ""
    volumes: list[OutlineVolume] = Field(default_factory=list)


class WorldBlueprint(NovelModel):
    """世界观蓝图：项目、世界、力量体系、金手指与势力。

    第一卷大纲已从世界观生成中拆出，由独立的大纲任务按规划简报生成，
    所以这里不再包含 outline 字段；模型若返回大纲会因 extra=forbid 被拒绝。
    """

    schema_version: Literal["1.0"] = "1.0"
    project: NovelProject
    world: WorldSetting
    power_system: PowerSystem | None = None
    cheat: CheatSystem | None = None
    factions: list[Faction] = Field(default_factory=list)


class NovelBlueprint(WorldBlueprint):
    """兼容旧调用：世界观 + 第一卷大纲。生成流程已改用 WorldBlueprint。"""

    outline: NovelOutline


class DesignSessionData(NovelModel):
    """问答阶段收集的原始设定，确认后可映射到 NovelBlueprint。"""

    genre: str = ""
    setting: str = ""
    power_system: str = ""
    cheat: str = ""
    protagonist: str = ""
    goal: str = ""
    tone: str = ""
    length: str = ""
