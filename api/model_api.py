"""可选的模型配置清单与账号主模型设置。

只返回配置完整（密钥、地址、模型名都存在）的档案；密钥不会下发。
每个账号可设置自己的主模型，未设置或已不可用时回退系统默认模型。
"""

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import update

from api.account_api import CurrentAccount
from api.database import Database, transaction
from core.models import available_profiles, default_profile_id
from db.accounts import account


router = APIRouter(prefix="/models", tags=["模型"])


class DefaultModelPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(default=None, max_length=40)


def _options(user) -> dict:
    profiles = available_profiles()
    valid_ids = {profile.id for profile in profiles}
    system_default = default_profile_id()
    saved = (getattr(user, "default_model", None) or "").strip()
    account_default = saved if saved in valid_ids else None
    return {
        "items": [profile.public() for profile in profiles],
        "default": account_default or system_default,
        "system_default": system_default,
        "account_default": account_default,
    }


@router.get("", summary="查询可用的模型配置与当前账号主模型")
def list_models(user: CurrentAccount) -> dict:
    return _options(user)


@router.put("/default", summary="设置当前账号的主模型")
def set_default_model(payload: DefaultModelPayload, user: CurrentAccount, engine: Database,
                      response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    value = (payload.model or "").strip()
    if value.lower() in {"", "default"}:
        value = None
    if value is not None and value not in {profile.id for profile in available_profiles()}:
        raise HTTPException(422, "所选模型不存在或未配置，请重新选择")
    with transaction(engine) as connection:
        connection.execute(update(account).where(account.c.id == user.id).values(default_model=value))
    updated = user.model_copy(update={"default_model": value}) if hasattr(user, "model_copy") else user
    return _options(updated)
