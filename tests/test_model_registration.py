"""Claude/Grok 的 Loonlink 档案必须进入统一模型清单。"""

from types import SimpleNamespace

from core import model_config


def test_loonlink_claude_and_grok_are_registered(monkeypatch):
    settings = SimpleNamespace(
        DEEPSEEK_API_KEY="deep-key", DEEPSEEK_BASE_URL="https://deep.test/v1",
        GPT_API_KEY="gpt-key", GPT_BASE_URL="https://gpt.test/v1",
        QWEN_API_KEY="qwen-key", QWEN_BASE_URL="https://qwen.test/v1",
        LOONLINK_GEMINI_API_KEY="gemini-key", LOONLINK_CLAUDE_API_KEY="claude-key",
        LOONLINK_GROK_API_KEY="grok-key", LOONLINK_BASE_URL="https://loon.test/v1",
    )
    monkeypatch.setattr(model_config, "get_settings", lambda: settings)

    models = model_config.ModelConfig().get_model()

    assert len(models) == 16
    assert models["claude-sonnet-5-5"]["api_key"] == "claude-key"
    assert models["claude-haiku-5-5"]["base_url"] == "https://loon.test/v1"
    assert models["grok-4.7"]["api_key"] == "grok-key"
    assert models["grok-4.6"]["model_name"] == "grok-4.6"
    assert models["DEEPSEEK_FLASH"]["thinking"] is True
    assert models["gemini-4-neon"]["thinking"] is True
    assert models["GPT_6LUNA"]["thinking"] is False
    assert models["claude-sonnet-5-5"]["thinking"] is False
    assert models["GEMINI_4_CARBON"]["thinking"] is False
    assert [key for key, item in models.items() if item["main_model"]] == ["DEEPSEEK_FLASH"]
