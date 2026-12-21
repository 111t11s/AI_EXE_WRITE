"""模型列表与非敏感连接配置；API 密钥仍从环境变量读取。"""

from typing import Any

from core.config import get_settings


# 2026-12-21 实测：这些档位在携带 enable_thinking=true 时会返回思考内容。
THINKING_CAPABLE_MODELS = frozenset({
    "DEEPSEEK_FLASH",
    "DEEPSEEK_PRO",
    "gemini-4-neon",
    "grok-4.7",
    "grok-4.6",
    "QWEN_3.8_FLASH",
    "GLM_5.4",
})


class ModelConfig:
    """集中定义可选模型，并从 Settings 注入各服务的密钥。"""

    def __init__(self):
        self.settings = get_settings()
        self.model_dict = self.get_model()

    def _setting(self, name: str, fallback: str = "") -> str:
        value = getattr(self.settings, name, None)
        if not value and fallback:
            value = getattr(self.settings, fallback, "")
        return value.get_secret_value() if hasattr(value, "get_secret_value") else str(value or "")

    def get_model(self) -> dict[str, dict[str, Any]]:
        """合并各服务的模型清单，``main_model`` 标记唯一默认模型。"""
        models = {
            **self.set_deepsee_model(),
            **self.set_gpt_model(),
            **self.set_loonlink_gemini_model(),
            **self.set_loonlink_claude_model(),
            **self.set_loonlink_grok_model(),
            **self.set_qwen_model()
        }
        if sum(bool(model["main_model"]) for model in models.values()) != 1:
            raise ValueError("模型清单必须且只能有一个 main_model")
        for key, model in models.items():
            model["thinking"] = key in THINKING_CAPABLE_MODELS
        return models

    def set_deepsee_model(self) -> dict[str, dict[str, Any]]:
        api_key = self._setting("DEEPSEEK_API_KEY")
        base_url = self._setting("DEEPSEEK_BASE_URL")
        return {
            "DEEPSEEK_FLASH": {
                "label": "DeepSeek Flash",
                "base_url": base_url,
                "model_name": "deepseek-flash",
                "api_key": api_key,
                "main_model": True,
            },
            "DEEPSEEK_PRO": {
                "label": "DeepSeek Pro",
                "base_url": base_url,
                "model_name": "deepseek-v4-pro",
                "api_key": api_key,
                "main_model": False,
            },
        }

    def set_gpt_model(self) -> dict[str, dict[str, Any]]:
        api_key = self._setting("GPT_API_KEY", "API_KEY")
        base_url = self._setting("GPT_BASE_URL")
        return {
            "GPT_6LUNA": {
                "label": "GPT 6 Luna",
                "base_url": base_url,
                "model_name": "gpt-6-luna",
                "api_key": api_key,
                "main_model": False,
            },
            "GPT_6_SOL": {
                "label": "GPT 6 Sol",
                "base_url": base_url,
                "model_name": "gpt-6-sol",
                "api_key": api_key,
                "main_model": False,
            },
            "GPT_6.1_SOL": {
                "label": "GPT 6.1 Sol",
                "base_url": base_url,
                "model_name": "gpt-6.1-sol",
                "api_key": api_key,
                "main_model": False,
            },
            "GPT_6_ASTRA": {
                "label": "GPT 6 Astra",
                "base_url": base_url,
                "model_name": "gpt-6-astra",
                "api_key": api_key,
                "main_model": False,
            },
        }

    def set_qwen_model(self) -> dict[str, dict[str, Any]]:
        api_key = self._setting("QWEN_API_KEY")
        base_url = self._setting("QWEN_BASE_URL")
        return {
            "QWEN_3.8_FLASH": {
                "label": "QWEN 3.8 Flash",
                "base_url": base_url,
                "model_name": "qwen3.8-flash",
                "api_key": api_key,
                "main_model": False,
            },
            "GLM_5.4":{
                "label": "QWEN 5.4 GLM",
                "base_url": base_url,
                "model_name": "glm-5.4",
                "api_key": api_key,
                "main_model": False,
            }
        }

    def set_loonlink_gemini_model(self) -> dict[str, dict[str, Any]]:
        api_key = self._setting("LOONLINK_GEMINI_API_KEY")
        base_url = self._setting("LOONLINK_BASE_URL")
        return {
            "GEMINI_4_CARBON": {
                "label": "GEMINI_4_CARBON",
                "base_url": base_url,
                "model_name": "gemini-4-carbon",
                "api_key": api_key,
                "main_model": False,
            },
            "GEMINI_4_hydrogen":{
                "label": "GEMINI_4_hydrogen",
                "base_url": base_url,
                "model_name": "gemini-4-hydrogen",
                "api_key": api_key,
                "main_model": False,
            },
            "gemini-4-neon":{
                "label": "GEMINI_4_neon",
                "base_url": base_url,
                "model_name": "gemini-4-neon",
                "api_key": api_key,
                "main_model": False,
            }
        }

    def set_loonlink_grok_model(self) -> dict[str, dict[str, Any]]:
        api_key = self._setting("LOONLINK_GROK_API_KEY")
        base_url = self._setting("LOONLINK_BASE_URL")
        return {
            "grok-4.7":{
                "label": "GROK 4.7",
                "base_url": base_url,
                "model_name": "grok-4.7",
                "api_key": api_key,
                "main_model": False,
            },
            "grok-4.6":{
                "label": "GROK 4.6",
                "base_url": base_url,
                "model_name": "grok-4.6",
                "api_key": api_key,
                "main_model": False,
            }
        }

    def set_loonlink_claude_model(self) -> dict[str, dict[str, Any]]:
        api_key = self._setting("LOONLINK_CLAUDE_API_KEY")
        base_url = self._setting("LOONLINK_BASE_URL")
        return {
            "claude-sonnet-5-5":{
                "label": "CLAUDE SONNET 5-5",
                "base_url": base_url,
                "model_name": "claude-sonnet-5-5",
                "api_key": api_key,
                "main_model": False,
            },
            "claude-sonnet-5":{
                "label": "CLAUDE SONNET 5",
                "base_url": base_url,
                "model_name": "claude-sonnet-5",
                "api_key": api_key,
                "main_model": False,
            },
            "claude-haiku-5-5":{
                "label": "CLAUDE HAIKU 5-5",
                "base_url": base_url,
                "model_name": "claude-haiku-5-5",
                "api_key": api_key,
                "main_model": False,
            }
        }
