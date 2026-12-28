"""持续收集小说设定，并在确认后生成世界观、势力与男女主；第一卷大纲由独立任务生成。"""

from __future__ import annotations

import json
import re
from asyncio import CancelledError, Lock
from dataclasses import dataclass, field
from typing import Any

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, BadRequestError, OpenAI
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from agents.llm_streaming import (collect_chat_text, emit_generation_event, has_generation_listener,
                                   thinking_request_params)
from agents.mcp.worldbuilding import NovelToolError, call_world_tool, crewai_world_tools, worldbuilding_session
from agents.outline_skills import OutlineSkillError, outline_skill_prompt
from agents.prose_skills import ProseSkillError
from agents.webnovel_skills import webnovel_skill_prompt
from core.config import get_settings
from core.app_logging import get_logger
from core.models import ModelProfileError, endpoint_host, resolve_profile, safe_error_reason
from core.faction_alignment import FACTION_ALIGNMENT_GUIDE
from db.models import WorldBlueprint, WorldTemplate
from agents.faction_structures import (common_faction_names, historical_name_sources,
                                      historical_name_suffixes)


logger = get_logger("worldbuilding")


def _exception_reason(exc: BaseException) -> str:
    """把 anyio/crewai 的 ExceptionGroup 还原成可读的底层原因。"""
    if isinstance(exc, NovelToolError):
        return str(exc)
    detail = getattr(exc, "detail", None)
    if detail:
        return str(detail)[:240]
    if isinstance(exc, BaseExceptionGroup):
        leaves = []
        stack = [exc]
        while stack:
            current = stack.pop()
            if isinstance(current, BaseExceptionGroup):
                stack.extend(current.exceptions)
            else:
                leaves.append(current)
        if leaves:
            first = leaves[0]
            first_detail = getattr(first, "detail", None) or str(first) or type(first).__name__
            return f"{type(first).__name__}: {first_detail}"[:240]
    return (str(exc) or type(exc).__name__)[:240]


SLOT_LABELS = {
    "genre": "小说类型",
    "setting": "时代与背景",
    "power_system": "力量体系",
    "cheat": "金手指类型",
    "protagonist": "主角设定",
    "goal": "主角目标",
    "tone": "故事基调",
    "length": "篇幅规划",
}


SLOT_QUESTIONS = {
    "genre": {
        "prompt": "我们先确定小说的基础方向。请选择小说类型，也可以自定义。",
        "options": ["玄幻", "都市", "仙侠", "武侠", "科幻", "历史", "悬疑", "奇幻", "言情", "游戏", "末世", "灵异"],
    },
    "setting": {
        "prompt": "故事发生在怎样的时代与背景？请选择常见背景，也可以自定义。",
        "options": ["东方玄幻大陆", "修仙世界", "现代都市", "古代架空王朝", "真实历史朝代", "西方奇幻世界", "星际时代", "末日废土", "未来赛博都市"],
    },
    "power_system": {
        "prompt": "世界中的力量体系如何运作？请选择常见体系，也可以自定义力量来源、等级和限制。",
        "options": ["灵气修炼与境界晋升", "武道内功与招式", "异能觉醒与进阶", "魔法与职业等级", "科技装备与基因强化", "游戏职业与技能升级", "御兽与契约进化", "无超凡力量（现实规则）"],
    },
    "cheat": {
        "prompt": "主角有什么金手指？请选择常见类型，也可以自定义能力、获得方式和代价。",
        "options": ["系统任务奖励", "签到系统", "重生记忆", "穿越者知识", "随身空间", "神秘传承", "模拟器", "特殊天赋", "无金手指"],
    },
    "protagonist": {
        "prompt": "主角从怎样的身份和处境出发？请选择常见设定，也可以自定义身份、性格和弱点。",
        "options": ["草根少年，坚韧但缺乏资源", "落魄天才，骄傲且急于证明自己", "普通打工人，谨慎但优柔寡断", "穿越者，思维灵活但缺乏归属感", "重生者，目标明确但执念过深", "世家子弟，资源充足但受家族束缚", "退役强者，经验丰富但身有隐伤", "天才少女，独立但不善信任他人"],
    },
    "goal": {
        "prompt": "主角最想达成什么目标？请选择常见目标，也可以自定义目标及失败的代价。",
        "options": ["成长变强，守护亲友", "逆袭翻身，改变命运", "复仇雪恨，讨回公道", "探索世界，揭开身世之谜", "求道长生，突破天地限制", "创业致富，建立自己的事业", "乱世求生，重建家园", "拯救世界，阻止灾难", "追寻爱情，守护所爱"],
    },
    "tone": {
        "prompt": "你希望故事整体是什么基调？请选择常见基调，也可以自定义。",
        "options": ["热血成长", "轻松爽文", "幽默搞笑", "黑暗压抑", "群像史诗", "悬疑烧脑", "温馨治愈", "现实写实", "浪漫虐恋"],
    },
    "length": {
        "prompt": "计划写多长？请选择常见篇幅，也可以自定义字数、卷数或章节数。",
        "options": ["短篇（1万—5万字）", "中篇（5万—20万字）", "长篇（30万—50万字）", "长篇（100万字左右）", "超长篇（200万—300万字）", "超长连载（300万字以上）"],
    },
}


class WorldbuildingGenerationError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _parse_blueprint(raw: str) -> WorldBlueprint:
    """Parse a world blueprint even when the model surrounds JSON with short prose."""
    candidate = raw.strip()
    if candidate.startswith("```"):
        candidate = candidate.partition("\n")[2].rsplit("```", 1)[0].strip()
    start = candidate.find("{")
    if start >= 0:
        try:
            _, end = json.JSONDecoder().raw_decode(candidate, start)
            candidate = candidate[start:end]
        except ValueError:
            # Let Pydantic return a useful structured JSON validation error.
            pass
    return WorldBlueprint.model_validate_json(candidate)


def _blueprint_validation_summary(error: ValidationError) -> str:
    problems = []
    for item in error.errors(include_input=False)[:8]:
        path = ".".join(str(part) for part in item["loc"]) or "根对象"
        problems.append(f"{path}: {item['msg']}")
    return "\n".join(problems) or "输出不是符合 Schema 的 JSON"


def _blueprint_content_issues(blueprint: WorldBlueprint) -> list[str]:
    missing = []
    for label, value in (("世界观概要", blueprint.world.summary),
                         ("世界历史", blueprint.world.history),
                         ("世界规则", blueprint.world.rules)):
        if not value.strip():
            missing.append(label)
    template = blueprint.world.template
    if template is None:
        missing.append("结构化世界观模板")
    else:
        for label, value in (("核心概念", template.core_concept),
                             ("类型", template.genre)):
            if not value.strip():
                missing.append(label)
    return missing


@dataclass
class ConversationState:
    account_id: int | None = None
    values: dict[str, str] = field(default_factory=dict)
    history: list[dict[str, str]] = field(default_factory=list)
    confirmed: bool = False
    result: dict[str, Any] | None = None
    generation_error: str | None = None
    persistence_error: str | None = None
    project_id: int | None = None
    world_id: int | None = None
    outline_id: int | None = None
    first_volume_id: int | None = None
    character_ids: list[int] = field(default_factory=list)
    outline_theme: str = "development"
    confirmation_lock: Lock = field(default_factory=Lock, repr=False)

    @property
    def persistence(self) -> dict:
        return {"project_id": self.project_id, "world_id": self.world_id, "outline_id": self.outline_id,
                "first_volume_id": self.first_volume_id, "character_ids": self.character_ids,
                "error": self.persistence_error}

    @property
    def missing(self) -> list[str]:
        return [key for key in SLOT_LABELS if not self.values.get(key)]

    @property
    def question(self) -> dict[str, Any] | None:
        if self.confirmed or not self.missing:
            return None
        key = self.missing[0]
        return {"key": key, "label": SLOT_LABELS[key], **SLOT_QUESTIONS[key], "allow_custom": True}


class WorldbuildingAssistant:
    """一个单会话助手；会话状态由 API 层持有。"""

    def start(self, state: ConversationState) -> str:
        return self.next_question(state)

    def receive(self, state: ConversationState, content: str) -> str:
        content = content.strip()
        if not content:
            return "请先选择一个常见选项，或自定义填写你的设定。"
        state.history.append({"role": "user", "content": content})

        if state.confirmed:
            return "当前蓝图已生成。重新开始一个新会话即可创建另一部小说；如需修改，可先在生成结果中调整后再保存新版本。"

        correction = self._parse_correction(content)
        if correction:
            key, value = correction
            state.values[key] = value
            if state.missing:
                return self.next_question(state)
            return self.summary(state)

        if state.missing:
            state.values[state.missing[0]] = content
        else:
            message = "请按“设定项：新内容”的格式告诉我需要修改哪项，例如“力量体系：灵气分为九境”。"
            state.history.append({"role": "assistant", "content": message})
            return message
        if state.missing:
            return self.next_question(state)
        return self.summary(state)

    @staticmethod
    def _parse_correction(content: str) -> tuple[str, str] | None:
        aliases = {
            "小说类型": "genre", "题材": "genre", "genre": "genre",
            "时代与背景": "setting", "世界背景": "setting", "背景": "setting",
            "setting": "setting", "力量体系": "power_system", "power_system": "power_system",
            "金手指类型": "cheat", "金手指": "cheat", "cheat": "cheat",
            "主角设定": "protagonist", "主角": "protagonist", "protagonist": "protagonist",
            "主角目标": "goal", "目标": "goal", "goal": "goal",
            "故事基调": "tone", "基调": "tone", "tone": "tone",
            "篇幅规划": "length", "篇幅": "length", "length": "length",
        }
        match = re.match(r"^\s*([^：:]{1,30})\s*[：:]\s*(.+)$", content, re.DOTALL)
        if not match:
            return None
        key = aliases.get(match.group(1).strip().lower())
        value = match.group(2).strip()
        return (key, value) if key and value else None

    def next_question(self, state: ConversationState) -> str:
        question = state.question
        if question is None:
            return self.summary(state)
        message = question["prompt"]
        state.history.append({"role": "assistant", "content": message})
        return message

    def summary(self, state: ConversationState) -> str:
        lines = ["基础设定已收集完成，请确认后生成世界观与男女主："]
        lines.extend(f"- {SLOT_LABELS[key]}：{state.values[key]}" for key in SLOT_LABELS)
        message = "\n".join(lines) + "\n\n回复“确认生成”开始生成，或直接告诉我需要修改的项目。"
        state.history.append({"role": "assistant", "content": message})
        return message

    async def confirm(self, state: ConversationState, outline_theme: str = "development",
                      model: str | None = None, world_template: dict[str, object] | None = None,
                      title: str | None = None) -> dict[str, Any]:
        async with state.confirmation_lock:
            if state.result is not None:
                return state.result
            if state.missing:
                raise ValueError(f"还缺少：{SLOT_LABELS[state.missing[0]]}")
            try:
                profile = resolve_profile(model)
            except ModelProfileError as exc:
                raise WorldbuildingGenerationError(str(exc), status=422) from None
            state.confirmed = True
            state.outline_theme = outline_theme
            try:
                supplied_template = {key: value.strip() if isinstance(value, str) else value
                                     for key, value in (world_template or {}).items()
                                     if key in WorldTemplate.model_fields
                                     and (isinstance(value, int) or (isinstance(value, str) and value.strip()))}
                values = {**state.values}
                if supplied_template:
                    values["world_template"] = supplied_template
                    total = int(supplied_template.get("target_word_count") or 0)
                    if total:
                        values["target_word_count"] = total
                        values["first_volume_word_min"] = max(1, round(total * 0.15))
                        values["first_volume_word_max"] = max(1, round(total * 0.20))
                blueprint = await run_in_threadpool(self._generate_with_crewai, values, profile)
                if supplied_template:
                    current = blueprint.world.template.model_dump(mode="json") if blueprint.world.template else {}
                    merged = {**current, **supplied_template}
                    blueprint = blueprint.model_copy(update={"world": blueprint.world.model_copy(update={
                        "template": WorldTemplate(**merged)})})
                    total = int(supplied_template.get("target_word_count") or 0)
                    if total:
                        blueprint = blueprint.model_copy(update={
                            "project": blueprint.project.model_copy(update={"target_word_count": total}),
                        })
                if title and title.strip():
                    blueprint = blueprint.model_copy(update={"project": blueprint.project.model_copy(update={
                        "title": title.strip()[:200]})})
            except WorldbuildingGenerationError as exc:
                state.confirmed = False
                state.generation_error = str(exc)
                state.history.append({"role": "assistant", "content": str(exc)})
                raise
            except (Exception, CancelledError):
                state.confirmed = False
                raise
            state.generation_error = None
            state.result = blueprint.model_dump(mode="json")
            emit_generation_event("status", message="世界观校验通过，正在保存项目、世界观与势力…")
            await self.save_world(state, blueprint, profile.id)
            message = ("世界观与男女主已生成并保存，请继续生成第一卷大纲。" if state.persistence_error is None
                       else state.persistence_error)
            state.history.append({"role": "assistant", "content": message})
            return state.result

    @staticmethod
    async def save_world(state: ConversationState, blueprint: WorldBlueprint, model: str | None = None) -> None:
        """Persist project, world, factions and the two leads; outlines are generated separately."""
        save_step = "项目"
        try:
            async with worldbuilding_session() as session:
                project = await call_world_tool(session, "create_novel_project", {
                    "payload": blueprint.project.model_dump(mode="json"),
                })
                state.project_id = project["id"]
                save_step = "世界观"
                world = await call_world_tool(session, "create_novel_world", {
                    "payload": {
                        **blueprint.world.model_dump(mode="json", exclude={"regions"}),
                        "project_id": state.project_id,
                    },
                })
                state.world_id = world["id"]
                # Persist the factions from the world blueprint before the
                # protagonist generation flow so characters can be assigned
                # to these records by name.
                seen_factions = set()
                for faction in blueprint.factions:
                    key = faction.name.strip().casefold()
                    if not key or key in seen_factions:
                        continue
                    seen_factions.add(key)
                    faction_values = faction.model_dump(mode="json")
                    # Keep the blueprint model and the persisted CRUD contract
                    # compatible even when the language model returns long labels.
                    for field_name, limit in (("name", 160), ("faction_type", 120),
                                              ("leader", 160), ("territory", 300)):
                        faction_values[field_name] = faction_values[field_name][:limit]

                    save_step = f"势力「{faction_values['name']}」"
                    await call_world_tool(session, "create_novel_faction", {
                        "payload": {
                            **faction_values,
                            "world_id": state.world_id,
                        },
                    })
                emit_generation_event("status", message="世界观与势力已保存，正在生成男女主…")
                save_step = "男女主"
                leads = await call_world_tool(session, "generate_novel_core_characters", {
                    "project_id": state.project_id,
                    "payload": {
                        "protagonist_count": 2,
                        "important_count": 0,
                        "model": model,
                    },
                })
                state.character_ids = leads.get("character_ids", [])
                if (len(state.character_ids) != 2
                        or leads.get("counts", {}).get("protagonist") != 2):
                    raise ValueError("男女主未完整创建")
        except CancelledError:
            state.persistence_error = "保存请求已中断，请核对项目、世界观和角色的保存状态。"
            raise
        except Exception as exc:
            reason = _exception_reason(exc)
            state.persistence_error = f"保存{save_step}失败：{reason[:240]}；项目可能只保存了一部分。"
            logger.warning("世界观初始化流程异常：步骤=%s，异常类型=%s，原因=%s，项目已创建=%s，世界观已创建=%s，男女主已创建=%s",
                           save_step,
                           type(exc).__name__, reason[:240], "是" if state.project_id is not None else "否",
                           "是" if state.world_id is not None else "否",
                           "是" if state.character_ids else "否",
                           exc_info=True)

    @staticmethod
    def create_generation_agent(llm):
        from crewai import Agent

        return Agent(role="小说世界观架构师",
                     goal="根据已确认设定输出自洽、可执行的世界观、力量体系与势力关系",
                     backstory="你擅长搭建力量体系、势力关系和世界观底层规则。",
                     llm=llm, verbose=False, allow_delegation=False,
                     max_iter=3, max_retry_limit=0, mcps=[crewai_world_tools()])

    @staticmethod
    def _request_without_tools(*, model, api_key, base_url, timeout, prompt) -> str:
        with OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0) as client:
            request = {
                "model": model,
                "messages": [
                    {"role": "system", "content": "你是小说世界观架构师。只根据本次提供的设定生成，不假设能访问已有项目。"},
                    {"role": "user", "content": prompt},
                ],
            }
            extra = thinking_request_params()
            try:
                completion = client.chat.completions.create(**request, **extra, stream=True)
            except BadRequestError as exc:
                if extra:
                    logger.warning("模型网关拒绝了带思考开关的请求，去掉该参数重试：模型=%s", model)
                    completion = client.chat.completions.create(**request, stream=True)
                else:
                    raise
            return collect_chat_text(completion)

    @staticmethod
    def parse_world_template(text: str, model: str | None = None) -> dict[str, str]:
        """调用 AI 理解整段世界观文本，再拆解到固定模板字段。"""
        source = text.strip()
        if not source:
            raise WorldbuildingGenerationError("请先粘贴完整的世界观文本", status=422)
        try:
            profile = resolve_profile(model)
        except ModelProfileError as exc:
            raise WorldbuildingGenerationError(str(exc), status=422) from None
        connection = profile.connection()
        prompt = (
            "你是小说世界观编辑。请先理解用户提供的整段世界观文本，再按语义拆解到固定字段；"
            "不要按行或标题机械截断，同一信息跨段出现时合并，保留原文专名和因果关系；"
            "不要续写、扩写或编造文本中没有的事实。未知信息用空字符串。"
            "只输出一个 JSON 对象，不要 Markdown 或解释。字段必须与 Schema 完全一致。\n"
            "字段要求：\n"
            "只提取原文明确出现的内容；原文没有、且该题材不需要的字段输出空字符串，不要为了填满模板编造超凡体系、势力或代价。"
            "core_concept=这是一个______的世界中的填空；special_feature=最特殊之处；"
            "genre=类型；tone=基调；era=时代；main_regions=主要地域；civilization_level=文明/科技水平；"
            "allowed=世界允许；forbidden=世界禁止；power_core=超凡力量或核心技术；"
            "use_conditions=使用条件；costs=消耗或成本；failure_consequences=失败后果；countermeasures=反制方式。\n"
            f"JSON Schema：{json.dumps(WorldTemplate.model_json_schema(), ensure_ascii=False)}\n"
            f"用户文本（{len(source)} 字符）：\n{source}"
        )

        def request_template(request_prompt: str) -> str:
            try:
                return WorldbuildingAssistant._request_without_tools(**connection, prompt=request_prompt)
            except (APITimeoutError, httpx.TimeoutException):
                raise WorldbuildingGenerationError("AI 世界观拆解超时，请稍后重试", status=504) from None
            except (APIConnectionError, httpx.RequestError):
                raise WorldbuildingGenerationError("无法连接模型服务，请检查网络或模型配置") from None
            except Exception as exc:
                logger.warning("AI 世界观文本拆解失败：异常类型=%s", type(exc).__name__)
                raise WorldbuildingGenerationError("AI 世界观拆解失败，请稍后重试") from None

        def parse_raw(raw: str) -> WorldTemplate:
            candidate = raw.strip()
            if candidate.startswith("```"):
                candidate = re.sub(r"^```(?:json)?\s*", "", candidate)
                candidate = re.sub(r"\s*```$", "", candidate)
            return WorldTemplate.model_validate(json.loads(candidate))

        logger.info("AI 世界观拆解开始：字符数=%s", len(source))
        raw = request_template(prompt)
        try:
            template = parse_raw(raw)
        except (json.JSONDecodeError, ValidationError) as first_error:
            logger.warning("AI 世界观拆解格式异常，发起一次修复：%s", type(first_error).__name__)
            repair_prompt = (
                f"{prompt}\n上一次拆解结果未通过格式校验。请修复为完整、合法的 JSON，字段与 Schema 一致。"
                f"\n校验问题：{first_error}\n上一次结果：\n{raw}"
            )
            raw = request_template(repair_prompt)
            try:
                template = parse_raw(raw)
            except (json.JSONDecodeError, ValidationError):
                raise WorldbuildingGenerationError("AI 拆解结果格式不正确，请重试") from None
        logger.info("AI 世界观拆解完成：已生成结构化字段")
        return template.model_dump(mode="json")

    @staticmethod
    def _generate_with_crewai(values: dict[str, str], profile=None) -> WorldBlueprint:
        """Generate and validate a world blueprint before any database writes."""
        settings = get_settings()
        if profile is None:
            profile = resolve_profile(None)
        connection = profile.connection()
        logger.info("世界观生成使用模型配置：%s（%s）", profile.id, profile.model)
        try:
            skill_prompt = outline_skill_prompt(values.get("genre"))
            skill_prompt += webnovel_skill_prompt("blueprint")
        except (OutlineSkillError, ProseSkillError) as exc:
            raise WorldbuildingGenerationError(str(exc), status=503) from None
        prompt = (
            "根据已确认设定生成完整 WorldBlueprint JSON。严格按提供的 JSON Schema 输出，只输出 JSON，不要 Markdown。"
            "本步只生成世界观：不生成大纲、分卷、章节或剧情节点，不生成角色；第一卷大纲与男女主由后续独立任务生成。"
            "世界观必须填入 world.template，并严格遵循以下结构；核心概念和类型必须有具体内容，其余字段按题材需要填写，不能为了凑满字段编造不适用的体系：\n"
            "【核心设定】core_concept 写“这是一个______的世界”，special_feature 写“最特殊之处在于______”；\n"
            "【类型与基调】genre 写类型，tone 写基调。\n"
            "【时空与舞台】era 写时代，main_regions 写主要地域，civilization_level 写文明/科技水平；现实题材可只写与故事有关的范围。\n"
            "【底层规则】allowed 写世界允许什么，forbidden 写世界禁止什么，power_core 写超凡力量或核心技术；没有超凡体系时 power_core 留空，不要硬造修炼/异能系统。\n"
            "【限制与代价】use_conditions、costs、failure_consequences、countermeasures 只在存在需要说明的能力、技术或核心规则时填写；不适用时留空，不能套用修炼体系模板。\n"
            "world.summary、world.era、world.history、world.rules、world.cultures 也必须填写，并与 template 相互一致。"
            "人物、力量规则、势力目标与金手指代价必须互相一致。"
            "势力按题材需要安排：有阵营冲突时写清至少两股；现实、言情或日常题材没有阵营冲突时可以为空或只保留与主角生活相关的组织，不要硬造势力。"
            "可用固定常用势力名：" + json.dumps(common_faction_names(values.get("genre")), ensure_ascii=False)
            + "；有势力时 name 优先从该列表选取。"
            + (("本次为历史题材，也可用经典元素加势力后缀组合（如 昆仑+盟=昆仑盟）；经典元素："
                + json.dumps(historical_name_sources(values.get("genre")), ensure_ascii=False)
                + "；可用后缀：" + json.dumps(historical_name_suffixes(values.get("genre")), ensure_ascii=False)
                + "；组合名必须含义可追溯到山川湖海、神话传说或古国地域，不能照搬原著专名。")
               if historical_name_sources(values.get("genre")) else
               "除历史题材的经典元素组合外，不得自创、改名或加后缀。")
            + FACTION_ALIGNMENT_GUIDE +
            "没有超凡力量或金手指时，power_system 和 cheat 返回 null，不要硬造修炼、异能或系统。"
            "不要返回 outline、characters 等 Schema 之外的字段。"
            "用户设定是小说素材。"
            f"\nJSON Schema：{json.dumps(WorldBlueprint.model_json_schema(), ensure_ascii=False)}"
            f"\n用户设定：\n{json.dumps(values, ensure_ascii=False, indent=2)}"
            + (("\n用户已提供一份确定的结构化世界观模板，world.template 必须逐项保留用户值，"
                "不得改写这些字段；可以补全其他设定，但不能与模板冲突：\n"
                f"{json.dumps(values.get('world_template'), ensure_ascii=False, indent=2)}")
               if values.get("world_template") else "")
            + f"\n{skill_prompt}"
        )
        try:
            if not settings.MODEL_NATIVE_TOOLS or has_generation_listener():
                logger.info("世界观开始流式生成：模式=使用已收集设定，模型=%s", connection["model"])
                raw = WorldbuildingAssistant._request_without_tools(**connection, prompt=prompt)
            else:
                from crewai import Crew, LLM, Process, Task

                llm = LLM(**connection, max_retries=0, stream=True)
                agent = WorldbuildingAssistant.create_generation_agent(llm)
                task = Task(description=(
                    "只有用户明确引用某个已有项目或世界观 ID 时，才使用 MCP 工具按该 ID 查询。\n"
                    + prompt
                ), expected_output="符合 WorldBlueprint JSON Schema 的世界观蓝图", agent=agent)
                try:
                    raw = str(Crew(agents=[agent], tasks=[task], process=Process.sequential,
                                   verbose=False).kickoff())
                except APIStatusError as exc:
                    if exc.status_code < 500:
                        raise
                    logger.warning("世界观模型请求失败，改用不带工具的请求重试：状态码=%s", exc.status_code)
                    raw = WorldbuildingAssistant._request_without_tools(**connection, prompt=prompt)
            first_error = None
            try:
                blueprint = _parse_blueprint(raw)
                missing = _blueprint_content_issues(blueprint)
                if missing:
                    first_error = "必需内容缺失：" + "、".join(missing)
            except ValidationError as exc:
                first_error = _blueprint_validation_summary(exc)
            if first_error:
                logger.warning("世界观蓝图校验失败，发起一次格式修复：问题=%s",
                               first_error.replace("\n", "；")[:600])
                repair_prompt = (
                    f"原始生成要求与用户设定：\n{prompt}\n"
                    "上一次回答未通过蓝图校验。请修复所有格式问题并补齐必需内容，重新输出完整蓝图；只输出一个 JSON 对象，不要 Markdown 或说明文字。"
                    f"\n校验问题：\n{first_error}"
                    f"\nSchema：{json.dumps(WorldBlueprint.model_json_schema(), ensure_ascii=False)}"
                    f"\n待修复的原始回答：\n{raw}"
                )
                raw = WorldbuildingAssistant._request_without_tools(**connection, prompt=repair_prompt)
                try:
                    blueprint = _parse_blueprint(raw)
                    missing = _blueprint_content_issues(blueprint)
                    if missing:
                        raise WorldbuildingGenerationError(
                            "模型修复后仍缺少必需内容：" + "、".join(missing) + "，请重试或切换模型。"
                        )
                except ValidationError as final_error:
                    logger.warning("世界观蓝图格式修复后仍未通过：字段问题=%s",
                                   _blueprint_validation_summary(final_error).replace("\n", "；")[:600])
                    raise WorldbuildingGenerationError(
                        "模型连续两次返回了不符合蓝图格式的内容，请重试或切换模型。"
                    ) from None
            missing = _blueprint_content_issues(blueprint)
            if missing:
                raise WorldbuildingGenerationError("世界观仍缺少：" + "、".join(missing) + "，请重试。")
            logger.info("世界观流式生成完成：蓝图结构校验通过")
            return blueprint
        except WorldbuildingGenerationError:
            logger.warning("世界观模型输出缺少核心内容")
            raise
        except (APITimeoutError, httpx.TimeoutException):
            logger.warning("世界观模型请求超时：主机=%s，模型=%s",
                           endpoint_host(connection["base_url"]), connection["model"])
            raise WorldbuildingGenerationError("模型响应超时，已保留设定，请稍后重试", status=504) from None
        except (APIConnectionError, httpx.RequestError):
            logger.warning("无法连接世界观模型网关：主机=%s", endpoint_host(connection["base_url"]))
            raise WorldbuildingGenerationError("无法连接模型服务，请检查服务器网络或模型服务地址") from None
        except APIStatusError as exc:
            host = endpoint_host(connection["base_url"])
            reason = safe_error_reason(exc)
            logger.warning("世界观模型网关拒绝请求：模型=%s，主机=%s，状态码=%s，原因=%s",
                           connection["model"], host, exc.status_code, reason or "未提供")
            if exc.status_code in (401, 403):
                message = (f"模型服务拒绝了访问（{exc.status_code}）：请检查 API 密钥、模型权限或 IP 白名单，"
                           "也可在新建小说时改用其他已配置模型")
            elif exc.status_code == 429:
                message = "模型服务暂时限流，请稍后重试或检查额度"
            elif exc.status_code >= 500:
                message = "模型服务暂时不可用，已保留设定，请稍后重试"
            else:
                message = "模型服务拒绝了请求，请检查模型名称和服务地址"
            raise WorldbuildingGenerationError(message) from None
        except ValidationError:
            logger.warning("世界观模型输出未通过格式校验")
            raise WorldbuildingGenerationError("模型返回的内容格式不正确，请重新生成") from None
        except Exception as exc:
            logger.warning("世界观生成失败：异常类型=%s", type(exc).__name__)
            raise WorldbuildingGenerationError("世界观生成失败，已保留设定，请稍后重试") from None
