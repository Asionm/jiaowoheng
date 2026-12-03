"""知识库的 PostgreSQL 读写。SQL 只出现在这一层。

写入按"构建"组织：先落概念与来源，再落断言与引用，最后重建检索层并原子切换
生效版本。读取按"检索"组织：只暴露候选拉取与打分所需的最少查询，把排序逻辑
留给领域层的纯函数。
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import fields
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.modules.knowledge.domain.models import (
    Applicability,
    Assertion,
    Audience,
    Citation,
    EvidenceDirection,
    EvidenceQuality,
    ExcerptSection,
    Predicate,
    Quantity,
    RecommendationStrength,
    ReferralTarget,
    ReviewStatus,
    SafetyClass,
    Source,
    Uncertainty,
)
from app.modules.knowledge.domain.ranking import (
    ALIAS_MIN_PHRASE,
    CONCEPT_ALIAS_WEIGHT,
    OWN_ALIAS_WEIGHT,
    RELATED_ALIAS_WEIGHT,
    inverse_document_frequencies,
)
from app.modules.knowledge.domain.taxonomy import Taxonomy, lang_of
from app.modules.knowledge.domain.tokenization import token_frequencies, tokenize

ACTIVATION_ID = 1


# --------------------------------------------------------------------------- 写入


def upsert_taxonomy(conn: Connection, taxonomy: Taxonomy) -> dict[str, int]:
    """概念树按层级顺序写入，保证父键先存在。"""
    written = {"concepts": 0, "relations": 0, "aliases": 0}
    terms_by_slug: dict[str, set[str]] = defaultdict(set)
    for alias in taxonomy.aliases:
        terms_by_slug[alias.slug].add(alias.term)
    # 别名表整表重写（与 concept_relations 同口径）：taxonomy.yaml 是唯一真源，
    # 只做 upsert 会让改名、繁简改写掉的旧说法一直留在库里参与精确命中，
    # 于是"库里有这条锚点"不再等于"本体登记了它"。
    conn.execute("DELETE FROM knowledge.concept_aliases")
    for level in sorted({concept.level for concept in taxonomy.concepts.values()}):
        for slug in taxonomy.level_slugs(level):
            concept = taxonomy.concepts[slug]
            conn.execute(
                """INSERT INTO knowledge.concepts(slug, parent_slug, level, path,
                        title_zh, title_en, sort)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (slug) DO UPDATE SET
                        parent_slug = EXCLUDED.parent_slug, level = EXCLUDED.level,
                        path = EXCLUDED.path, title_zh = EXCLUDED.title_zh,
                        title_en = EXCLUDED.title_en, sort = EXCLUDED.sort""",
                (
                    concept.slug,
                    concept.parent_slug,
                    concept.level,
                    concept.path,
                    concept.title_zh,
                    concept.title_en,
                    concept.sort,
                ),
            )
            written["concepts"] += 1
            for term in sorted(terms_by_slug.get(slug, ())):
                conn.execute(
                    """INSERT INTO knowledge.concept_aliases(slug, term, lang)
                       VALUES (%s, %s, %s)
                       ON CONFLICT (slug, term) DO NOTHING""",
                    (slug, term, lang_of(term)),
                )
                written["aliases"] += 1
    conn.execute("DELETE FROM knowledge.concept_relations")
    for relation in taxonomy.relations:
        conn.execute(
            """INSERT INTO knowledge.concept_relations(from_slug, to_slug, kind, note)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (relation.from_slug, relation.to_slug, relation.kind.value, relation.note),
        )
        written["relations"] += 1
    return written


def upsert_sources(conn: Connection, sources: Sequence[Source]) -> int:
    for source in sources:
        conn.execute(
            """INSERT INTO knowledge.sources(source_id, publisher, publisher_slug, title, url,
                        language, accessed_at, http_status, content_type, raw_path, extracted_path,
                        sha256, bytes, license, license_class, evidence_class, credibility_tier,
                        topics, status, status_note, recheck_after, anchor_count)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (source_id) DO UPDATE SET
                        publisher = EXCLUDED.publisher,
                        publisher_slug = EXCLUDED.publisher_slug,
                        title = EXCLUDED.title, url = EXCLUDED.url,
                        language = EXCLUDED.language, accessed_at = EXCLUDED.accessed_at,
                        http_status = EXCLUDED.http_status, content_type = EXCLUDED.content_type,
                        raw_path = EXCLUDED.raw_path, extracted_path = EXCLUDED.extracted_path,
                        sha256 = EXCLUDED.sha256, bytes = EXCLUDED.bytes,
                        license = EXCLUDED.license, license_class = EXCLUDED.license_class,
                        evidence_class = EXCLUDED.evidence_class,
                        credibility_tier = EXCLUDED.credibility_tier,
                        topics = EXCLUDED.topics, status = EXCLUDED.status,
                        status_note = EXCLUDED.status_note,
                        recheck_after = EXCLUDED.recheck_after,
                        anchor_count = EXCLUDED.anchor_count""",
            (
                source.source_id,
                source.publisher,
                source.publisher_slug,
                source.title,
                source.url,
                source.language,
                source.accessed_at,
                source.http_status,
                source.content_type,
                source.raw_path,
                source.extracted_path,
                source.sha256,
                source.bytes,
                source.license,
                source.license_class.value,
                source.evidence_class.value,
                source.credibility_tier,
                list(source.topics),
                source.status,
                source.status_note,
                source.recheck_after,
                0,
            ),
        )
    return len(sources)


def replace_sections(conn: Connection, sections: Sequence[ExcerptSection]) -> int:
    """整表重写：抽取文本随语料版本一起变，保留旧锚点只会让引用指向不存在的段落。"""
    conn.execute("DELETE FROM knowledge.excerpt_sections")
    for section in sections:
        conn.execute(
            """INSERT INTO knowledge.excerpt_sections(source_id, locator, heading, body,
                        body_sha256, ordinality)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
            (
                section.source_id,
                section.locator,
                section.heading,
                section.body,
                section.body_sha256,
                section.ordinality,
            ),
        )
    conn.execute(
        """UPDATE knowledge.sources s SET anchor_count = coalesced.c
           FROM (SELECT source_id, count(*) AS c
                 FROM knowledge.excerpt_sections GROUP BY source_id) coalesced
           WHERE s.source_id = coalesced.source_id"""
    )
    return len(sections)


def upsert_assertions(
    conn: Connection,
    assertions: Sequence[Assertion],
    corpus_version: str,
    taxonomy: Taxonomy | None = None,
) -> int:
    for assertion in assertions:
        payload: dict[str, Any] = {}
        if assertion.quantity is not None:
            payload["quantity"] = {
                "value": assertion.quantity.value,
                "low": assertion.quantity.low,
                "high": assertion.quantity.high,
                "unit": assertion.quantity.unit,
                "basis": assertion.quantity.basis,
                "comparison": assertion.quantity.comparison,
            }
        audience = {
            field.name: getattr(assertion.audience, field.name)
            for field in fields(assertion.audience)
            if getattr(assertion.audience, field.name) is not None
        }
        conn.execute(
            """INSERT INTO knowledge.assertions(assertion_id, title, predicate, primary_concept,
                        related_concepts, body, payload, audience, scenes, uncertainty,
                        applicability, safety_class, requires_referral, referral_concepts,
                        contraindications, evidence_quality, evidence_direction,
                        recommendation_strength, language, status, corpus_version, source_count,
                        quote_verified, reviewed_by, reviewed_at, stale_after, supersedes, note)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                           'zh',%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (assertion_id) DO UPDATE SET
                        title = EXCLUDED.title, predicate = EXCLUDED.predicate,
                        primary_concept = EXCLUDED.primary_concept,
                        related_concepts = EXCLUDED.related_concepts,
                        body = EXCLUDED.body, payload = EXCLUDED.payload,
                        audience = EXCLUDED.audience, scenes = EXCLUDED.scenes,
                        uncertainty = EXCLUDED.uncertainty,
                        applicability = EXCLUDED.applicability,
                        safety_class = EXCLUDED.safety_class,
                        requires_referral = EXCLUDED.requires_referral,
                        referral_concepts = EXCLUDED.referral_concepts,
                        contraindications = EXCLUDED.contraindications,
                        evidence_quality = EXCLUDED.evidence_quality,
                        evidence_direction = EXCLUDED.evidence_direction,
                        recommendation_strength = EXCLUDED.recommendation_strength,
                        status = EXCLUDED.status, corpus_version = EXCLUDED.corpus_version,
                        source_count = EXCLUDED.source_count,
                        quote_verified = EXCLUDED.quote_verified,
                        reviewed_by = EXCLUDED.reviewed_by, reviewed_at = EXCLUDED.reviewed_at,
                        stale_after = EXCLUDED.stale_after, supersedes = EXCLUDED.supersedes,
                        note = EXCLUDED.note""",
            (
                assertion.assertion_id,
                assertion.title,
                assertion.predicate.value,
                assertion.primary_concept,
                list(assertion.related_concepts),
                assertion.body,
                Jsonb(payload),
                Jsonb(audience),
                list(assertion.scenes),
                (
                    Jsonb(
                        {
                            "interval": assertion.uncertainty.interval,
                            "basis": assertion.uncertainty.basis,
                            "disagreement": assertion.uncertainty.disagreement,
                        }
                    )
                    if assertion.uncertainty
                    else None
                ),
                assertion.applicability.value,
                assertion.safety_class.value,
                assertion.requires_referral,
                list(assertion.referral_concepts),
                list(assertion.contraindications),
                assertion.evidence_quality.value,
                assertion.evidence_direction.value,
                assertion.recommendation_strength.value,
                assertion.status.value,
                corpus_version,
                len({citation.source_id for citation in assertion.citations}),
                bool(assertion.citations),
                assertion.reviewed_by,
                assertion.reviewed_at,
                assertion.stale_after,
                assertion.supersedes,
                assertion.note,
            ),
        )
        conn.execute(
            "DELETE FROM knowledge.assertion_sources WHERE assertion_id = %s",
            (assertion.assertion_id,),
        )
        for position, citation in enumerate(assertion.citations, start=1):
            conn.execute(
                """INSERT INTO knowledge.assertion_sources
                        (assertion_id, source_id, locator, quote, quote_sha256, note, ordinality)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (
                    assertion.assertion_id,
                    citation.source_id,
                    citation.locator,
                    citation.quote,
                    _sha(citation.quote),
                    citation.note,
                    position,
                ),
            )
        terms: dict[str, float] = {term: OWN_ALIAS_WEIGHT for term in assertion.aliases}
        terms[assertion.title] = 2.0
        if taxonomy is not None:
            # 本级概念登记的口语说法同样适用于它下面的每条断言；父节点标题太宽，不参与精确命中。
            for term in taxonomy.own_terms(assertion.primary_concept):
                terms.setdefault(term, CONCEPT_ALIAS_WEIGHT)
            # related_concepts 也要带说法：compute_gaps 把 related 视为"这个概念已有条目"，
            # 只从 primary 继承就让那些说法在精确命中里查无此人（实测「怎么开始」这类
            # 本体登记过的口语，条目确实承担它，却因为挂在 related 上而检不到）。
            for slug in assertion.related_concepts:
                for term in taxonomy.own_terms(slug):
                    terms.setdefault(term, RELATED_ALIAS_WEIGHT)
        conn.execute(
            "DELETE FROM knowledge.assertion_aliases WHERE assertion_id = %s",
            (assertion.assertion_id,),
        )
        for term, weight in terms.items():
            conn.execute(
                """INSERT INTO knowledge.assertion_aliases(assertion_id, term, weight)
                   VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
                (assertion.assertion_id, term, weight),
            )
    _prune_assertions(conn, [assertion.assertion_id for assertion in assertions])
    return len(assertions)


def _prune_assertions(conn: Connection, keep: list[str]) -> None:
    """语料里删掉的条目必须同步消失，否则旧断言会带着过期引用继续被检索到。"""
    conn.execute("DELETE FROM knowledge.assertions WHERE NOT (assertion_id = ANY(%s))", (keep,))


def rebuild_search_index(
    conn: Connection, assertions: Sequence[Assertion], taxonomy: Taxonomy | None = None
) -> int:
    """构建与查询共用同一分词实现，两侧口径一致是检索质量可复现的前提。"""
    conn.execute("DELETE FROM knowledge.search_index")
    for assertion in assertions:
        text = _index_text(assertion, taxonomy)
        tokens = tokenize(text)
        if not tokens:
            continue
        frequencies = token_frequencies(text)
        conn.execute(
            """INSERT INTO knowledge.search_index(assertion_id, tokens, token_tf, token_count,
                        unique_tokens, trigram_text)
               VALUES (%s,%s,%s,%s,%s,%s)
               ON CONFLICT (assertion_id) DO UPDATE SET
                    tokens = EXCLUDED.tokens, token_tf = EXCLUDED.token_tf,
                    token_count = EXCLUDED.token_count,
                    unique_tokens = EXCLUDED.unique_tokens,
                    trigram_text = EXCLUDED.trigram_text""",
            (
                assertion.assertion_id,
                tokens,
                Jsonb(frequencies),
                len(tokens),
                len(frequencies),
                text[:3000],
            ),
        )
    rebuild_token_stats(conn)
    return conn.execute("SELECT count(*) c FROM knowledge.search_index").fetchone()["c"]


def rebuild_token_stats(conn: Connection) -> int:
    """词元的 df 由 SQL 聚合，idf 用领域层同一个公式算，避免两侧口径分叉。"""
    rows = conn.execute(
        """SELECT token, count(*) AS df
           FROM (SELECT unnest(tokens) AS token FROM knowledge.search_index) docs
           GROUP BY token"""
    ).fetchall()
    document_count = int(
        conn.execute("SELECT count(*) c FROM knowledge.search_index").fetchone()["c"]
    )
    frequencies = {row["token"]: int(row["df"]) for row in rows}
    idf = inverse_document_frequencies(frequencies, document_count)
    conn.execute("DELETE FROM knowledge.token_stats")
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO knowledge.token_stats(token, df, idf) VALUES (%s, %s, %s)",
            [(token, frequencies[token], idf[token]) for token in sorted(idf)],
        )
    return len(idf)


def _index_text(assertion: Assertion, taxonomy: Taxonomy | None = None) -> str:
    parts = [assertion.title, assertion.body, *assertion.aliases, *assertion.scenes]
    if taxonomy is not None:
        # 本体别名进索引：提问用口语、正文用术语时，词元重叠只剩下这条路能对上。
        parts.extend(taxonomy.index_terms(assertion.primary_concept))
        for slug in assertion.related_concepts:
            parts.extend(taxonomy.index_terms(slug, with_aliases=False))
    for slug in (assertion.primary_concept, *assertion.related_concepts):
        parts.extend(segment for segment in slug.split("/") if segment)
    return " \n ".join(parts)


def write_corpus_stats(conn: Connection, stats: dict[str, float]) -> None:
    for key, value in stats.items():
        conn.execute(
            """INSERT INTO knowledge.corpus_stats(key, value) VALUES (%s, %s)
               ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""",
            (key, float(value)),
        )


def replace_gaps(conn: Connection, corpus_version: str, gaps: Sequence[tuple[str, str]]) -> int:
    conn.execute("DELETE FROM knowledge.gaps WHERE corpus_version = %s", (corpus_version,))
    for slug, reason in gaps:
        conn.execute(
            """INSERT INTO knowledge.gaps(concept_slug, corpus_version, reason)
               VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
            (slug, corpus_version, reason),
        )
    return len(gaps)


def record_build_run(
    conn: Connection,
    corpus_version: str,
    stage: str,
    counts: dict[str, int],
    findings: list[str],
) -> None:
    conn.execute(
        """INSERT INTO knowledge.build_runs(corpus_version, stage, finished_at, counts, findings)
           VALUES (%s, %s, now(), %s, %s)
           ON CONFLICT (corpus_version) DO UPDATE SET
                stage = EXCLUDED.stage, finished_at = now(),
                counts = EXCLUDED.counts, findings = EXCLUDED.findings""",
        (corpus_version, stage, Jsonb(counts), Jsonb(findings)),
    )


def activate(conn: Connection, corpus_version: str, note: str | None = None) -> None:
    conn.execute(
        """INSERT INTO knowledge.activation(id, corpus_version, note)
           VALUES (%s, %s, %s)
           ON CONFLICT (id) DO UPDATE SET corpus_version = EXCLUDED.corpus_version,
                note = EXCLUDED.note, activated_at = now()""",
        (ACTIVATION_ID, corpus_version, note),
    )
    conn.execute(
        "UPDATE knowledge.build_runs SET active = (corpus_version = %s)", (corpus_version,)
    )


def active_version(conn: Connection) -> str | None:
    row = conn.execute(
        "SELECT corpus_version FROM knowledge.activation WHERE id = %s", (ACTIVATION_ID,)
    ).fetchone()
    return row["corpus_version"] if row else None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- 读取


def fetch_document_stats(conn: Connection) -> tuple[int, float]:
    row = conn.execute(
        """SELECT count(*) AS documents,
                  coalesce(avg(token_count)::double precision, 0) AS average_length
           FROM knowledge.search_index"""
    ).fetchone()
    return int(row["documents"]), float(row["average_length"] or 0.0)


def fetch_idf(conn: Connection, tokens: Sequence[str]) -> dict[str, float]:
    if not tokens:
        return {}
    rows = conn.execute(
        "SELECT token, idf FROM knowledge.token_stats WHERE token = ANY(%s)", (list(tokens),)
    ).fetchall()
    return {row["token"]: float(row["idf"]) for row in rows}


def fetch_alias_concepts(
    conn: Connection,
    terms: Sequence[str],
    needle: str = "",
    min_phrase: int = ALIAS_MIN_PHRASE,
) -> list[str]:
    """概念别名精确命中，返回概念完整路径（顺序稳定，便于复现）。

    与条目别名一样支持成句口语的包含命中：概念锚点决定结构路由能否把同概念的
    兄弟条目（定义、红旗、处理）一起带进来。
    """
    if not terms and not needle:
        return []
    rows = conn.execute(
        """SELECT DISTINCT slug FROM knowledge.concept_aliases
           WHERE lower(term) = ANY(%s)
              OR (%s <> '' AND char_length(replace(term, ' ', '')) >= %s
                  AND strpos(%s, replace(lower(term), ' ', '')) > 0)
           ORDER BY slug""",
        ([term.casefold() for term in terms], needle, min_phrase, needle.replace(" ", "")),
    ).fetchall()
    return [row["slug"] for row in rows]


def fetch_alias_hits(
    conn: Connection,
    terms: Sequence[str],
    needle: str = "",
    min_phrase: int = ALIAS_MIN_PHRASE,
) -> dict[str, float]:
    """精确别名命中：整块片段相等，或成句口语出现在问句里。返回 assertion_id → 命中的最高权重。

    中文提问往往是一整句连写，`expand_terms` 切出的片段对不上"打着打着没声音"这种
    五位说法；包含关系才能把本体登记的口语真正用上。短词（<min_phrase）不做包含，
    否则"打呼""失眠"会把整个分支点亮，精确命中就失去区分度了。

    权重必须带出来：条目自己的说法和概念继承的说法差别很大，只返回 id 会让两者
    在重排里拿同一个加成。
    """
    if not terms and not needle:
        return {}
    rows = conn.execute(
        """SELECT a.assertion_id, max(al.weight) AS weight
           FROM knowledge.assertion_aliases al
           JOIN knowledge.assertions a USING (assertion_id)
           WHERE a.status = 'published'
             AND a.corpus_version = (SELECT corpus_version FROM knowledge.activation WHERE id = 1)
             AND (lower(al.term) = ANY(%s)
                  OR (%s <> '' AND char_length(replace(al.term, ' ', '')) >= %s
                      AND strpos(%s, replace(lower(al.term), ' ', '')) > 0))
           GROUP BY a.assertion_id
           ORDER BY weight DESC, a.assertion_id""",
        ([term.casefold() for term in terms], needle, min_phrase, needle.replace(" ", "")),
    ).fetchall()
    return {row["assertion_id"]: float(row["weight"]) for row in rows}


def fetch_lexical_candidates(
    conn: Connection, tokens: Sequence[str], corpus_version: str, limit: int
) -> list[str]:
    """按词元的 IDF 加权覆盖面截断候选，而不是按重叠词元的个数。

    个数把"便秘+纤维"（各只有一条文档提到）和"一次+一点"（几百条文档都有）算成同等权重，
    再用 assertion_id 打破平局——罕见词真正指向的条目会在 BM25 之前就被截掉，
    后面按候选算覆盖率时还会连带把它误判成语料外问题。
    """
    if not tokens:
        return []
    rows = conn.execute(
        """SELECT si.assertion_id
           FROM knowledge.search_index si
           JOIN knowledge.assertions a USING (assertion_id)
           CROSS JOIN LATERAL (
               SELECT coalesce(sum(ts.idf), 0)::double precision AS weight
               FROM knowledge.token_stats ts
               WHERE ts.token = ANY(%s::text[]) AND jsonb_exists(si.token_tf, ts.token)
           ) matched
           WHERE si.tokens && %s::text[] AND a.status = 'published' AND a.corpus_version = %s
           ORDER BY matched.weight DESC, si.assertion_id
           LIMIT %s""",
        (list(tokens), list(tokens), corpus_version, limit),
    ).fetchall()
    return [row["assertion_id"] for row in rows]


def fetch_structural_candidates(
    conn: Connection, prefixes: Sequence[str], corpus_version: str, limit: int
) -> list[str]:
    """子树遍历用 slug 前缀：概念路径即层级，不需要额外的树类型。"""
    if not prefixes:
        return []
    patterns = [f"{prefix}/%" for prefix in prefixes]
    rows = conn.execute(
        """SELECT a.assertion_id
           FROM knowledge.assertions a
           WHERE a.status = 'published' AND a.corpus_version = %s
             AND (a.primary_concept = ANY(%s) OR a.primary_concept LIKE ANY(%s::text[]))
           ORDER BY a.primary_concept, a.assertion_id
           LIMIT %s""",
        (corpus_version, list(prefixes), patterns, limit),
    ).fetchall()
    return [row["assertion_id"] for row in rows]


def fetch_concept_slugs(conn: Connection, slugs: Sequence[str]) -> list[str]:
    """调用方声明的概念路径里，本体确实登记了的那一份。"""
    if not slugs:
        return []
    rows = conn.execute(
        "SELECT slug FROM knowledge.concepts WHERE slug = ANY(%s) ORDER BY slug",
        (list(slugs),),
    ).fetchall()
    return [row["slug"] for row in rows]


def fetch_domain_slugs(conn: Connection) -> list[str]:
    """一级域 slug：概念写错时给调用方一个能对上的候选清单。"""
    rows = conn.execute("SELECT slug FROM knowledge.concepts WHERE level = 1 ORDER BY sort")
    return [row["slug"] for row in rows]


def fetch_scene_vocabulary(conn: Connection) -> list[str]:
    """生效语料里真正标注过的场景 slug，不写死在代码里。"""
    rows = conn.execute(
        """SELECT DISTINCT scene
           FROM knowledge.assertions
           CROSS JOIN LATERAL unnest(scenes) AS scene
           WHERE status = 'published'
             AND corpus_version = (SELECT corpus_version FROM knowledge.activation WHERE id = 1)
           ORDER BY scene"""
    ).fetchall()
    return [row["scene"] for row in rows]


def fetch_fuzzy_candidates(
    conn: Connection, text: str, corpus_version: str, limit: int
) -> list[str]:
    if len(text.strip()) < 2:
        return []
    rows = conn.execute(
        """SELECT si.assertion_id
           FROM knowledge.search_index si
           JOIN knowledge.assertions a USING (assertion_id)
           WHERE a.status = 'published' AND a.corpus_version = %s
             AND similarity(si.trigram_text, %s) > 0.05
           ORDER BY similarity(si.trigram_text, %s) DESC, si.assertion_id
           LIMIT %s""",
        (corpus_version, text, text, limit),
    ).fetchall()
    return [row["assertion_id"] for row in rows]


# 转介目标只存概念路径，中文标题在读取时从概念表联结出来：本体改名不需要重编译语料，
# 也不会在断言表里留下第二份标题真相。悬空 slug 在构建期就被 corpus 拦下，这里按内连接
# 自然丢弃，宁可不念也不给模型一个查不到名字的假去向。
ASSERTION_COLUMNS = """a.assertion_id, a.title, a.predicate, a.primary_concept,
    a.related_concepts, a.body, a.payload, a.audience, a.scenes, a.uncertainty,
    a.applicability, a.safety_class, a.requires_referral, a.referral_concepts,
    COALESCE((SELECT jsonb_agg(jsonb_build_object('slug', s, 'title_zh', c.title_zh)
                               ORDER BY ord)
              FROM unnest(a.referral_concepts) WITH ORDINALITY AS x(s, ord)
              JOIN knowledge.concepts c ON c.slug = x.s), '[]'::jsonb)
        AS referral_targets,
    a.contraindications, a.evidence_quality, a.evidence_direction,
    a.recommendation_strength, a.status, a.corpus_version, a.stale_after, a.note"""


def fetch_assertion_rows(
    conn: Connection, assertion_ids: Sequence[str]
) -> dict[str, dict[str, Any]]:
    if not assertion_ids:
        return {}
    rows = conn.execute(
        f"""SELECT {ASSERTION_COLUMNS} FROM knowledge.assertions a
            WHERE a.assertion_id = ANY(%s)""",
        (list(assertion_ids),),
    ).fetchall()
    return {row["assertion_id"]: dict(row) for row in rows}


def fetch_citation_rows(
    conn: Connection, assertion_ids: Sequence[str]
) -> dict[str, list[dict[str, Any]]]:
    if not assertion_ids:
        return {}
    # 联结锚点表：引用指向的段落若已不在抽取正文里，这条引用就不该出现在结果里。
    rows = conn.execute(
        """SELECT s.assertion_id, s.source_id, s.locator, s.quote, s.note, s.ordinality
           FROM knowledge.assertion_sources s
           JOIN knowledge.excerpt_sections x
             ON x.source_id = s.source_id AND x.locator = s.locator
           WHERE s.assertion_id = ANY(%s)
           ORDER BY s.assertion_id, s.ordinality""",
        (list(assertion_ids),),
    ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["assertion_id"], []).append(dict(row))
    return grouped


def fetch_index_rows(conn: Connection, assertion_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    if not assertion_ids:
        return {}
    rows = conn.execute(
        """SELECT assertion_id, token_tf, token_count FROM knowledge.search_index
           WHERE assertion_id = ANY(%s)""",
        (list(assertion_ids),),
    ).fetchall()
    return {row["assertion_id"]: dict(row) for row in rows}


def record_retrieval_event(
    conn: Connection,
    corpus_version: str | None,
    query: str,
    strategies: Sequence[str],
    hit_ids: Sequence[str],
    scores: Sequence[float],
    gap: bool,
    latency_ms: int | None,
    intent: str | None = None,
) -> None:
    conn.execute(
        """INSERT INTO knowledge.retrieval_events(corpus_version, query_sha256, intent,
                strategies, hit_ids, scores, hit_count, gap, latency_ms)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            corpus_version,
            _sha(query),
            intent,
            list(strategies),
            list(hit_ids),
            list(scores),
            len(hit_ids),
            gap,
            latency_ms,
        ),
    )


def fetch_capability_map(conn: Connection) -> dict[str, Any]:
    """按一级域统计库里有多少能引用的东西，供智能体说明自己的知识边界。

    口径与检索层一致：只算生效版本的 published 条目，缺口只算当前版本声明的那些。
    "细分主题"是本体在这一类下的三级落点，光有它与"缺口"两个数，读者会自己去做减法，
    而 `compute_gaps` 把"别的条目在 related_concepts 里提到过"也算作写过——所以那一步减法
    会高估。这里把三种主题分开数（专门写过 / 只被顺带提到 / 声明没有出处），模型就不用猜。
    """
    version = active_version(conn)
    rows = conn.execute(
        """WITH leaf AS (
                    SELECT split_part(path, '/', 1) AS domain, slug, level
                      FROM knowledge.concepts
               ), written AS (
                    SELECT DISTINCT primary_concept AS slug
                      FROM knowledge.assertions
                     WHERE status = %s AND corpus_version = %s
               ), mentioned AS (
                    SELECT DISTINCT rc AS slug
                      FROM knowledge.assertions a, unnest(a.related_concepts) AS rc
                     WHERE a.status = %s AND a.corpus_version = %s
               ), declared AS (
                    SELECT DISTINCT concept_slug AS slug
                      FROM knowledge.gaps WHERE corpus_version = %s
               ), entries AS (
                    SELECT split_part(c.path, '/', 1) AS domain, count(*) AS published
                      FROM knowledge.assertions a
                      JOIN knowledge.concepts c ON c.slug = a.primary_concept
                     WHERE a.status = %s AND a.corpus_version = %s GROUP BY 1
               )
               SELECT d.slug, d.title_zh,
                      coalesce(e.published, 0) AS published,
                      count(l.slug) FILTER (WHERE l.level = 3) AS topics,
                      count(l.slug) FILTER (WHERE l.level = 3 AND w.slug IS NOT NULL) AS written,
                      count(l.slug) FILTER (
                          WHERE l.level = 3 AND w.slug IS NULL AND m.slug IS NOT NULL
                      ) AS mentioned,
                      count(l.slug) FILTER (WHERE l.level = 3 AND g.slug IS NOT NULL) AS gaps
                 FROM knowledge.concepts d
                 LEFT JOIN leaf l ON l.domain = d.slug
                 LEFT JOIN written w ON w.slug = l.slug
                 LEFT JOIN mentioned m ON m.slug = l.slug
                 LEFT JOIN declared g ON g.slug = l.slug
                 LEFT JOIN entries e ON e.domain = d.slug
                WHERE d.level = 1
                GROUP BY d.slug, d.title_zh, d.sort, e.published
                ORDER BY d.sort""",
        (
            ReviewStatus.PUBLISHED.value,
            version,
            ReviewStatus.PUBLISHED.value,
            version,
            version,
            ReviewStatus.PUBLISHED.value,
            version,
        ),
    ).fetchall()
    return {"corpus_version": version, "domains": [dict(row) for row in rows]}


def fetch_stats(conn: Connection) -> dict[str, Any]:
    version = active_version(conn)
    counts = conn.execute(
        """SELECT
               (SELECT count(*) FROM knowledge.concepts) AS concepts,
               (SELECT count(*) FROM knowledge.sources) AS sources,
               (SELECT count(*) FROM knowledge.excerpt_sections) AS sections,
               (SELECT count(*) FROM knowledge.assertions) AS assertions,
               (SELECT count(*) FROM knowledge.assertions
                  WHERE status = %s) AS published,
               (SELECT count(*) FROM knowledge.gaps WHERE corpus_version = %s) AS gaps,
               (SELECT count(*) FROM knowledge.search_index) AS indexed""",
        (ReviewStatus.PUBLISHED.value, version),
    ).fetchone()
    stats = conn.execute("SELECT key, value FROM knowledge.corpus_stats").fetchall()
    return {
        "corpus_version": version,
        "counts": dict(counts),
        "metrics": {row["key"]: row["value"] for row in stats},
    }


def log_eval_run(
    conn: Connection,
    corpus_version: str | None,
    strategy_set: str,
    case_count: int,
    metrics: dict[str, float],
    failures: list[dict[str, Any]],
    passed: bool,
) -> None:
    conn.execute(
        """INSERT INTO knowledge.eval_runs(corpus_version, strategy_set, case_count,
                metrics, failures, passed)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (corpus_version, strategy_set, case_count, Jsonb(metrics), Jsonb(failures), passed),
    )


def replace_eval_cases(conn: Connection, cases: Sequence[dict[str, Any]]) -> int:
    conn.execute("DELETE FROM knowledge.eval_cases")
    for case in cases:
        conn.execute(
            """INSERT INTO knowledge.eval_cases(case_id, query, expect_any, expect_none,
                    forbidden_any, must_be_empty, min_hits, audience, tags, note)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                case["case_id"],
                case["query"],
                list(case.get("expect_any") or []),
                list(case.get("expect_none") or []),
                list(case.get("forbidden_any") or []),
                bool(case.get("must_be_empty", False)),
                int(case.get("min_hits", 1)),
                Jsonb(case.get("audience") or {}),
                list(case.get("tags") or []),
                case.get("note"),
            ),
        )
    return len(cases)


def fetch_eval_cases(conn: Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM knowledge.eval_cases ORDER BY case_id").fetchall()
    return [dict(row) for row in rows]


def load_json(value: Any) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return value
    return json.loads(value)


def assertion_from_row(row: dict[str, Any], citations: Sequence[Citation] = ()) -> Assertion:
    """数据库行 → 领域断言。列与字段的对应关系只在这里出现一次。"""
    payload = load_json(row.get("payload"))
    quantity = payload.get("quantity") or {}
    uncertainty = load_json(row.get("uncertainty"))
    return Assertion(
        assertion_id=row["assertion_id"],
        title=row["title"],
        predicate=Predicate(row["predicate"]),
        primary_concept=row["primary_concept"],
        body=row["body"],
        related_concepts=tuple(row.get("related_concepts") or ()),
        quantity=(
            Quantity(
                value=quantity.get("value"),
                low=quantity.get("low"),
                high=quantity.get("high"),
                unit=quantity.get("unit"),
                basis=quantity.get("basis"),
                comparison=quantity.get("comparison"),
            )
            if quantity
            else None
        ),
        audience=Audience(**load_json(row.get("audience"))),
        scenes=tuple(row.get("scenes") or ()),
        uncertainty=(
            Uncertainty(
                interval=uncertainty.get("interval"),
                basis=uncertainty.get("basis"),
                disagreement=uncertainty.get("disagreement"),
            )
            if uncertainty
            else None
        ),
        applicability=Applicability(row["applicability"]),
        safety_class=SafetyClass(row["safety_class"]),
        requires_referral=bool(row["requires_referral"]),
        referral_concepts=tuple(row.get("referral_concepts") or ()),
        referral_targets=tuple(
            ReferralTarget(slug=str(item["slug"]), title_zh=str(item["title_zh"]))
            for item in (row.get("referral_targets") or ())
        ),
        contraindications=tuple(row.get("contraindications") or ()),
        evidence_quality=EvidenceQuality(row["evidence_quality"]),
        evidence_direction=EvidenceDirection(row["evidence_direction"]),
        recommendation_strength=RecommendationStrength(row["recommendation_strength"]),
        citations=tuple(citations),
        status=ReviewStatus(row["status"]),
        stale_after=row.get("stale_after"),
        note=row.get("note"),
    )


def fetch_source_rows(conn: Connection, source_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """出处字段与 HitSource 一一对应，检索层可以直接展开成值对象。"""
    if not source_ids:
        return {}
    rows = conn.execute(
        """SELECT source_id, publisher, title, url, license, evidence_class, credibility_tier
           FROM knowledge.sources WHERE source_id = ANY(%s)""",
        (list(source_ids),),
    ).fetchall()
    return {row["source_id"]: dict(row) for row in rows}


def citation_from_row(row: dict[str, Any]) -> Citation:
    return Citation(
        source_id=row["source_id"],
        locator=row["locator"],
        quote=row["quote"],
        note=row.get("note"),
    )


def evidence_quality(row: dict[str, Any]) -> EvidenceQuality:
    return EvidenceQuality(row["evidence_quality"])


def predicate_of(row: dict[str, Any]) -> Predicate:
    return Predicate(row["predicate"])


def connect(database_url: str) -> Connection:
    """构建脚本用的独立连接：一次构建一个事务，失败整体回滚。"""
    return psycopg.connect(database_url, autocommit=False, row_factory=dict_row)
