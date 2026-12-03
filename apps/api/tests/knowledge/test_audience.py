"""人群切面：一张受控词表怎么同时管住语料、标注、检索参数与模型看到的那句提示。

切面靠「维度＋取值」全等比对命中，写错一个字母不报错、只会永远检不到——静默失效比编译
失败难查得多。所以三处入口共用 `normalize_audience`，而这一组测试钉的是"共用"这件事本身：
词表变了，口语词表、工具说明与依据层必须跟着变，且写错的那一份要当场炸在能看懂的地方。
"""

import pytest
import yaml
from fastapi import HTTPException

from app.modules.knowledge.application import eval as ev
from app.modules.knowledge.application.service import (
    AUDIENCE_HINT,
    _clean_audience,
    grounding_block,
)
from app.modules.knowledge.domain import query as qy
from app.modules.knowledge.domain import ranking as rk
from app.modules.knowledge.domain.models import (
    AUDIENCE_VALUES,
    Assertion,
    Audience,
    Predicate,
    RetrievalHit,
    RetrievalResult,
    ReviewStatus,
    Strategy,
    assertion_view,
    normalize_audience,
)
from app.modules.knowledge.infrastructure.corpus import CorpusError, _audience


def _assertion(**overrides) -> Assertion:
    base = {
        "assertion_id": "nut.demo.entry",
        "title": "示例条目",
        "predicate": Predicate.REFERENCE_RANGE,
        "primary_concept": "nutrition-diet/minerals/calcium",
        "body": "这是一条用于测试的正文，长度足够。",
        "status": ReviewStatus.PUBLISHED,
    }
    return Assertion(**{**base, **overrides})


def _block(assertion: Assertion) -> str:
    hit = RetrievalHit(assertion=assertion, score=1.0, strategies=(Strategy.EXACT,))
    return grounding_block(RetrievalResult(query="提问", hits=[hit]))


def test_the_spoken_word_table_only_maps_registered_values():
    """口语词表把"怀孕"翻译成哪个取值，那个取值必须是词表里登记过的。

    映射到一个没登记的值，这句话看着认出了人群、实际谁也没匹配上，而语料侧永远无从发现。
    """
    orphans = [
        f"{word}→{dimension}={value}"
        for word, (dimension, value) in qy._AUDIENCE_TERMS.items()
        if value not in AUDIENCE_VALUES[dimension]
    ]
    assert not orphans, f"这些口语词映射到了未登记的取值：{orphans}"


def test_every_registered_value_has_a_readable_label():
    """词表里每个取值都要有中文读法：依据层和工具载荷说的是人话，不是维度名。"""
    for dimension, values in AUDIENCE_VALUES.items():
        for value, label in values.items():
            assert label and label.strip() == label, f"{dimension}={value} 的读法没写好"
            assert Audience(**{dimension: value}).labels() == (label,)


def test_a_persisted_value_the_vocabulary_no_longer_knows_renders_nothing():
    """库里存的是各语料版本各自的切面，词表改过写法（`age_band` 的"老年"→`65+`）后旧行还在。

    回滚激活到旧版本是正常操作：宁可少显示一个标记，也不能让依据层渲染时抛 KeyError
    把整条回答打挂。数据侧的那一半由集成测试盯着（生效版本的切面必须都在词表里）。
    """
    stale = Audience(age_band="老年")
    assert stale.labels() == ()
    assert assertion_view(_assertion(audience=stale))["audience"] == []
    assert "人群" not in _block(_assertion(audience=stale))


def test_the_tool_hint_lists_the_same_values_the_validator_accepts():
    """模型照着重写一次的那份清单，必须就是校验用的那一张表；否则报错里给不出可用写法。"""
    for dimension, values in AUDIENCE_VALUES.items():
        assert dimension in AUDIENCE_HINT
        for value in values:
            assert value in AUDIENCE_HINT


def test_normalize_drops_empty_facets_and_keeps_the_registered_ones():
    assert normalize_audience({"pregnancy": "pregnant", "diet": "", "sex": None}) == {
        "pregnancy": "pregnant"
    }


def test_a_value_the_vocabulary_never_registered_fails_with_the_options():
    with pytest.raises(ValueError, match="不在受控词表里") as raised:
        normalize_audience({"training_level": "advanced"})
    assert "beginner" in str(raised.value)


def test_an_unknown_dimension_names_the_dimensions_that_exist():
    with pytest.raises(ValueError, match="人群维度不认识") as raised:
        normalize_audience({"gender": "female"})
    assert "sex" in str(raised.value)


def test_a_facet_value_written_with_stray_whitespace_still_matches():
    """YAML 合并块里 `diet:  vegetarian` 这种多余空格会被原样存进库，之后永远比对不上。"""
    assert normalize_audience({"diet": "  vegan  "}) == {"diet": "vegan"}


def test_the_corpus_turns_a_bad_facet_into_a_corpus_error():
    """语料侧不能只 raise ValueError：报错要落在"哪个文件的哪条写错了"这一层。"""
    assert _audience({"pregnancy": "pregnant"}) == Audience(pregnancy="pregnant")
    assert _audience(None) == Audience()
    with pytest.raises(CorpusError, match="不在受控词表里"):
        _audience({"pregnancy": "pregenat"})


def test_an_annotation_with_a_bad_facet_is_pinned_to_its_case_id(tmp_path):
    """评测标注写错切面时，报错要指名是哪条用例——不然只能在整个标注集里逐条翻。"""
    path = tmp_path / "queries.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "cases": [
                    {
                        "case_id": "eval-demo-001",
                        "query": "怀孕两个月了，钙要吃多少",
                        "expect_any": ["nut.calcium.adult-rda"],
                        "audience": {"pregnancy": "pregent"},
                    }
                ]
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="eval-demo-001"):
        ev.load_cases(path)


def test_an_annotation_facet_survives_the_load(tmp_path):
    path = tmp_path / "queries.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "cases": [
                    {
                        "case_id": "eval-demo-002",
                        "query": "孕期能喝咖啡吗",
                        "expect_any": ["risk.sub.caffeine-daily-limit"],
                        "audience": {"pregnancy": "pregnant"},
                    }
                ]
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    assert ev.load_cases(path)[0].audience == {"pregnancy": "pregnant"}


def test_the_tool_payload_carries_dimension_value_and_label():
    assertion = _assertion(audience=Audience(pregnancy="pregnant", diet="vegetarian"))
    assert assertion_view(assertion)["audience"] == [
        {"dimension": "diet", "value": "vegetarian", "label": "素食"},
        {"dimension": "pregnancy", "value": "pregnant", "label": "孕期"},
    ]
    assert assertion_view(_assertion())["audience"] == []


def test_the_grounding_block_says_who_an_entry_was_written_for():
    """切面挨着数值写：两行"钙 1000mg"唯一的区别就是这句写给谁，模型要能照着说。"""
    scoped = _assertion(audience=Audience(pregnancy="pregnant"))
    assert "人群 孕期" in _block(scoped)
    assert "pregnancy" not in _block(scoped)


def test_several_facets_are_read_out_together():
    block = _block(_assertion(audience=Audience(pregnancy="pregnant", lactation="breastfeeding")))
    assert "人群 孕期、哺乳期" in block


def test_an_unscoped_entry_adds_no_facet_marker():
    """没登记切面就不写"人群"：这一行是"这条专门为某个人群写过"的声明，不是默认值。"""
    assert "人群" not in _block(_assertion())


def test_a_mis_written_facet_is_refused_with_the_options():
    """静默忽略等于"参数看着生效了、检索却没变"，模型下一轮还会这么写。"""
    assert _clean_audience(None) == Audience()
    passed = Audience(pregnancy="pregnant")
    assert _clean_audience(passed) is passed
    assert _clean_audience({"pregnancy": "pregnant"}) == passed

    with pytest.raises(HTTPException) as raised:
        _clean_audience({"pregnancy": "pregenat"})
    assert raised.value.status_code == 422
    assert "pregnant" in raised.value.detail
    assert AUDIENCE_HINT in raised.value.detail

    with pytest.raises(HTTPException) as raised:
        _clean_audience("pregnant")
    assert raised.value.status_code == 422
    assert '"维度"' in raised.value.detail


def test_facets_are_inert_when_the_question_names_no_group():
    """库里登记了切面、提问里没人群词 → overlap 为 0，重排一分不动。

    这条是"改标注不会让 379 条标注的指标漂移"的前提：基线只有在用户真的说了人群时才会变。
    """
    baseline = rk.rerank([rk.RerankInput("a", 1.0)])[0]
    scoped = rk.rerank([rk.RerankInput("a", 1.0, audience_specificity=1)])[0]
    assert scoped.score == pytest.approx(baseline.score)
    assert not [key for key, _ in scoped.explain if key.startswith("audience")]
