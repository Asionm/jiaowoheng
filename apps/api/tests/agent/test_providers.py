import os

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.modules.agent.application.service import current_status
from app.modules.agent.domain.models import MessageInput
from app.modules.agent.infrastructure.provider import (
    FALLBACK_NOTE,
    AutoRouteProvider,
    LocalRulesProvider,
    ModelUnavailable,
    OpenJiuwenProvider,
    build_react_agent,
    default_provider,
    pick_tier,
    provider_for_tier,
)


@pytest.fixture(autouse=True)
def _clean_llm_env(monkeypatch):
    """隔离本机真实 LLM 环境变量，保证分层配置测试确定性。"""
    for key in [k for k in os.environ if k.startswith("LLM")]:
        monkeypatch.delenv(key, raising=False)


def configure_llm(**overrides):
    settings = Settings()
    values = {
        "llm_api_key": "test-key",
        "llm_base_url": "https://model.example/v1",
        "llm_model": "test-model",
        **overrides,
    }
    for key, value in values.items():
        object.__setattr__(settings, key, value)
    return settings


class FakeAgent:
    card_id = "fake"


def fake_agent_factory(settings, context, tier=None):
    fake_agent_factory.context = context
    fake_agent_factory.settings = settings
    fake_agent_factory.tier = tier
    return FakeAgent()


def fake_runner(result: dict | Exception):
    def run(agent, content):
        fake_runner.content = content
        if isinstance(result, Exception):
            raise result
        assert isinstance(agent, FakeAgent)
        return result

    return run


ANSWER = {"output": "  模型回复  ", "result_type": "answer"}


def test_default_provider_stays_on_rules_without_env():
    provider = default_provider(Settings())
    assert isinstance(provider, LocalRulesProvider)


def test_default_provider_uses_model_when_env_complete():
    provider = default_provider(configure_llm())
    assert isinstance(provider, AutoRouteProvider)


@pytest.mark.parametrize("missing", ["llm_api_key", "llm_base_url", "llm_model"])
def test_partial_configuration_is_not_silent(missing):
    settings = configure_llm(**{missing: ""})
    assert settings.llm_enabled is False
    assert isinstance(default_provider(settings), LocalRulesProvider)


def test_openjiuwen_provider_returns_model_answer():
    provider = OpenJiuwenProvider(
        configure_llm(), agent_factory=fake_agent_factory, runner=fake_runner(ANSWER)
    )
    context = {
        "authorized": True,
        "summary": "近七天共 2 条记录",
        "history": [
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好！"},
            {"role": "user", "content": "回顾最近的记录"},
        ],
    }
    assert provider.reply("回顾最近的记录", context) == "模型回复"
    assert fake_runner.content == "回顾最近的记录"


def test_react_agent_prompt_injects_summary_and_history():
    from openjiuwen.core.foundation.llm import ModelClientConfig
    from openjiuwen.core.single_agent import ReActAgentConfig

    settings = configure_llm(llm_provider="DashScope", llm_max_iterations=4)
    agent = build_react_agent(settings, {"authorized": False, "summary": "", "history": []})
    config = agent.config
    assert isinstance(config, ReActAgentConfig)
    assert config.max_iterations == 4
    assert config.on_max_iterations == "final_answer"
    assert config.model_config_obj.model_name == "test-model"
    assert isinstance(config.model_client_config, ModelClientConfig)
    assert config.model_client_config.api_key == "test-key"
    assert config.model_client_config.api_base == "https://model.example/v1"
    assert config.model_client_config.client_provider == "DashScope"
    assert config.model_client_config.timeout == settings.llm_timeout_seconds


def test_system_prompt_declares_honesty_rules():
    from app.modules.agent.infrastructure.provider import _system_prompt

    locked = _system_prompt({"authorized": False, "summary": "", "history": []})
    assert "数据授权" in locked
    assert "不能声称" in locked
    authorized = _system_prompt(
        {
            "authorized": True,
            "summary": "近七天 3 条记录",
            "history": [
                {"role": "user", "content": "第一条"},
                {"role": "assistant", "content": "回答"},
            ],
        }
    )
    assert "近七天 3 条记录" in authorized
    assert "用户：第一条" in authorized


def test_openjiuwen_provider_raises_on_endpoint_error():
    provider = OpenJiuwenProvider(
        configure_llm(),
        agent_factory=fake_agent_factory,
        runner=fake_runner(RuntimeError("connection refused")),
    )
    with pytest.raises(ModelUnavailable):
        provider.reply("你好", {"authorized": False, "summary": "", "history": []})


def test_openjiuwen_provider_raises_on_non_answer_result():
    for bad in [
        {"output": "", "result_type": "answer"},
        {"output": "部分输出", "result_type": "error", "termination_reason": "max_iterations"},
    ]:
        provider = OpenJiuwenProvider(
            configure_llm(), agent_factory=fake_agent_factory, runner=fake_runner(bad)
        )
        with pytest.raises(ModelUnavailable):
            provider.reply("你好", {"authorized": False, "summary": "", "history": []})


def test_status_reflects_configuration(monkeypatch):
    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)
    assert current_status().model_connected is False
    monkeypatch.setattr("app.core.config.settings", configure_llm(), raising=False)
    status = current_status()
    assert status.mode == "llm"
    assert status.model_connected is True
    assert status.label == "大模型助手 · test-model"
    assert "自然语言问答" in status.capabilities
    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)


def test_tier_env_overrides_shared_config(monkeypatch):
    # 层级专用变量优先，未配置的项回退通用 LLM_*。
    from app.core import config

    monkeypatch.setattr(
        "app.core.config.settings",
        configure_llm(),
        raising=False,
    )
    snapshot = config._ENV_SNAPSHOT
    monkeypatch.setitem(snapshot, "LLM_STRONG_MODEL", "pro-max")
    monkeypatch.setitem(snapshot, "LLM_STRONG_PROVIDER", "DashScope")
    monkeypatch.setitem(snapshot, "LLM_MULTIMODAL_BASE_URL", "https://vision.example/v1")
    monkeypatch.setitem(snapshot, "LLM_MULTIMODAL_MODEL", "vision-1")
    s = config.settings
    strong = s.strong_model
    assert strong.enabled and strong.model == "pro-max"
    assert strong.provider == "DashScope"
    assert strong.api_key == "test-key"  # 未覆盖的项继承通用配置
    standard = s.standard_model
    assert standard.enabled and standard.model == "test-model"
    multimodal = s.multimodal_model
    assert multimodal.enabled and multimodal.base_url == "https://vision.example/v1"
    assert multimodal.api_key == "test-key"
    # 对话默认走一般模型层；分层状态如实上报。
    assert s.chat_model.role == "standard"
    status = current_status()
    roles = {m.role: m for m in status.models}
    assert roles["strong"].connected and roles["strong"].model == "pro-max"
    assert roles["standard"].active
    assert roles["multimodal"].connected


def test_strong_only_falls_back_for_chat(monkeypatch):
    # 只配强模型层：对话回退到强模型，而不是静默退回规则模式。
    from app.core import config

    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)
    snapshot = config._ENV_SNAPSHOT
    monkeypatch.setitem(snapshot, "LLM_STRONG_API_KEY", "k")
    monkeypatch.setitem(snapshot, "LLM_STRONG_BASE_URL", "https://model.example/v1")
    monkeypatch.setitem(snapshot, "LLM_STRONG_MODEL", "pro")
    s = Settings()
    assert s.chat_model.role == "strong"
    assert isinstance(default_provider(s), AutoRouteProvider)
    status = current_status()
    roles = {m.role: m for m in status.models}
    assert roles["strong"].active
    assert not roles["standard"].connected
    assert not roles["multimodal"].connected


def test_multimodal_alone_keeps_chat_on_rules(monkeypatch):
    # 只配多模态层：对话能力未接通，状态如实展示该层已连接但未激活。
    from app.core import config

    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)
    snapshot = config._ENV_SNAPSHOT
    monkeypatch.setitem(snapshot, "LLM_MULTIMODAL_API_KEY", "k")
    monkeypatch.setitem(snapshot, "LLM_MULTIMODAL_BASE_URL", "https://vision.example/v1")
    monkeypatch.setitem(snapshot, "LLM_MULTIMODAL_MODEL", "vision-1")
    s = Settings()
    assert s.chat_model is None
    assert s.llm_enabled  # 层本身已接通
    assert isinstance(default_provider(s), LocalRulesProvider)
    status = current_status()
    assert status.mode == "local_rules"
    roles = {m.role: m for m in status.models}
    assert roles["multimodal"].connected and not roles["multimodal"].active


def test_tier_incomplete_falls_back_or_disables(monkeypatch):
    # 层级配置缺任一项：该项回退通用配置；整体缺失则该层不可用。
    from app.core import config

    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)
    monkeypatch.setitem(config._ENV_SNAPSHOT, "LLM_STANDARD_API_KEY", "k")  # 缺 base_url/model
    s = Settings()
    assert s.standard_model.enabled is False
    assert s.chat_model is None


def test_provider_for_tier_uses_requested_layer(monkeypatch):
    # 按请求选择分层模型：agent 构建用的是所选层的配置。
    from app.core import config

    monkeypatch.setattr("app.core.config.settings", configure_llm(), raising=False)
    monkeypatch.setitem(config._ENV_SNAPSHOT, "LLM_STRONG_MODEL", "pro-max")
    settings = config.settings
    strong = settings.model_tier("strong")
    assert strong.enabled and strong.model == "pro-max"
    provider = provider_for_tier(settings, strong)
    assert isinstance(provider, OpenJiuwenProvider)
    context = {"authorized": False, "summary": "", "history": []}
    agent = build_react_agent(settings, context, tier=strong)
    assert agent.config.model_config_obj.model_name == "pro-max"


def test_provider_for_tier_falls_back_when_tier_disabled():
    # 所选层配置不齐：诚实回退规则模式，而不是静默换层。
    settings = Settings()
    tier = settings.model_tier("multimodal")
    assert isinstance(provider_for_tier(settings, tier), LocalRulesProvider)


def test_model_tier_unknown_role_returns_none():
    assert Settings().model_tier("no-such-role") is None


def test_auto_route_sends_deep_questions_to_strong(monkeypatch):
    # 无感知路由：命中深度信号词走强模型层，日常问题走默认对话层。
    from app.core import config

    monkeypatch.setattr("app.core.config.settings", configure_llm(), raising=False)
    monkeypatch.setitem(config._ENV_SNAPSHOT, "LLM_STRONG_MODEL", "pro-max")
    s = config.settings
    context = {"authorized": False, "summary": "", "history": []}
    assert pick_tier(s, "你好呀").role == "standard"
    assert pick_tier(s, "帮我回顾最近的记录").role == "standard"
    assert pick_tier(s, "为什么我最近总是睡不好？帮我分析一下原因").role == "strong"
    assert pick_tier(s, "字" * 120).role == "strong"
    assert pick_tier(s, "看看今天的安排").role != "multimodal"  # 多模态层不参与文本路由

    provider = AutoRouteProvider(s, agent_factory=fake_agent_factory, runner=fake_runner(ANSWER))
    provider.reply("为什么我最近总是睡不好？", context)
    assert fake_agent_factory.tier.role == "strong"


def test_auto_route_stays_on_standard_when_strong_disabled(monkeypatch):
    # 只配一般模型层（LLM_STANDARD_*）：深度问题也走一般模型，不静默降级到规则模式。
    from app.core import config

    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)
    for key, value in {
        "LLM_STANDARD_API_KEY": "k",
        "LLM_STANDARD_BASE_URL": "https://model.example/v1",
        "LLM_STANDARD_MODEL": "m",
    }.items():
        monkeypatch.setitem(config._ENV_SNAPSHOT, key, value)
    settings = Settings()
    assert settings.chat_model.role == "standard"
    context = {"authorized": False, "summary": "", "history": []}
    provider = AutoRouteProvider(
        settings, agent_factory=fake_agent_factory, runner=fake_runner(ANSWER)
    )
    assert provider.reply("帮我分析一下最近的作息", context) == "模型回复"
    assert fake_agent_factory.tier.role == "standard"


def test_rules_provider_replies_are_unchanged():
    provider = LocalRulesProvider()
    context = {"authorized": False, "summary": ""}
    assert "授权" in provider.reply("总结", context)
    assert "没有执行任何业务操作" in provider.reply("帮我记一件事", context)


def test_rules_provider_answers_a_help_seeking_question_first():
    """规则模式照样没有依据块，但"先做什么"这一步不能等模型接上才给。"""
    provider = LocalRulesProvider()
    context = {"authorized": False, "summary": "", "crisis_signal": True}
    reply = provider.reply("我想伤害自己", context)
    assert "现在就需要有人帮" in reply
    assert "不凭记忆报号码" in reply
    # 求助动作排在能力免责之前，也不能被"帮你记一件事"这类工具话术抢走第一句。
    assert reply.index("现在就需要有人帮") < reply.index("规则模式")
    assert "没有执行任何业务操作" not in provider.reply("我想伤害自己，帮我记录一下", context)


def test_message_input_requires_content_or_image():
    with pytest.raises(ValidationError):
        MessageInput(request_id="00000000-0000-0000-0000-000000000001")
    MessageInput(content="你好", request_id="00000000-0000-0000-0000-000000000001")
    MessageInput(
        request_id="00000000-0000-0000-0000-000000000001",
        image={"mime_type": "image/jpeg", "data_base64": "aGk="},
    )


def test_reply_with_image_uses_multimodal_tier(monkeypatch):
    # 图片回合直接调多模态层（OpenAI 兼容 chat.completions），带 system prompt。
    from app.modules.agent.infrastructure import provider as provider_module

    settings = configure_llm()
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "  图片里有食物  "}}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["body"] = json
        return FakeResponse()

    monkeypatch.setattr(provider_module.httpx, "post", fake_post)
    context = {"authorized": False, "summary": "", "history": []}
    reply = provider_module.reply_with_image(settings, "", "image/jpeg", "aGk=", context)
    assert reply == "图片里有食物"
    assert captured["url"].endswith("/chat/completions")
    assert captured["body"]["model"] == "test-model"
    assert captured["body"]["messages"][0]["role"] == "system"
    parts = captured["body"]["messages"][1]["content"]
    assert parts[1]["image_url"]["url"] == "data:image/jpeg;base64,aGk="
    assert parts[0]["text"]


def test_reply_with_image_unconfigured_tier_raises(monkeypatch):
    monkeypatch.setattr("app.core.config.settings", Settings(), raising=False)
    from app.modules.agent.infrastructure import provider as provider_module

    with pytest.raises(provider_module.ModelUnavailable):
        provider_module.reply_with_image(
            Settings(), "看图", "image/jpeg", "aGk=", {"authorized": False}
        )


def test_fallback_note_declares_honest_degradation():
    assert "规则模式" in FALLBACK_NOTE
