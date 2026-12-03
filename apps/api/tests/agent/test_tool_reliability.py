"""番茄钟这类客户端动作不能只靠模型"记得调用工具"。

模型口头答应却没生成卡片，用户看到的就是"已开启"而计时根本没开始。这里覆盖
三道保险：422 要能被模型自纠、意图判断不能误伤提问、没卡片时必须补一轮并如实
收尾。留痕的落库在 tests/integration/test_agent_actions.py 里验。
"""

import json
import threading

import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.modules.agent.application import tools
from app.modules.agent.infrastructure import provider as provider_module
from app.modules.agent.infrastructure.provider import (
    MISSING_ACTION_NOTE,
    OpenJiuwenProvider,
    _system_prompt,
    action_intent,
)
from app.modules.knowledge import public as knowledge


def validation_error(name, arguments):
    with pytest.raises(HTTPException) as raised:
        tools.validate(name, arguments)
    assert raised.value.status_code == 422
    return raised.value.detail


def test_unknown_argument_names_the_field_and_lists_the_allowed_ones():
    message = validation_error("start_focus", {"minute": 40, "duration": 40})
    assert "minute" in message and "duration" in message
    assert "minutes" in message and "task_id" in message


def test_constraint_error_names_the_offending_param_and_its_bound():
    message = validation_error("start_focus", {"minutes": 900})
    assert "minutes" in message and "240" in message


def test_missing_required_param_is_named():
    assert "task_id" in validation_error("get_task", {})


def test_unknown_preference_key_shows_the_real_keys():
    message = validation_error("update_preferences", {"changes": {"agent_focus_mode": True}})
    assert "agent_focus_mode" in message and "agent_planning_access" in message
    assert "不能为空" in validation_error("update_preferences", {"changes": {}})


def test_knowledge_search_accepts_ontology_anchors():
    value = tools.validate(
        "knowledge_search",
        {
            "query": "睡前刷手机真的会失眠吗",
            "concepts": ["sleep-circadian"],
            "predicate": "myth_buster",
            "scenes": ["dorm-night"],
        },
    )
    assert value.concepts == ("sleep-circadian",)
    assert value.predicate is knowledge.Predicate.MYTH_BUSTER
    assert value.scenes == ("dorm-night",)


def test_knowledge_search_without_anchors_stays_a_plain_query():
    value = tools.validate("knowledge_search", {"query": "睡前刷手机真的会失眠吗"})
    assert (value.concepts, value.predicate, value.scenes) == ((), None, ())


def test_knowledge_search_rejects_a_predicate_that_is_not_in_the_ontology():
    """谓词取值随 schema 给出去，也要在写错时把合法取值报回来。"""
    message = validation_error("knowledge_search", {"query": "蛋白质多少", "predicate": "cure"})
    assert "predicate" in message and "myth_buster" in message


def test_knowledge_search_schema_advertises_the_anchor_fields():
    """模型只看得到 JSON Schema 里有的字段：没写进 schema 的能力等于不存在。"""
    schema = json.dumps(tools.KnowledgeSearch.model_json_schema(), ensure_ascii=False)
    for field in ("query", "concepts", "predicate", "scenes", "limit"):
        assert f'"{field}"' in schema
    assert "reference_range" in schema and "exam-week" in schema


@pytest.mark.parametrize(
    "text",
    [
        "开启番茄钟",
        "帮我来个番茄钟 40 分钟",
        "开始专注 25 分钟",
        "专注四十分钟",
        "start a pomodoro",
    ],
)
def test_focus_requests_are_recognised(text):
    assert action_intent(text) == "start_focus"


def test_a_typo_still_counts_as_a_focus_request():
    assert action_intent("打开番茄种 jis") == "start_focus"


def test_a_bare_duration_borrows_the_intent_from_the_previous_turn():
    """助手追问时长，用户只回"20"：意图在上一轮，不能当成无关消息。"""
    history = [
        {"role": "user", "content": "打开番茄钟"},
        {"role": "assistant", "content": "你打算专注多久？"},
        {"role": "user", "content": "20"},
    ]
    assert action_intent("20", history) == "start_focus"
    assert action_intent("确认", history) == "start_focus"


def test_a_bare_duration_without_a_focus_request_stays_quiet():
    history = [
        {"role": "user", "content": "帮我加个待办"},
        {"role": "assistant", "content": "标题叫什么？"},
        {"role": "user", "content": "20"},
    ]
    assert action_intent("20", history) is None


@pytest.mark.parametrize(
    "text",
    [
        "番茄钟怎么没记录",
        "暂停番茄钟",
        "今天专注了多久",
        "番茄的热量高吗",
        "帮我加个待办",
        "嗯",
        "",
    ],
)
def test_other_messages_do_not_trigger_the_guard(text):
    assert action_intent(text) is None


def test_forced_turn_prompt_demands_the_tool_call():
    prompt = _system_prompt({"forced_tool": "start_focus"})
    assert "start_focus" in prompt
    assert "没有生成任何操作卡" in prompt
    assert "不能声称操作已经执行" in prompt


class FakeRuntime:
    def __init__(self, proposed=False, cancel=None):
        self.proposed = proposed
        self.cancel = cancel


def make_provider(runtime, *, recovers=False):
    """前几轮只回文字；recovers 时补的那一轮把卡片拟出来，模拟守卫生效。"""
    calls = []

    def factory(settings, context):
        calls.append(dict(context))
        return object()

    def runner(agent, content):
        if recovers and len(calls) > 1:
            runtime.proposed = True
        return {"result_type": "answer", "output": "好，已经帮你开启了。"}

    return OpenJiuwenProvider(Settings(), agent_factory=factory, runner=runner), calls


def test_guard_retries_with_only_the_requested_tool():
    runtime = FakeRuntime()
    provider, calls = make_provider(runtime, recovers=True)
    text = provider.reply("开启番茄钟 40 分钟", {"tool_runtime": runtime})
    assert [call.get("forced_tool") for call in calls] == [None, "start_focus"]
    assert MISSING_ACTION_NOTE not in text


def test_guard_says_so_when_the_retry_still_produces_no_card():
    runtime = FakeRuntime()
    provider, calls = make_provider(runtime)
    text = provider.reply("开启番茄钟", {"tool_runtime": runtime})
    assert len(calls) == 2
    assert MISSING_ACTION_NOTE in text


def test_guard_covers_a_bare_duration_after_the_model_asked_how_long():
    runtime = FakeRuntime()
    provider, calls = make_provider(runtime)
    context = {
        "tool_runtime": runtime,
        "history": [
            {"role": "user", "content": "开启番茄钟"},
            {"role": "assistant", "content": "你打算专注多久？"},
            {"role": "user", "content": "20"},
        ],
    }
    provider.reply("20", context)
    assert len(calls) == 2
    assert calls[1]["forced_tool"] == "start_focus"


def test_no_retry_when_the_model_already_made_a_card():
    runtime = FakeRuntime(proposed=True)
    provider, calls = make_provider(runtime, recovers=True)
    provider.reply("开启番茄钟", {"tool_runtime": runtime})
    assert len(calls) == 1


def test_no_retry_when_the_message_asks_for_no_card():
    runtime = FakeRuntime()
    provider, calls = make_provider(runtime)
    text = provider.reply("帮我加个待办：复习生物", {"tool_runtime": runtime})
    assert len(calls) == 1
    assert MISSING_ACTION_NOTE not in text


def test_no_retry_after_the_user_stopped_generating():
    cancel = threading.Event()
    cancel.set()
    runtime = FakeRuntime(cancel=cancel)
    provider, calls = make_provider(runtime)
    text = provider.reply("开启番茄钟", {"tool_runtime": runtime})
    assert len(calls) == 1
    assert MISSING_ACTION_NOTE not in text


def test_streaming_appends_the_note_after_the_first_pass(monkeypatch):
    runtime = FakeRuntime()
    provider, calls = make_provider(runtime)
    monkeypatch.setattr(
        provider_module, "stream_react_agent", lambda agent, content, cancel: iter(["好，"])
    )
    deltas = list(provider.reply_stream("开启番茄钟", {"tool_runtime": runtime}, threading.Event()))
    assert deltas == ["好，", MISSING_ACTION_NOTE]
    assert len(calls) == 2


def test_streaming_stays_quiet_when_the_retry_made_the_card(monkeypatch):
    runtime = FakeRuntime()
    provider, _ = make_provider(runtime, recovers=True)
    monkeypatch.setattr(
        provider_module, "stream_react_agent", lambda agent, content, cancel: iter(["好，"])
    )
    assert list(provider.reply_stream("开启番茄钟", {"tool_runtime": runtime})) == ["好，"]
