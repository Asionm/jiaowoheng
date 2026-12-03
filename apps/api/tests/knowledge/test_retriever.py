"""检索层的非 SQL 规则：危机兜底条目什么时候该让位。

这些规则决定"依据块里有没有急症提示"，出错就是安全问题，所以直接对着私有辅助函数测——
它本来就是给 HybridRetriever 用的那一段，抽出来测比造一条数据库连接更准。

`usable` 传的是不给危机豁免跑出来的那一遍块：这里要问的是"这一问本身接住了几条依据"。
"""

from app.modules.knowledge.domain import ranking as rk
from app.modules.knowledge.domain.models import SafetyClass
from app.modules.knowledge.infrastructure.retriever import _crisis_fillers


def _usable(*assertion_ids: str) -> list[rk.RerankOutput]:
    return [
        rk.RerankOutput(assertion_id, 1.0, (("relevance", 1.0),)) for assertion_id in assertion_ids
    ]


def _crisis(assertion_id: str, *, score: float = 0.9, **kwargs: object) -> rk.RerankInput:
    return rk.RerankInput(
        assertion_id,
        score,
        safety_class=SafetyClass.CRISIS,
        **kwargs,  # type: ignore[arg-type]
    )


def test_unmatched_crisis_item_is_moved_out_when_the_block_is_full_enough():
    candidates = [
        rk.RerankInput("正文1", 0.5),
        rk.RerankInput("正文2", 0.4),
        rk.RerankInput("正文3", 0.3),
        _crisis("求助条目"),
    ]
    assert _crisis_fillers(
        candidates, _usable("正文1", "正文2", "正文3", "求助条目"), min_usable=3
    ) == {"求助条目"}


def test_crisis_item_stays_when_the_block_would_fall_short():
    # 挪走后就不足 crisis_min_usable 条依据，这时留着泛泛的求助条目比空块好。
    candidates = [rk.RerankInput("正文1", 0.5), rk.RerankInput("正文2", 0.4), _crisis("求助条目")]
    assert _crisis_fillers(candidates, _usable("正文1", "正文2", "求助条目"), min_usable=3) == set()


def test_crisis_item_named_by_its_own_wording_is_not_a_filler():
    # 用户自己说出"血压高伴头痛"时，这条是答案而不是蹭词的兜底，不许挪走。
    candidates = [
        rk.RerankInput("正文1", 0.5),
        rk.RerankInput("正文2", 0.4),
        rk.RerankInput("正文3", 0.3),
        _crisis("急症条目", alias_weight=rk.OWN_ALIAS_WEIGHT),
    ]
    assert (
        _crisis_fillers(candidates, _usable("正文1", "正文2", "正文3", "急症条目"), min_usable=3)
        == set()
    )


def test_inherited_concept_wording_does_not_count_as_the_users_own_words():
    candidates = [
        rk.RerankInput("正文1", 0.5),
        rk.RerankInput("正文2", 0.4),
        rk.RerankInput("正文3", 0.3),
        _crisis("急症条目", alias_weight=rk.CONCEPT_ALIAS_WEIGHT),
    ]
    assert _crisis_fillers(
        candidates, _usable("正文1", "正文2", "正文3", "急症条目"), min_usable=3
    ) == {"急症条目"}


def test_a_filler_below_the_block_is_moved_out_too():
    """蹭词危机条目排在块外时也要挪走：它不参与抑止，豁免会把它单独送进依据块。

    只数块内的危机条目就会漏掉这种尾巴——实测"体检写着135/85"这类提问会带着
    自伤、过敏急救等条目一起进依据块，而提问者说的只是一个血压读数。
    """
    candidates = [
        rk.RerankInput("正文1", 0.5),
        rk.RerankInput("正文2", 0.4),
        rk.RerankInput("正文3", 0.3),
        _crisis("块尾的求助条目", score=0.1),
    ]
    assert _crisis_fillers(candidates, _usable("正文1", "正文2", "正文3"), min_usable=3) == {
        "块尾的求助条目"
    }


def test_a_query_without_any_crisis_candidate_needs_no_decision():
    candidates = [rk.RerankInput("正文1", 0.5), rk.RerankInput("正文2", 0.4)]
    assert _crisis_fillers(candidates, _usable("正文1", "正文2"), min_usable=1) == set()
