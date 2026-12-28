"""小说设定助手 API。"""

import json
from uuid import uuid4

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, insert, select
from starlette.concurrency import run_in_threadpool

from db.models import WorldTemplate

from agents.worldbuilding_agent import SLOT_LABELS, ConversationState, WorldbuildingAssistant, WorldbuildingGenerationError
from agents.faction_structures import (common_faction_names, faction_structure_guide,
                                       historical_name_sources, historical_name_suffixes,
                                       contains_forbidden_foreign_name, is_historical_faction_name)
from api.database import Database, transaction
from api.generation_stream import generation_response
from api.character_protagonist import normalize_single_protagonist
from api.novel_originality import check_original_result, template_avoid_names, template_source_groups
from api import generation_jobs
from api.account_api import CurrentAccount
from api.novel_schemas import ProjectCreate
from api.writing_schemas import (CreationPlanReceipt, CreationStageConstructs, CreationTemplateRefs,
                                 CreationRosterFaction, OutlineTheme)
from agents.outline_skills import OutlineSkillError, outline_skill_selection
from db import novel_creation_drafts as draft_db
from core.template_rules import template_lead_candidate

router = APIRouter(prefix="/novel-assistant")
_sessions: dict[str, ConversationState] = {}
_assistant = WorldbuildingAssistant()


def skill_selection(genre):
    try:
        return outline_skill_selection(genre)
    except OutlineSkillError as exc:
        raise HTTPException(503, str(exc)) from None


@router.get("/outline-skills")
def get_outline_skills(user: CurrentAccount, genre: str = Query(default="", max_length=200)) -> dict:
    return skill_selection(genre)


class MessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    outline_theme: OutlineTheme = "development"
    # 可选模型配置 ID（GET /api/v1/models）；省略时使用主模型。
    model: str | None = Field(default=None, max_length=40)
    world_template: dict[str, object] | None = None


class WorldTemplateParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=30000)
    model: str | None = Field(default=None, max_length=40)


class NovelFromTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_template: dict[str, object]
    title: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=40)


class NovelWizardCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: ProjectCreate
    template_refs: CreationTemplateRefs = Field(default_factory=CreationTemplateRefs)
    stage_constructs: CreationStageConstructs = Field(default_factory=CreationStageConstructs)
    draft_id: int | None = Field(default=None, ge=1)


class CreationSuggestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: Literal["worldview", "cheat", "main_plot", "characters", "synopsis", "title"]
    form: dict[str, object] = Field(default_factory=dict)
    model: str | None = Field(default=None, max_length=40)


class StageChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class NovelWorkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="", max_length=160)
    genre: str = Field(default="", max_length=200)
    styles: str = Field(default="", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=20)
    audience: Literal["male", "female", "neutral"] = "neutral"
    perspective: Literal["first", "third"] = "third"
    words: str = Field(default="", max_length=20)
    ratio: str = Field(default="", max_length=20)
    outline_mode: Literal["guided", "free", "strict"] = "guided"
    outline_notes: str = Field(default="", max_length=5000)
    requirements: str = Field(default="", max_length=5000)
    adaptation_mode: Literal["reconstruct", "elements", "close"] = "reconstruct"
    selected_names: list[str] = Field(default_factory=list, max_length=30)
    selected_templates: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    auxiliary_world_templates: list[dict[str, Any]] = Field(default_factory=list, max_length=2)
    plot_names: list[str] = Field(default_factory=list, max_length=30)
    plot_templates: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    faction_names: list[str] = Field(default_factory=list, max_length=20)
    faction_templates: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    protagonist: dict[str, Any] | None = None
    characters: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    factions: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    start: str = Field(default="", max_length=2000)
    end: str = Field(default="", max_length=2000)
    plot_skeleton: dict[str, Any] | None = None
    lifecycle_plan: dict[str, Any] | None = None
    model: str | None = Field(default=None, max_length=40)


class StageChatRequest(NovelWorkRequest):
    stage: Literal["world", "character", "plot", "faction"]
    messages: list[StageChatMessage] = Field(min_length=1, max_length=24)
    roster_mode: Literal["combined", "characters_only"] = "combined"


class CastTemplateOption(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=40)
    summary: str = Field(default="", max_length=1000)
    faction_type: str = Field(default="", max_length=80)
    alignment: str = Field(default="", max_length=80)
    role_position: str = Field(default="", max_length=80)
    role_functions: list[str] = Field(default_factory=list, max_length=20)
    lead_candidate: bool = False
    factions: list[str] = Field(default_factory=list, max_length=20)


class CreationCastPlanRequest(NovelWorkRequest):
    faction_options: list[CastTemplateOption] = Field(default_factory=list, max_length=300)
    character_options: list[CastTemplateOption] = Field(default_factory=list, max_length=300)


class FactionAuditRequest(NovelWorkRequest):
    factions: list[CreationRosterFaction] = Field(min_length=1, max_length=12)


class OutlineAuditRequest(NovelWorkRequest):
    outline_flow: dict[str, Any]
    reference_templates: list[dict[str, Any]] = Field(default_factory=list, max_length=60)


class PlotSkeletonAuditRequest(NovelWorkRequest):
    plot_skeleton: dict[str, Any]
    reference_templates: list[dict[str, Any]] = Field(default_factory=list, max_length=60)


class PlotSkeletonReworkRequest(NovelWorkRequest):
    plot_skeleton: dict[str, Any]
    phase: Literal["前期", "中期", "后期"]
    instruction: str = Field(default="", max_length=2000)


class NovelDraftFields(BaseModel):
    """新建小说页面保存的表单字段（与前端 newNovelDraft 对应，snake_case）。"""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="", max_length=200)
    genre: str = Field(default="", max_length=200)
    styles: str = Field(default="", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=20)
    audience: Literal["male", "female", "neutral"] = "neutral"
    perspective: Literal["first", "third"] = "third"
    words: str = Field(default="1000000", max_length=20)
    ratio: str = Field(default="343", max_length=20)
    requirements: str = Field(default="", max_length=5000)
    outline_notes: str = Field(default="", max_length=5000)
    outline_mode: Literal["guided", "free", "strict"] = "guided"
    character_mode: Literal["auto", "single", "dual", "ensemble"] = "auto"
    adaptation_mode: Literal["reconstruct", "elements", "close"] = "reconstruct"


class NovelDraftSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_ids: list[int] = Field(default_factory=list, max_length=200)
    character_ids: list[int] = Field(default_factory=list, max_length=200)
    plot_ids: list[int] = Field(default_factory=list, max_length=200)
    faction_ids: list[int] = Field(default_factory=list, max_length=200)


class NovelDraftChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class NovelDraftSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(default="", max_length=4000)
    key_points: list[str] = Field(default_factory=list, max_length=20)


class NovelDraftChats(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world: list[NovelDraftChatTurn] = Field(default_factory=list, max_length=200)
    faction: list[NovelDraftChatTurn] = Field(default_factory=list, max_length=200)
    character: list[NovelDraftChatTurn] = Field(default_factory=list, max_length=200)
    plot: list[NovelDraftChatTurn] = Field(default_factory=list, max_length=200)


class NovelDraftSummaries(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world: NovelDraftSummary | None = None
    faction: NovelDraftSummary | None = None
    character: NovelDraftSummary | None = None
    plot: NovelDraftSummary | None = None


class NovelDraftPayload(BaseModel):
    """保存新建小说任意阶段的完整草稿：表单、当前阶段、完成标记、模板选择、对话与阶段构造。"""

    model_config = ConfigDict(extra="forbid")
    flow_version: int = Field(default=1, ge=1, le=5)
    draft: NovelDraftFields = Field(default_factory=NovelDraftFields)
    stage: int = Field(default=1, ge=1, le=5)
    completed_stages: list[Annotated[int, Field(ge=1, le=5)]] = Field(default_factory=list, max_length=5)
    selected: NovelDraftSelection = Field(default_factory=NovelDraftSelection)
    chats: NovelDraftChats = Field(default_factory=NovelDraftChats)
    summaries: NovelDraftSummaries = Field(default_factory=NovelDraftSummaries)
    chat_input: str = Field(default="", max_length=2000)
    faction_roster: dict[str, Any] | None = None
    faction_audit: dict[str, Any] | None = None
    character_roster: dict[str, Any] | None = None
    plot_skeleton: dict[str, Any] | None = None
    plot_skeleton_audit: dict[str, Any] | None = None
    lifecycle_plan: dict[str, Any] | None = None
    cast_plan: dict[str, Any] | None = None
    outline_flow: dict[str, Any] | None = None
    outline_audit: dict[str, Any] | None = None
    world_borrow: dict[str, list[str]] = Field(default_factory=dict)
    protagonist_name: str = Field(default="", max_length=80)
    outline_start: str = Field(default="", max_length=2000)
    outline_end: str = Field(default="", max_length=2000)


STAGE_LABELS = {"world": "世界观与大纲构造", "faction": "关键势力构造",
                "character": "关键角色构造", "plot": "剧情拆分"}


def _stage_context(request: NovelWorkRequest, label: str) -> dict:
    avoid_names = template_avoid_names(request)
    return {
        "stage": label,
        "title": request.title,
        "genre": request.genre,
        "styles": request.styles,
        "tags": request.tags,
        "audience": request.audience,
        "perspective": request.perspective,
        "words": request.words,
        "ratio": request.ratio,
        "volume_count": max(1, sum(1 for char in request.ratio if char.isdigit())) if request.ratio else 3,
        "outline_mode": request.outline_mode,
        "outline_notes": request.outline_notes,
        "requirements": request.requirements,
        "adaptation_mode": request.adaptation_mode,
        "faction_structure_guide": faction_structure_guide(request.genre),
        "common_faction_names": common_faction_names(request.genre, avoid=avoid_names),
        "historical_name_sources": historical_name_sources(request.genre),
        "historical_name_suffixes": historical_name_suffixes(request.genre),
        "selected_names": request.selected_names,
        "selected_templates": request.selected_templates,
        "auxiliary_world_templates": request.auxiliary_world_templates,
        "plot_names": request.plot_names,
        "plot_templates": request.plot_templates,
        "faction_names": request.faction_names,
        "faction_templates": request.faction_templates,
        "protagonist": request.protagonist,
        "characters": request.characters,
        "factions": request.factions,
        "plot_skeleton": request.plot_skeleton,
        "lifecycle_plan": request.lifecycle_plan,
        "start": request.start,
        "end": request.end,
        "messages": [message.model_dump() for message in getattr(request, "messages", [])],
        "avoid_template_names": avoid_names,
        "same_source_groups": template_source_groups(request),
    }


async def _generate_checked(role, context, payload, *, label: str, validator=None):
    """生成结果不得复用所选模板名称/来源名称；不合规时自动重试一次。"""
    from api.novel_writing_api import generate

    avoid = context.get("avoid_template_names") or []
    result = await generate(role, context, payload)
    try:
        check_original_result(result, avoid)
        if validator:
            validator(result, context)
        return result
    except ValueError as exc:
        retry_context = {
            **context,
            "retry_note": (f"上一次生成未通过原创性检查：{exc}。"
                           "模板只作结构参考，必须换用全新名称并改写设定，"
                           "不得出现所选模板及其来源作品中的名称、专有名词或原文设定。"),
        }
        result = await generate(role, retry_context, payload)
        try:
            check_original_result(result, avoid)
            if validator:
                validator(result, retry_context)
            return result
        except ValueError as exc2:
            raise HTTPException(502, f"{label}未通过原创性校验：{exc2}") from None


@router.post("/stage-chat", summary="新建小说阶段确认对话")
async def stage_chat(request: StageChatRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    context = _stage_context(request, STAGE_LABELS[request.stage])
    result = await generate(agents.CREATION_STAGE_CHAT, context, WritingInput(model=request.model))
    return {"reply": result.reply, "questions": result.questions}


@router.post("/stage-summary", summary="把阶段确认对话总结为构造")
async def stage_summary(request: StageChatRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    context = _stage_context(request, STAGE_LABELS[request.stage])
    result = await generate(agents.CREATION_STAGE_SUMMARY, context, WritingInput(model=request.model))
    return {"summary": result.summary, "key_points": result.key_points}


@router.post("/faction-roster", summary="根据世界观与势力模板生成关键势力")
async def faction_roster(request: StageChatRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    if len(request.selected_names) != 1 or len(request.selected_templates) != 1:
        raise HTTPException(422, "关键势力构造需要且只能选择一个世界观模板")
    if len(request.faction_names) > 12:
        raise HTTPException(422, "势力模板最多选择 12 个，请减少模板后重试")
    count = len(request.faction_names) if request.faction_names else 4
    if count > 12:
        raise HTTPException(422, "关键势力最多 12 个，请减少势力模板后重试")
    context = _stage_context(request, "关键势力构造")
    context["faction_count"] = count

    def validate_common_names(result, _context):
        allowed = {str(name).strip().casefold() for name in context.get("common_faction_names") or []}
        historical = bool(context.get("historical_name_sources"))
        invalid = []
        for faction in result.factions:
            name = str(faction.name or "").strip()
            if contains_forbidden_foreign_name(name):
                invalid.append(name)
                continue
            if name.casefold() in allowed:
                continue
            if historical and is_historical_faction_name(name):
                continue
            invalid.append(name)
        if invalid:
            raise ValueError(
                "关键势力名称必须来自固定常用名库；所有题材可使用经典元素+势力后缀组合："
                + "、".join(invalid))

    result = await _generate_checked(agents.CREATION_FACTION_ROSTER, context,
                                     WritingInput(model=request.model), label="关键势力",
                                     validator=validate_common_names)
    return result.model_dump(mode="json")


@router.post("/faction-audit", summary="检查关键势力的基础力量、特殊力量与阵营行为一致性")
async def faction_audit(request: FactionAuditRequest, user: CurrentAccount):
    from api.faction_audit import validate_faction_audit
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    factions = request.factions
    context = _stage_context(request, "势力体系检查")
    context["factions"] = [faction.model_dump(mode="json") for faction in factions]
    context["faction_names"] = [faction.name.strip() for faction in factions]
    result = await generate(agents.CREATION_FACTION_AUDIT, context, WritingInput(model=request.model))
    return validate_faction_audit(result, request.model_dump(mode="json"), factions)


@router.post("/character-roster", summary="根据角色模板生成角色图鉴")
async def character_roster(request: StageChatRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    if request.roster_mode == "characters_only":
        try:
            factions = [CreationRosterFaction.model_validate(item) for item in request.factions]
        except ValidationError:
            raise HTTPException(422, "关键势力数据不完整，请先完成关键势力构造") from None
        if not factions:
            raise HTTPException(422, "请先在关键势力构造阶段完成关键势力并检查通过")
        selected = [item for item in request.selected_templates if isinstance(item, dict)]
        selected_names = [str(name).strip() for name in request.selected_names if str(name).strip()]
        template_info = {}
        for item in selected:
            name = str(item.get("name") or "").strip()
            if name:
                template_info[name] = item
        if not selected_names or not selected:
            raise HTTPException(422, "请至少选择 1 个角色模板，系统会自动确定 1 位主角")
        count = len(selected_names)
        if len(selected) != count:
            raise HTTPException(422, "角色模板数据不一致，请重新选择角色模板")
        if count > 30:
            raise HTTPException(422, "角色模板最多选择 30 个，请减少模板后重试")
        allowed = {faction.name.strip() for faction in factions}
        context = _stage_context(request, "关键角色构造")
        context["count"] = count
        context["factions"] = [faction.model_dump(mode="json") for faction in factions]
        context["faction_names"] = sorted(allowed)

        def validate_characters(result, _context):
            sources = [str(item.template_source or "").strip() for item in result.characters]
            if len(sources) != count or sorted(sources) != sorted(selected_names):
                raise ValueError("角色图鉴必须与已选角色模板一一对应")
            for item in result.characters:
                faction = (item.faction or "").strip()
                if faction and faction != "散人" and faction not in allowed:
                    raise ValueError(f"角色「{item.name}」的势力归属「{faction}」不在关键势力清单中")
                template = template_info.get(str(item.template_source or "").strip(), {})
                item.template_category = str(template.get("category") or "")
                item.template_role_position = str(template.get("role_position") or "")
                item.template_functions = [str(value) for value in (template.get("role_functions") or [])
                                           if str(value).strip()]
                item.can_be_protagonist = template_lead_candidate(template)

        result = await _generate_checked(agents.CREATION_CHARACTER_ROSTER_FROM_FACTIONS, context,
                                         WritingInput(model=request.model), label="关键角色",
                                         validator=validate_characters)
        normalize_single_protagonist(result.characters, prefer_lead_candidate=True)
        return result.model_dump(mode="json")

    count = len(request.selected_names) if request.selected_names else 16
    if count > 30:
        raise HTTPException(422, "角色模板最多选择 30 个，请减少模板后重试")
    if len(request.faction_names) > 12:
        raise HTTPException(422, "势力模板最多选择 12 个，请减少模板后重试")
    context = _stage_context(request, "角色生成")
    context["count"] = count
    context["faction_count"] = len(request.faction_names) if request.faction_names else 4
    result = await _generate_checked(agents.CREATION_CHARACTER_ROSTER, context,
                                     WritingInput(model=request.model), label="关键势力与角色")
    normalize_single_protagonist(result.characters, prefer_lead_candidate=True)
    return result.model_dump(mode="json")


@router.post("/outline-flow", summary="根据主角和角色图鉴生成树形大纲流程图")
async def outline_flow(request: StageChatRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    if not request.protagonist:
        raise HTTPException(422, "请先在关键角色构造阶段选择主角")
    if not request.characters:
        raise HTTPException(422, "请先生成角色图鉴")
    if len(request.selected_names) != 1:
        raise HTTPException(422, "大纲构造需要且只能选择一个世界观模板")
    if not request.plot_names:
        raise HTTPException(422, "大纲构造至少需要选择一个剧情模板")
    context = _stage_context(request, "世界观与大纲构造")
    result = await _generate_checked(agents.CREATION_OUTLINE_FLOW, context,
                                     WritingInput(model=request.model), label="大纲流程")
    return result.model_dump(mode="json")


@router.post("/plot-skeleton", summary="根据世界观、角色与剧情模板生成宏观三阶段剧情骨架")
async def plot_skeleton(request: StageChatRequest, user: CurrentAccount) -> dict:
    from api.novel_writing_api import generate
    from api.plot_skeleton_audit import validate_plot_skeleton_shape
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    if len(request.selected_names) != 1:
        raise HTTPException(422, "剧情骨架需要且只能选择一个世界观模板")
    if not request.plot_names:
        raise HTTPException(422, "剧情骨架至少需要选择一个剧情模板")
    context = _stage_context(request, "剧情骨架构造")
    result = await _generate_checked(
        agents.CREATION_PLOT_SKELETON, context, WritingInput(model=request.model),
        label="剧情骨架", validator=validate_plot_skeleton_shape)
    return result.model_dump(mode="json")


@router.post("/plot-skeleton/stream", summary="实时生成宏观三阶段剧情骨架（SSE）")
async def plot_skeleton_stream(request: StageChatRequest, user: CurrentAccount):
    """与 /plot-skeleton 同一业务，但把模型分片实时推给新小说阶段 2 的骨架区域。"""
    return generation_response(
        lambda: plot_skeleton(request, user),
        message="正在连接模型，准备生成剧情骨架…")


@router.post("/plot-skeleton/audit", summary="检查剧情骨架的阶段结构、节点内容与伏笔完整性")
async def plot_skeleton_audit(request: PlotSkeletonAuditRequest, user: CurrentAccount) -> dict:
    from api.novel_writing_api import generate
    from api.plot_skeleton_audit import validate_plot_skeleton_audit
    from api.writing_schemas import CreationPlotSkeleton, WritingInput
    from agents import writing_agents as agents

    try:
        skeleton = CreationPlotSkeleton.model_validate(request.plot_skeleton)
    except ValidationError:
        raise HTTPException(422, "剧情骨架数据不完整，请重新生成或修复后再审查") from None
    references = request.reference_templates or [
        *request.selected_templates, *request.plot_templates, *request.faction_templates]
    context = _stage_context(request, "剧情骨架阶段审查")
    context["plot_skeleton"] = skeleton.model_dump(mode="json")
    context["reference_templates"] = references
    result = await generate(agents.CREATION_PLOT_SKELETON_AUDIT, context, WritingInput(model=request.model))
    return validate_plot_skeleton_audit(result, request.model_dump(mode="json"), skeleton)


@router.post("/lifecycle-plan", summary="根据融合骨架为势力与角色规划生命周期")
async def lifecycle_plan(request: NovelWorkRequest, user: CurrentAccount) -> dict:
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    if not request.plot_skeleton:
        raise HTTPException(422, "请先生成总体剧情骨架")
    if not request.factions:
        raise HTTPException(422, "请先生成势力清单")
    if not request.characters:
        raise HTTPException(422, "请先生成角色清单")
    expected_factions = sorted(str(item.get("name") or "").strip()
                              for item in request.factions if isinstance(item, dict))
    expected_characters = sorted(str(item.get("name") or "").strip()
                                for item in request.characters if isinstance(item, dict))
    context = _stage_context(request, "势力与角色生命周期规划")
    context["plot_skeleton"] = request.plot_skeleton
    context["factions"] = request.factions
    context["characters"] = request.characters

    def validate_lifecycle(result, _context):
        got_factions = sorted(item.name.strip() for item in result.factions)
        got_characters = sorted(item.name.strip() for item in result.characters)
        if got_factions != expected_factions:
            raise ValueError("生命周期规划必须与势力清单一一对应")
        if got_characters != expected_characters:
            raise ValueError("生命周期规划必须与角色清单一一对应")

    result = await _generate_checked(
        agents.CREATION_LIFECYCLE_PLAN, context, WritingInput(model=request.model),
        label="生命周期规划", validator=validate_lifecycle)
    return result.model_dump(mode="json")


@router.post("/cast-plan", summary="AI 根据融合骨架选择势力与角色模板并列出每节点需求")
async def cast_plan(request: CreationCastPlanRequest, user: CurrentAccount) -> dict:
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    if not request.plot_skeleton:
        raise HTTPException(422, "请先生成总体剧情骨架")
    if not request.faction_options or not request.character_options:
        raise HTTPException(422, "势力或角色模板库为空，无法进行 AI 选角")
    if not any(option.lead_candidate for option in request.character_options):
        raise HTTPException(422, "角色模板库没有可作主角候选的模板")

    def resolve_option(choice, options):
        matches = [option for option in options if option.name.strip() == choice.name.strip()]
        if not matches:
            return None
        if choice.source.strip():
            exact = [option for option in matches if option.source.strip() == choice.source.strip()]
            if exact:
                return exact[0]
        return matches[0]

    def validate_plan(result, _context):
        chosen_factions = []
        for choice in result.faction_templates:
            option = resolve_option(choice, request.faction_options)
            if option is None:
                raise ValueError(f"AI 选择了不存在的势力模板：{choice.name}")
            chosen_factions.append(option)
        chosen_characters = []
        for choice in result.character_templates:
            option = resolve_option(choice, request.character_options)
            if option is None:
                raise ValueError(f"AI 选择了不存在的角色模板：{choice.name}")
            chosen_characters.append(option)
        if not chosen_factions:
            raise ValueError("AI 选角结果必须至少包含 1 个势力模板")
        if not chosen_characters:
            raise ValueError("AI 选角结果必须至少包含 1 个角色模板")
        if not any(option.lead_candidate for option in chosen_characters):
            raise ValueError("AI 选角结果必须包含至少 1 个可作主角候选的角色模板")
        chosen_faction_names = {option.name.strip() for option in chosen_factions}
        chosen_character_names = {option.name.strip() for option in chosen_characters}
        expected_nodes = set()
        for phase in request.plot_skeleton.get("phases", []) or []:
            phase_name = str(phase.get("phase") or "").strip()
            for node in phase.get("nodes", []) or []:
                expected_nodes.add((phase_name, str(node.get("title") or "").strip()))
        got_nodes = {(node.phase, node.node_title.strip()) for node in result.nodes}
        if not expected_nodes:
            raise ValueError("剧情骨架没有可分析的节点")
        if got_nodes != expected_nodes:
            raise ValueError("节点需求清单必须覆盖剧情骨架的全部节点，且 phase/node_title 对应一致")
        for node in result.nodes:
            if node.faction_count != len(node.expected_faction_templates):
                raise ValueError(f"节点「{node.node_title}」的势力数量与预期模板数量不一致")
            if node.character_count != len(node.expected_character_templates):
                raise ValueError(f"节点「{node.node_title}」的角色数量与预期模板数量不一致")
            if any(name.strip() not in chosen_faction_names for name in node.expected_faction_templates):
                raise ValueError(f"节点「{node.node_title}」引用了未选择的势力模板")
            if any(name.strip() not in chosen_character_names for name in node.expected_character_templates):
                raise ValueError(f"节点「{node.node_title}」引用了未选择的角色模板")

    context = _stage_context(request, "AI 选角与势力规划")
    context["plot_skeleton"] = request.plot_skeleton
    context["faction_options"] = [option.model_dump(mode="json") for option in request.faction_options]
    context["character_options"] = [option.model_dump(mode="json") for option in request.character_options]
    # 这里是选择模板库中的名称，不是生成原创实体名，不能触发模板原创性避让。
    context["avoid_template_names"] = []
    payload = WritingInput(model=request.model)
    result = await generate(agents.CREATION_CAST_PLAN, context, payload)
    try:
        validate_plan(result, context)
    except ValueError as exc:
        retry_context = {
            **context,
            "retry_note": f"上一次 AI 选角计划未通过校验：{exc}。请严格按候选名称、节点标题和数量要求重新输出。",
        }
        result = await generate(agents.CREATION_CAST_PLAN, retry_context, payload)
        try:
            validate_plan(result, retry_context)
        except ValueError as exc2:
            raise HTTPException(502, f"AI 选角计划未通过校验：{exc2}") from None
    return result.model_dump(mode="json")


@router.post("/plot-skeleton/rework", summary="只重写剧情骨架的指定阶段")
async def plot_skeleton_rework(request: PlotSkeletonReworkRequest, user: CurrentAccount) -> dict:
    from api.novel_writing_api import generate
    from api.plot_skeleton_audit import validate_plot_skeleton_shape
    from api.writing_schemas import CreationPlotSkeleton, WritingInput
    from agents import writing_agents as agents

    try:
        original = CreationPlotSkeleton.model_validate(request.plot_skeleton)
    except ValidationError:
        raise HTTPException(422, "剧情骨架数据不完整，请重新生成后再返工") from None
    context = _stage_context(request, "剧情骨架阶段返工")
    context["plot_skeleton"] = original.model_dump(mode="json")
    context["rework_phase"] = request.phase
    context["rework_instruction"] = request.instruction.strip()
    result = await _generate_checked(
        agents.CREATION_PLOT_SKELETON_REWORK, context, WritingInput(model=request.model),
        label="剧情骨架返工", validator=validate_plot_skeleton_shape)
    replacement = result.model_dump(mode="json")
    original_data = original.model_dump(mode="json")
    merged_phases = []
    for phase in original_data["phases"]:
        if phase["phase"] == request.phase:
            candidate = next((item for item in replacement.get("phases", [])
                              if item.get("phase") == request.phase), None)
            if candidate is None:
                raise HTTPException(502, f"返工结果缺少「{request.phase}」阶段")
            merged_phases.append(candidate)
        else:
            merged_phases.append(phase)
    merged = {
        **original_data,
        "phases": merged_phases,
        "ending": replacement.get("ending", original_data["ending"])
        if request.phase == "后期" else original_data["ending"],
        "summary": replacement.get("summary") or original_data.get("summary", ""),
        "key_points": replacement.get("key_points") or original_data.get("key_points", []),
    }
    try:
        validated = CreationPlotSkeleton.model_validate(merged)
        validate_plot_skeleton_shape(validated)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(502, f"返工结果未通过校验：{exc}") from None
    return validated.model_dump(mode="json")


@router.post("/outline-audit", summary="检查大纲是否只是复刻了模板的剧情骨架")
async def outline_audit(request: OutlineAuditRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.outline_audit import validate_outline_audit
    from api.writing_schemas import CreationOutlineFlow, WritingInput
    from agents import writing_agents as agents

    try:
        flow = CreationOutlineFlow.model_validate(request.outline_flow)
    except ValidationError:
        raise HTTPException(422, "大纲数据不完整，无法进行结构审查") from None
    references = request.reference_templates or [
        *request.selected_templates, *request.plot_templates, *request.faction_templates]
    context = _stage_context(request, "大纲结构原创性审查")
    context["outline"] = flow.model_dump(mode="json")
    context["reference_templates"] = references
    result = await generate(agents.CREATION_OUTLINE_AUDIT, context, WritingInput(model=request.model))
    return validate_outline_audit(result, request.model_dump(mode="json"), flow, references)


@router.get("/drafts", summary="列出当前账号新建小说草稿")
async def list_novel_drafts(user: CurrentAccount, engine: Database,
                            limit: int = Query(default=100, ge=1, le=200)) -> dict:
    items = await run_in_threadpool(draft_db.list_drafts, engine, user.id, limit)
    return {"items": items}


@router.post("/drafts", status_code=201, summary="保存新建小说草稿")
async def create_novel_draft(payload: NovelDraftPayload, user: CurrentAccount,
                             engine: Database) -> dict:
    item = await run_in_threadpool(
        draft_db.create_draft, engine, user.id, payload.draft.title.strip(), payload.stage,
        payload.model_dump(mode="json"))
    return {"item": item}


@router.get("/drafts/{draft_id}", summary="读取新建小说草稿")
async def read_novel_draft(draft_id: int, user: CurrentAccount, engine: Database) -> dict:
    item = await run_in_threadpool(draft_db.get_draft, engine, user.id, draft_id)
    if not item:
        raise HTTPException(404, "草稿不存在")
    return {"item": item}


@router.put("/drafts/{draft_id}", summary="更新新建小说草稿")
async def update_novel_draft(draft_id: int, payload: NovelDraftPayload, user: CurrentAccount,
                             engine: Database) -> dict:
    item = await run_in_threadpool(
        draft_db.update_draft, engine, user.id, draft_id, payload.draft.title.strip(),
        payload.stage, payload.model_dump(mode="json"))
    if not item:
        raise HTTPException(404, "草稿不存在")
    return {"item": item}


@router.delete("/drafts/{draft_id}", status_code=204, summary="删除新建小说草稿")
async def delete_novel_draft(draft_id: int, user: CurrentAccount, engine: Database):
    removed = await run_in_threadpool(draft_db.delete_draft, engine, user.id, draft_id)
    if not removed:
        raise HTTPException(404, "草稿不存在")
    return None


@router.post("/new-novel/projects", status_code=201,
             summary="新建小说：原子保存作品、模板引用与五阶段构造")
async def create_novel_from_wizard(payload: NovelWizardCreateRequest,
                                   user: CurrentAccount, engine: Database) -> dict:
    """新建小说一次性落库：项目、创作计划、模板引用、阶段构造、删草稿在同一事务内完成。"""
    from api import novel_crud_api
    from api.novel_tables import tables
    from db import creation_plans as creation_db
    from db.connection import legacy_json_columns
    from db.creation_plans import creation_plan
    from db.novel_creation_drafts import novel_creation_draft

    project_table = tables["novel_project"]
    values = payload.project.model_dump()
    values["account_id"] = user.id
    with transaction(engine) as connection:
        json_columns = legacy_json_columns(connection, "novel_project")
        result = connection.execute(project_table.insert().values(
            **novel_crud_api.storage_values(values, json_columns)))
        project_id = int(result.lastrowid)
        plan_result = connection.execute(creation_plan.insert().values(
            account_id=user.id, project_id=project_id, stage="world_seed",
            total_word_count=int(values.get("target_word_count") or 0),
            volume_ratio=values.get("volume_ratio") or "",
            template_refs=json.dumps(payload.template_refs.model_dump(mode="json"), ensure_ascii=False),
            stage_constructs=json.dumps(payload.stage_constructs.model_dump(mode="json"),
                                        ensure_ascii=False)))
        plan_id = int(plan_result.lastrowid)
        if payload.draft_id:
            connection.execute(delete(novel_creation_draft).where(
                novel_creation_draft.c.id == payload.draft_id,
                novel_creation_draft.c.account_id == user.id))
        row = connection.execute(select(project_table).where(
            project_table.c.id == project_id)).mappings().one()
        project_read = novel_crud_api.response_row(row, json_columns)
    plan = await run_in_threadpool(creation_db.get_plan, engine, user.id, plan_id)
    if not plan:
        raise HTTPException(404, "创作计划不存在")
    return {"project": project_read, "plan": CreationPlanReceipt(**plan).model_dump(mode="json")}


@router.post("/creation-suggest", summary="为新作品表单字段提供 AI 帮写内容")
async def creation_suggest(request: CreationSuggestRequest, user: CurrentAccount):
    from api.novel_writing_api import generate
    from api.writing_schemas import WritingInput
    from agents import writing_agents as agents

    context = {"field": request.field, "form": request.form}
    result = await generate(agents.CREATION_SUGGESTER, context,
                            WritingInput(model=request.model))
    return {"text": result.text}


class NovelCreationForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planning_type: Literal["short", "medium", "long"] = "medium"
    target_word_count: int = Field(default=0, ge=0, le=100_000_000)
    audience: Literal["male", "female", "neutral"] = "neutral"
    genres: list[str] = Field(min_length=1, max_length=10)
    tags: list[str] = Field(min_length=1, max_length=20)
    styles: list[str] = Field(min_length=1, max_length=20)
    perspective: Literal["first", "third"] = "third"
    chapters: int = Field(default=20, ge=1, le=50)
    worldview: str = Field(default="", max_length=5000)
    cheat: str = Field(default="", max_length=5000)
    main_plot: str = Field(min_length=1, max_length=20000)
    characters: str = Field(min_length=1, max_length=10000)
    synopsis: str = Field(min_length=1, max_length=3000)
    title: str = Field(min_length=1, max_length=150)
    requirements: str = Field(default="", max_length=5000)
    model: str | None = Field(default=None, max_length=40)


def creation_form_values(form: NovelCreationForm) -> tuple[WorldTemplate, dict[str, object]]:
    genre = "、".join(dict.fromkeys(form.genres))
    style = "、".join(dict.fromkeys(form.styles))
    audience = {"male": "男频", "female": "女频", "neutral": "无性别偏向"}[form.audience]
    perspective = "第一人称" if form.perspective == "first" else "第三人称"
    core = (form.synopsis or form.main_plot).strip()
    special = (form.cheat or form.worldview or core).strip()
    template = WorldTemplate(
        target_word_count=form.target_word_count,
        core_concept=core[:1000],
        special_feature=special[:1000],
        genre=genre[:80],
        tone=(f"{style}；{audience}；{perspective}" if style else f"{audience}；{perspective}")[:200],
        main_regions="、".join(dict.fromkeys(form.tags))[:500],
        allowed=form.worldview[:2000],
        power_core=form.cheat[:2000],
    )
    values = {
        "genre": genre or "综合",
        "setting": (form.worldview or form.synopsis)[:500],
        "power_system": form.worldview[:500],
        "cheat": form.cheat[:500] or "无",
        "protagonist": form.characters[:2000],
        "goal": form.main_plot[:500],
        "tone": (style or "由作品设定确定")[:200],
        "length": f"{form.target_word_count} 字" if form.target_word_count else "长篇",
        "creation_form": form.model_dump(mode="json"),
    }
    return template, values


@router.post("/from-form/tasks", status_code=202, summary="按作品创建表单新建小说")
async def start_novel_from_form(form: NovelCreationForm, user: CurrentAccount):
    template, values = creation_form_values(form)
    session_id = uuid4().hex
    state = ConversationState(account_id=user.id, values=values)
    _sessions[session_id] = state
    payload = template.model_dump(mode="json")

    async def operation():
        result = await _assistant.confirm(state, "development", form.model, payload, form.title)
        # 任务结果带上 persistence，前端才能从任务页直接打开作品并继续生成第一卷大纲。
        return {"result": result, "persistence": state.persistence, "warning": state.generation_error}

    return generation_jobs.store.start(
        account_id=user.id, key=f"worldbuilding:form:{session_id}", kind="worldbuilding",
        title="按创建表单生成小说", resource_id=session_id,
        request={"creation_form": form.model_dump(mode="json"), "world_template": payload,
                 "title": form.title, "model": form.model},
        operation=operation).summary()


@router.post("/from-template/tasks", status_code=202, summary="按结构化世界观模板新建小说")
async def start_novel_from_template(request: NovelFromTemplateRequest, user: CurrentAccount):
    try:
        template = WorldTemplate.model_validate(request.world_template)
    except ValidationError:
        raise HTTPException(422, "世界观模板字段不完整或格式不正确") from None
    missing = [label for label, value in (("核心概念", template.core_concept),) if not value.strip()]
    if missing:
        raise HTTPException(422, "世界观模板缺少：" + "、".join(missing))
    session_id = uuid4().hex
    values = {
        "genre": template.genre or "综合",
        "setting": f"{template.era}；{template.main_regions}",
        "power_system": template.power_core,
        "cheat": template.special_feature,
        "protagonist": "由当前世界观自动生成的男女主",
        "goal": f"在{template.core_concept}的世界中掌握核心规则并解决主要冲突",
        "tone": template.tone,
        "length": f"{template.target_word_count} 字" if template.target_word_count else "长篇",
        "target_word_count": template.target_word_count,
    }
    if template.target_word_count:
        values["first_volume_word_min"] = max(1, round(template.target_word_count * 0.15))
        values["first_volume_word_max"] = max(1, round(template.target_word_count * 0.20))
    state = ConversationState(account_id=user.id, values=values)
    _sessions[session_id] = state
    payload = template.model_dump(mode="json")

    async def operation():
        result = await _assistant.confirm(state, "development", request.model, payload, request.title)
        return {"result": result, "persistence": state.persistence, "warning": state.generation_error}

    return generation_jobs.store.start(
        account_id=user.id, key=f"worldbuilding:template:{session_id}", kind="worldbuilding",
        title="按世界观模板生成小说", resource_id=session_id,
        request={"world_template": request.world_template, "title": request.title, "model": request.model},
        operation=operation).summary()


@router.post("/world-template/parse/tasks", status_code=202, summary="后台 AI 拆解世界观文本")
async def parse_world_template_task(request: WorldTemplateParseRequest, user: CurrentAccount):
    async def operation():
        return {"template": await run_in_threadpool(_assistant.parse_world_template, request.text, request.model)}
    return generation_jobs.store.start(
        account_id=user.id, key=f"world-template:{uuid4().hex}", kind="world_template",
        title="AI 拆解世界观文本", operation=operation).summary()


@router.post("/world-template/parse", summary="把整段世界观文本拆解到模板字段")
async def parse_world_template(request: WorldTemplateParseRequest, user: CurrentAccount) -> dict:
    try:
        template = await run_in_threadpool(_assistant.parse_world_template, request.text, request.model)
    except WorldbuildingGenerationError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return {"template": template}


class PrefillRequest(BaseModel):
    """用热点选题推荐预填问答设定；只接受既有设定项。"""

    model_config = ConfigDict(extra="forbid")
    values: dict[str, str] = Field(default_factory=dict, max_length=8)


@router.post("/sessions")
def create_session(user: CurrentAccount) -> dict:
    session_id = uuid4().hex
    state = ConversationState(account_id=user.id)
    _sessions[session_id] = state
    return {"session_id": session_id, "message": _assistant.start(state), "values": state.values,
            "question": state.question, "outline_skill": skill_selection(None),
            "outline_theme": state.outline_theme}


@router.post("/sessions/{session_id}/messages")
async def send_message(session_id: str, request: MessageRequest, user: CurrentAccount) -> dict:
    state = _sessions.get(session_id)
    if state is None or state.account_id != user.id:
        raise HTTPException(404, "会话不存在或已过期")
    message = request.content.strip()
    if message in {"确认生成", "确认", "开始生成"}:
        try:
            result = await _assistant.confirm(state, request.outline_theme, request.model, request.world_template)
        except WorldbuildingGenerationError as exc:
            raise HTTPException(exc.status, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "message": "世界观与男女主已生成完成，请继续生成第一卷大纲。",
            "values": state.values,
            "result": result,
            "warning": state.generation_error,
            "persistence": state.persistence,
            "done": True,
            "question": state.question,
            "outline_skill": skill_selection(state.values.get("genre")),
            "outline_theme": state.outline_theme,
        }
    reply = _assistant.receive(state, message)
    return {"message": reply, "values": state.values, "done": state.result is not None,
            "question": state.question, "outline_skill": skill_selection(state.values.get("genre")),
            "outline_theme": state.outline_theme}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, user: CurrentAccount) -> dict:
    state = _sessions.get(session_id)
    if state is None or state.account_id != user.id:
        raise HTTPException(404, "会话不存在或已过期")
    return {
        "values": state.values,
        "question": state.question,
        "history": state.history,
        "result": state.result,
        "warning": state.generation_error,
        "persistence": state.persistence,
        "done": state.result is not None and not state.confirmation_lock.locked(),
        "outline_skill": skill_selection(state.values.get("genre")),
        "outline_theme": state.outline_theme,
    }


@router.post("/sessions/{session_id}/prefill", summary="用热点选题推荐预填基础设定")
def prefill_session(session_id: str, request: PrefillRequest, user: CurrentAccount) -> dict:
    state = _sessions.get(session_id)
    if state is None or state.account_id != user.id:
        raise HTTPException(404, "会话不存在或已过期")
    if state.result is not None or state.confirmation_lock.locked():
        raise HTTPException(409, "当前会话已开始生成，请先点击「开始新对话」")
    for key, value in request.values.items():
        if key not in SLOT_LABELS:
            raise HTTPException(422, f"未知的设定项：{key}")
        text = str(value).strip()
        if not text:
            continue
        if len(text) > 500:
            raise HTTPException(422, f"{SLOT_LABELS[key]}内容过长")
        state.values[key] = text
    message = _assistant.next_question(state)
    return {
        "message": message, "values": state.values, "question": state.question, "done": False,
        "outline_skill": skill_selection(state.values.get("genre")),
        "outline_theme": state.outline_theme,
    }


@router.post("/sessions/{session_id}/messages/stream")
async def stream_message(session_id: str, request: MessageRequest, user: CurrentAccount):
    state = _sessions.get(session_id)
    if state is None or state.account_id != user.id:
        raise HTTPException(404, "会话不存在或已过期")
    if request.content.strip() not in {"确认生成", "确认", "开始生成"}:
        raise HTTPException(400, "流式接口仅用于确认生成")
    if state.missing:
        raise HTTPException(400, "请先完成基础设定")
    return generation_response(lambda: send_message(session_id, request, user), message="正在连接模型，准备生成世界观…")


@router.post("/sessions/{session_id}/messages/tasks", status_code=202)
async def start_worldbuilding(session_id: str, request: MessageRequest, user: CurrentAccount):
    state = _sessions.get(session_id)
    if state is None or state.account_id != user.id:
        raise HTTPException(404, "会话不存在或已过期")
    if request.content.strip() not in {"确认生成", "确认", "开始生成"} or state.missing:
        raise HTTPException(400, "请先完成基础设定并确认生成")
    return generation_jobs.store.start(account_id=user.id, key=f"worldbuilding:{session_id}", kind="worldbuilding",
        title="生成世界观与大纲", resource_id=session_id,
        operation=lambda: send_message(session_id, request, user)).summary()
