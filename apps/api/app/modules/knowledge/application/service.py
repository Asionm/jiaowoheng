"""知识检索应用服务。

这里是唯一对外入口：参数清洗、降级策略、事件记录。排序口径全部留在领域层与
检索层，服务不做"自己觉得更聪明"的二次加工。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import HTTPException
from psycopg import Connection

from app.modules.knowledge.domain.models import (
    AUDIENCE_VALUES,
    Audience,
    Predicate,
    RetrievalQuery,
    RetrievalResult,
    assertion_view,
    normalize_audience,
)
from app.modules.knowledge.domain.query import understand
from app.modules.knowledge.infrastructure import repository as repo
from app.modules.knowledge.infrastructure.retriever import HybridRetriever

MIN_QUERY_CHARS = 2
MAX_QUERY_CHARS = 300
MAX_LIMIT = 12
DEFAULT_LIMIT = 6
# 一次查询最多带几个本体锚点：锚点是把召回往某棵子树上拉，堆多了就等于翻整棵子树。
MAX_ANCHORS = 4
# 引用片段进上下文时的截断长度：够模型复述结论，又不至于把预算吃满。
QUOTE_CHARS_IN_CONTEXT = 260
# 依据层里一行能念几个转介去向：三条足够指出"找谁"，再多就变成让人自己挑。
REFERRAL_NAMES_IN_CONTEXT = 3


def _clean_query(text: str) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) < MIN_QUERY_CHARS:
        raise HTTPException(422, "查询内容太短，无法定位知识条目")
    return cleaned[:MAX_QUERY_CHARS]


def _clean_slugs(values: object, name: str) -> tuple[str, ...]:
    # 一个裸字符串当列表迭代会把 slug 拆成单字，报错就没人看得懂；按一个锚点收。
    if isinstance(values, str):
        values = (values,)
    slugs = tuple(dict.fromkeys(str(value).strip() for value in values or () if str(value).strip()))
    if len(slugs) > MAX_ANCHORS:
        raise HTTPException(422, f"{name} 最多 {MAX_ANCHORS} 个，当前 {len(slugs)} 个")
    return slugs


def _known(
    slugs: tuple[str, ...],
    available: set[str],
    name: str,
    hint: str,
    options: Sequence[str],
) -> tuple[str, ...]:
    """锚点必须写成本体/语料里真正存在的 slug。

    拼错的 slug 只会让结构路由捞到空子树；静默忽略它，调用方（模型）还以为锚点生效了，
    下一轮继续用同一个错写法。这里把名字、可用取值一次报清楚，让它当场能改。
    """
    unknown = [slug for slug in slugs if slug not in available]
    if unknown:
        raise HTTPException(422, f"{name} {'、'.join(unknown)} {hint}；可用：{'、'.join(options)}")
    return slugs


def _clean_predicates(values: object) -> tuple[Predicate, ...]:
    predicates: list[Predicate] = []
    for value in values or ():
        try:
            predicates.append(Predicate(value))
        except ValueError:
            raise HTTPException(
                422,
                f"predicate {value} 不是知识体系的谓词；"
                f"可用：{'、'.join(item.value for item in Predicate)}",
            ) from None
    return tuple(dict.fromkeys(predicates))


def _clean_scenes(conn: Connection, values: object) -> tuple[str, ...]:
    slugs = _clean_slugs(values, "scenes")
    if not slugs:
        return ()
    vocabulary = sorted(repo.fetch_scene_vocabulary(conn))
    return _known(slugs, set(vocabulary), "scenes", "没有已发布条目用过", vocabulary)


# 报错与工具说明共用一份写法：调用方（模型）看到的取值必须和校验用的是同一张表。
AUDIENCE_HINT = "、".join(
    f"{dimension}({'|'.join(values)})" if values else f"{dimension}(库里还没有取值)"
    for dimension, values in AUDIENCE_VALUES.items()
)


def _clean_audience(values: Audience | Mapping[str, object] | None) -> Audience:
    """把调用方声明的人群切面收进 Audience。

    维度或取值写错不能静默忽略：忽略等于"参数看着生效了、检索却没变"，模型下一轮还会
    这么写。这里当场报错，并把可用取值一起给出。
    """
    if values is None or isinstance(values, Audience):
        return values or Audience()
    if not isinstance(values, Mapping):
        raise HTTPException(422, 'audience 要写成 {"维度": "取值"}，例如 {"pregnancy": "pregnant"}')
    try:
        return Audience(**normalize_audience(values))
    except ValueError as error:
        raise HTTPException(422, f"audience {error}；可用：{AUDIENCE_HINT}") from error


def _clean_concepts(conn: Connection, values: object) -> tuple[str, ...]:
    slugs = _clean_slugs(values, "concepts")
    if not slugs:
        return ()
    # 概念有几百条，全列出来没人读；给一级域，调用方按 `域/子树` 的写法再拼一次。
    return _known(
        slugs,
        set(repo.fetch_concept_slugs(conn, slugs)),
        "concepts",
        "不在本体里，要写成 knowledge.concepts 登记过的概念路径",
        repo.fetch_domain_slugs(conn),
    )


def search(
    conn: Connection,
    text: str,
    limit: int = DEFAULT_LIMIT,
    audience: Audience | Mapping[str, object] | None = None,
    scenes: Sequence[str] = (),
    predicates: Sequence[str] = (),
    concepts: Sequence[str] = (),
    record: bool = True,
) -> RetrievalResult:
    query = RetrievalQuery(
        text=_clean_query(text),
        audience=_clean_audience(audience),
        scenes=_clean_scenes(conn, scenes),
        predicates=_clean_predicates(predicates),
        concepts=_clean_concepts(conn, concepts),
        limit=max(1, min(int(limit), MAX_LIMIT)),
    )
    result = HybridRetriever(conn).search(query)
    if record:
        _record(conn, result)
    return result


def _record(conn: Connection, result: RetrievalResult) -> None:
    repo.record_retrieval_event(
        conn,
        result.corpus_version,
        result.query,
        [strategy.value for strategy in result.strategies],
        [hit.assertion.assertion_id for hit in result.hits],
        [hit.score for hit in result.hits],
        result.gap,
        result.latency_ms,
    )


def read(conn: Connection, assertion_id: str) -> dict[str, Any]:
    """按 id 取完整条目（含引用与出处），供 knowledge_read 工具展开。"""
    rows = repo.fetch_assertion_rows(conn, [assertion_id])
    if not rows:
        raise HTTPException(404, "知识条目不存在")
    citations = repo.fetch_citation_rows(conn, [assertion_id]).get(assertion_id, [])
    sources = repo.fetch_source_rows(conn, [row["source_id"] for row in citations])
    assertion = repo.assertion_from_row(
        rows[assertion_id], [repo.citation_from_row(row) for row in citations]
    )
    return {
        "assertion": assertion_view(assertion),
        "citations": [
            {
                **{key: row[key] for key in ("source_id", "locator", "quote", "note")},
                "source": sources.get(row["source_id"]),
            }
            for row in citations
        ],
    }


def stats(conn: Connection) -> dict[str, Any]:
    return repo.fetch_stats(conn)


def help_seeking(text: str) -> bool:
    """这句话是不是在求助——只查危机词表，不碰数据库。

    故意不挂在检索结果上：知识库读不到、或这次判成缺口时，求助信号仍然要说得出口
    （docs/11-knowledge-system.md §7：危机时先给可执行的求助动作优先于给出依据）。
    """
    return understand(text).crisis


def capability_block(conn: Connection) -> str:
    """知识库的覆盖地图：智能体用它说明自己查得到什么、哪一类还很薄。"""
    return render_capability(repo.fetch_capability_map(conn))


def render_capability(knowledge_map: dict[str, Any]) -> str:
    """把覆盖情况写成几行短句，资料最薄的域排在最后。

    条数是能引用的依据；细分主题是本体在这一类下的落点，并报出其中"专门写过"几个。
    只给主题数与缺口数会让读的人自己做减法，而"别的条目在相关概念里顺带提到"的那些
    **不算缺口**（`compute_gaps` 的口径），减出来的覆盖面比真实的大——所以三段都写出来，
    模型才不会把"树上有这个名词"讲成"库里有这条依据"。
    """
    domains = knowledge_map["domains"]
    if not domains:
        return ""
    ordered = sorted(domains, key=lambda row: -int(row["published"]))
    entry_total = sum(int(row["published"]) for row in ordered)
    gap_total = sum(int(row["gaps"]) for row in ordered)
    topic_total = sum(int(row["topics"]) for row in ordered)
    written_total = sum(int(row["written"]) for row in ordered)
    lines = [
        f"共 {len(ordered)} 类、{entry_total} 条已核对依据、{gap_total} 处已声明缺口"
        f"（细分主题 {topic_total} 个，{written_total} 个有专门条目）："
    ]
    lines += [
        f"- {row['title_zh']}：{int(row['published'])} 条依据"
        f"（细分主题 {int(row['topics'])}：专门写过 {int(row['written'])}，"
        f"顺带提到 {int(row['mentioned'])}，缺口 {int(row['gaps'])}）"
        for row in ordered
    ]
    return "\n".join(lines)


def grounding_block(result: RetrievalResult, max_items: int = 4) -> str:
    """把检索结果写成提示里的"依据层"。

    刻意带上编号、证据等级与出处，让模型引用时能指向具体条目；没有依据时
    返回空串，由调用方决定是否如实说明"知识库没有相关内容"。
    过了复核期限的条目把期限写在标记里：模型照样能引它，但不能把它当现行结论念出来。
    声明了转介的条目把去向名字一并写出：条目里存的是概念路径，模型既念不出来也核对不了，
    而"该找谁"这句话只能从库里来，不能由它自己补一个科室或号码。
    登记了人群切面的条目把切面写成中文读法：一条写给孕期的推荐量和一条通用推荐量在正文上
    看不出区别，不说出来就只能靠模型自己猜这条适不适用于眼前这个人。
    """
    lines: list[str] = []
    for position, hit in enumerate(result.hits[:max_items], start=1):
        assertion = hit.assertion
        markers = [
            assertion.predicate.value,
            assertion.safety_class.value,
            f"证据 {assertion.evidence_quality.value}",
        ]
        if assertion.is_expired():
            markers.append(f"复核已过期 {assertion.stale_after}")
        quantity = assertion.quantity
        if quantity and quantity.interval():
            low, high = quantity.interval()
            unit = quantity.unit or ""
            markers.append(f"数值 {low}-{high}{unit}" if low != high else f"数值 {low}{unit}")
        # 人群切面写在数值旁边：它回答的是"这个数写给谁"，念的人要能看见才好判断自己该不该用。
        labels = assertion.audience.labels()
        if labels:
            markers.append(f"人群 {'、'.join(labels)}")
        source = hit.sources[0].publisher if hit.sources else "未标注出处"
        lines.append(
            f"[{position}] {assertion.title}（{' / '.join(markers)}；出处：{source}）\n"
            f"    {assertion.body[:600]}"
        )
        if assertion.citations:
            quote = assertion.citations[0].quote.replace("\n", " ").strip()
            lines[-1] += f"\n    原文：{quote[:QUOTE_CHARS_IN_CONTEXT]}"
        referral = assertion.referral_line(REFERRAL_NAMES_IN_CONTEXT)
        if referral:
            lines[-1] += f"\n    转介去向：{referral}"
        if assertion.safety_class.value in ("clinical", "crisis"):
            lines[-1] += "\n    （此条需要专业判断，不要直接指挥用户照做）"
    return "\n".join(lines)
