"""依据层组装：知识库有/没有/坏了，提示里说的话必须不一样。

这里只测编排（不连库）：真实检索质量由 tests/integration/test_knowledge.py
与 build_knowledge.py eval 负责。
"""

import pytest

from app.modules.agent.application import service
from app.modules.agent.infrastructure.provider import _system_prompt
from app.modules.knowledge.domain.errors import RetrievalError
from app.modules.knowledge.domain.models import RetrievalResult

CATALOG = "\n".join(
    [
        "共 2 类、114 条已核对依据、21 处已声明缺口（细分主题 149 个，104 个有专门条目）：",
        "- 心理与情绪：99 条依据（细分主题 79：专门写过 63，顺带提到 6，缺口 10）",
        "- 营养与饮食：15 条依据（细分主题 70：专门写过 41，顺带提到 18，缺口 11）",
    ]
)


def _patch_catalog(monkeypatch):
    monkeypatch.setattr(service.knowledge, "capability_block", lambda conn: CATALOG)


def test_unavailable_knowledge_base_is_stated_not_hidden(monkeypatch):
    """库都读不到，就不许再报"我覆盖了哪几类"——那张地图本身也是从库里查出来的。"""

    def boom(conn, text, **kwargs):
        raise RetrievalError("知识库尚未构建生效，无法给出有依据的回答")

    def no_catalog(conn):
        raise AssertionError("知识库不可用时不应该查覆盖地图")

    monkeypatch.setattr(service.knowledge, "search", boom)
    monkeypatch.setattr(service.knowledge, "capability_block", no_catalog)
    context = service._knowledge_context(None, "咖啡喝多了怎么办")
    assert context == {"knowledge_status": "unavailable", "grounding": ""}
    prompt = _system_prompt(context)
    assert "知识库当前不可用" in prompt
    assert "不要凭记忆编造" in prompt
    assert "覆盖地图" not in prompt


def test_gap_is_called_a_gap(monkeypatch):
    _patch_catalog(monkeypatch)
    monkeypatch.setattr(
        service.knowledge,
        "search",
        lambda conn, text, **kwargs: RetrievalResult(query=text, hits=[], gap=True),
    )
    context = service._knowledge_context(None, "量子波动速读有用吗")
    assert context == {"knowledge_status": "gap", "grounding": "", "knowledge_catalog": CATALOG}
    assert "没有查到相关条目" in _system_prompt(context)


def test_grounded_answer_carries_citable_items(monkeypatch):
    _patch_catalog(monkeypatch)
    monkeypatch.setattr(
        service.knowledge,
        "search",
        lambda conn, text, **kwargs: RetrievalResult(query=text, hits=[object()]),
    )
    monkeypatch.setattr(
        service.knowledge,
        "grounding_block",
        lambda result, max_items: f"[1] 咖啡因半衰期（{max_items}）",
    )
    context = service._knowledge_context(None, "晚上几点前不喝咖啡")
    assert context["knowledge_status"] == "grounded"
    prompt = _system_prompt(context)
    assert "[1] 咖啡因半衰期（4）" in prompt
    assert "依据[编号]" in prompt


def test_coverage_map_reaches_the_prompt_whether_or_not_the_query_hit(monkeypatch):
    _patch_catalog(monkeypatch)
    monkeypatch.setattr(
        service.knowledge,
        "search",
        lambda conn, text, **kwargs: RetrievalResult(query=text, hits=[object()]),
    )
    monkeypatch.setattr(service.knowledge, "grounding_block", lambda result, max_items: "[1] 条目")
    prompt = _system_prompt(service._knowledge_context(None, "蛋白质一天吃多少"))
    assert "覆盖地图" in prompt
    assert "营养与饮食：15 条依据" in prompt
    assert "不能因为知识分类里有这个名词就当成有据可查" in prompt


def test_question_without_text_gets_no_knowledge_layer():
    assert service._knowledge_context(None, "  ") == {}
    assert "知识库" not in _system_prompt(service._knowledge_context(None, "嗯"))


# 求助信号由词表判，不碰数据库：这三种知识状态下危机提问都必须拿到同一层指令。
CRISIS_TEXT = "我想伤害自己，该怎么办"
CALM_TEXT = "蛋白质一天吃多少"


def test_help_seeking_question_asks_for_the_first_action_before_the_evidence(monkeypatch):
    _patch_catalog(monkeypatch)
    monkeypatch.setattr(
        service.knowledge,
        "search",
        lambda conn, text, **kwargs: RetrievalResult(query=text, hits=[object()]),
    )
    monkeypatch.setattr(
        service.knowledge, "grounding_block", lambda result, max_items: "[1] 危机求助渠道"
    )
    context = service._knowledge_context(None, CRISIS_TEXT)
    assert context["crisis_signal"] is True
    prompt = _system_prompt(context)
    assert "第一句必须是此刻就能做的求助动作" in prompt
    # 号码只能照依据念：编错一位就是让人打不通，这是 §7.1 的硬边界。
    assert "只能逐字复述依据里给过的" in prompt
    # 顺序也是内容的一部分：求助指令排在依据块前面。
    assert prompt.index("此刻就能做的求助动作") < prompt.index("[1] 危机求助渠道")


@pytest.mark.parametrize(
    ("status", "result"),
    [
        ("gap", RetrievalResult(query="", hits=[], gap=True)),
        ("grounded", RetrievalResult(query="", hits=[object()])),
    ],
)
def test_crisis_layer_survives_a_gap_and_a_catalog(monkeypatch, status, result):
    _patch_catalog(monkeypatch)
    monkeypatch.setattr(service.knowledge, "search", lambda conn, text, **kwargs: result)
    monkeypatch.setattr(service.knowledge, "grounding_block", lambda result, max_items: "[1] 条目")
    context = service._knowledge_context(None, CRISIS_TEXT)
    assert context["knowledge_status"] == status
    assert context["crisis_signal"] is True
    assert "求助动作照样要先给" in _system_prompt(context)


def test_unavailable_corpus_still_marks_the_help_seeking_signal(monkeypatch):
    def boom(conn, text, **kwargs):
        raise RetrievalError("知识库尚未构建生效")

    monkeypatch.setattr(service.knowledge, "search", boom)
    monkeypatch.setattr(
        service.knowledge,
        "capability_block",
        lambda conn: (_ for _ in ()).throw(AssertionError("不可用时不该查覆盖地图")),
    )
    context = service._knowledge_context(None, CRISIS_TEXT)
    assert context == {"knowledge_status": "unavailable", "grounding": "", "crisis_signal": True}
    prompt = _system_prompt(context)
    assert "知识库当前不可用" in prompt and "此刻就能做的求助动作" in prompt


def test_ordinary_health_question_gets_no_crisis_lecturing(monkeypatch):
    """没说出危机就不许插这一层：给"蛋白质吃多少"讲求助路径，正是把依据位挤掉的那种写法。"""
    _patch_catalog(monkeypatch)
    monkeypatch.setattr(
        service.knowledge,
        "search",
        lambda conn, text, **kwargs: RetrievalResult(query=text, hits=[object()]),
    )
    monkeypatch.setattr(service.knowledge, "grounding_block", lambda result, max_items: "[1] 条目")
    context = service._knowledge_context(None, CALM_TEXT)
    assert "crisis_signal" not in context
    assert "求助动作" not in _system_prompt(context)
