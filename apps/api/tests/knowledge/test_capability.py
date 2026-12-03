"""覆盖地图的渲染契约：智能体照这几行交代自己的知识边界，口径不能跑偏。

数字全部来自库本身，所以这里钉的是"怎么写"：薄的一类排最后、总数对得上、
一条依据都没有的类别也要出现在表上——藏起来就等于谎称覆盖面比实际大。
主题那一段必须拆成"专门写过／顺带提到／缺口"三段：只报主题数与缺口数，读的人做的减法
会比真实覆盖大，因为"别的条目顺带提到"的主题在缺口表里不算缺口。
"""

from app.modules.knowledge.application.service import render_capability


def _domain(slug, title_zh, published, topics, written, mentioned, gaps):
    return {
        "slug": slug,
        "title_zh": title_zh,
        "published": published,
        "topics": topics,
        "written": written,
        "mentioned": mentioned,
        "gaps": gaps,
    }


def test_thin_domains_sort_last_and_totals_add_up():
    block = render_capability(
        {
            "corpus_version": "kb-test",
            "domains": [
                _domain("nutrition-diet", "营养与饮食", 15, 70, 41, 18, 11),
                _domain("mental-emotional", "心理与情绪", 99, 79, 63, 6, 10),
            ],
        }
    )
    lines = block.splitlines()
    assert lines[0] == (
        "共 2 类、114 条已核对依据、21 处已声明缺口（细分主题 149 个，104 个有专门条目）："
    )
    assert lines[1] == "- 心理与情绪：99 条依据（细分主题 79：专门写过 63，顺带提到 6，缺口 10）"
    assert lines[2] == "- 营养与饮食：15 条依据（细分主题 70：专门写过 41，顺带提到 18，缺口 11）"


def test_a_domain_without_published_entries_is_listed_not_dropped():
    block = render_capability(
        {"corpus_version": "kb-test", "domains": [_domain("x", "空白域", 0, 12, 0, 0, 12)]}
    )
    assert "- 空白域：0 条依据（细分主题 12：专门写过 0，顺带提到 0，缺口 12）" in block
    assert block.startswith(
        "共 1 类、0 条已核对依据、12 处已声明缺口（细分主题 12 个，0 个有专门条目）："
    )


def test_mentioned_topics_are_not_folded_into_the_gap_count():
    """顺带提到既不进"专门写过"也不进"缺口"——做减法时多出来的正是这块（2+7+1=10 个主题）。"""
    block = render_capability(
        {"corpus_version": "kb-test", "domains": [_domain("x", "只有顺带提到", 4, 10, 2, 7, 1)]}
    )
    assert "- 只有顺带提到：4 条依据（细分主题 10：专门写过 2，顺带提到 7，缺口 1）" in block


def test_an_unbuilt_corpus_renders_no_map_instead_of_a_zero_map():
    assert render_capability({"corpus_version": None, "domains": []}) == ""
