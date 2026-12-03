"""语料文件的读取、引文校验与编译。

knowledge/ 目录是知识体系的真源：
  taxonomy.yaml            概念层（本体）
  sources/<publisher>.yaml 来源登记（出处、许可、证据类别）
  extracted/<月>/*.txt     抽取正文（提交进仓库，是引文校验的对照物）
  raw/<月>/*.html          原始网页（体积大且可再抓取，不进仓库）
  corpus/<域>.yaml         断言层（我们真正供给模型的知识条目）

编译只做"能不能进库"的判断，不写数据库：所有规则都是纯函数，
因此同一份文件必须永远编出同一结果，测试也能直接断言中间产物。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.modules.knowledge.domain.errors import CorpusError
from app.modules.knowledge.domain.governance import parse_date, resolve_stale_after
from app.modules.knowledge.domain.models import (
    Applicability,
    Assertion,
    Audience,
    Citation,
    EvidenceClass,
    EvidenceDirection,
    EvidenceQuality,
    ExcerptSection,
    LicenseClass,
    Predicate,
    Quantity,
    RecommendationStrength,
    ReviewStatus,
    SafetyClass,
    Source,
    Uncertainty,
    normalize_audience,
)
from app.modules.knowledge.domain.taxonomy import Taxonomy, load_taxonomy_file

SOURCES_SCHEMA = "jwh-knowledge-sources/1"
CORPUS_SCHEMA = "jwh-knowledge-corpus/1"
SECTION_MARKER = re.compile(r"^\[\[SECTION:(.+)\]\]\s*$")
MIN_SECTION_CHARS = 24
MIN_QUOTE_CHARS = 8
MAX_QUOTE_CHARS = 1200
# reference-only 来源对外只允许"短引文 + 自有转述 + 出处链接"，这是那条上限的机器版本。
REFERENCE_ONLY_QUOTE_CHARS = 400
# 登记文件里的这些键属于单篇文档，其余顶层键是出版者级别的默认值。
_DOCUMENT_KEYS = {"id", "title", "url", "raw", "extracted", "topics", "status", "status_note"}
# 只有这批键之外的字段才作为"整份登记文件的默认值"下发到每个文档。
_DEFAULTABLE_KEYS_EXCLUDED = _DOCUMENT_KEYS | {"schema", "documents"}

# 引文比对时统一掉的排版差异：这些字符在原文与抄录之间不该造成失配。
_QUOTE_REPLACEMENTS = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        "−": "-",
        "…": "...",
        " ": " ",
        "•": " ",
    }
)


def repo_root() -> Path:
    """向上找到含 knowledge/taxonomy.yaml 的目录，即仓库根。"""
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "knowledge" / "taxonomy.yaml").is_file():
            return candidate
    raise CorpusError("未能定位仓库根：找不到 knowledge/taxonomy.yaml")


# --------------------------------------------------------------------------- 来源登记


@dataclass(frozen=True, slots=True)
class SourceRecord:
    """一条来源登记 + 它在本地的抽取文本位置。"""

    source: Source
    extracted_path: Path | None
    raw_path: Path | None


@dataclass(slots=True)
class SourceRegistry:
    records: list[SourceRecord] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)

    def by_id(self) -> dict[str, SourceRecord]:
        return {record.source.source_id: record for record in self.records}


def _slugify(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw).casefold().strip()
    text = re.sub(r"[^\w\s./-]", "", text, flags=re.UNICODE)
    text = re.sub(r"[\s_/]+", "-", text)
    return re.sub(r"-{2,}", "-", text).strip("-")


def _date(value: object) -> str | None:
    if value in (None, ""):
        return None
    return str(value).strip()


def load_source_registry(root: Path) -> SourceRegistry:
    registry = SourceRegistry()
    folder = root / "knowledge" / "sources"
    if not folder.is_dir():
        registry.findings.append("缺少 knowledge/sources/ 来源登记目录")
        return registry
    for path in sorted(folder.glob("*.yaml")):
        document = _read_yaml(path)
        if document.get("schema") != SOURCES_SCHEMA:
            raise CorpusError(f"{path.name} 缺少 schema: {SOURCES_SCHEMA}")
        defaults = {
            key: value for key, value in document.items() if key not in _DEFAULTABLE_KEYS_EXCLUDED
        }
        for position, item in enumerate(document.get("documents") or []):
            where = f"{path.name}.documents[{position}]"
            record, finding = _source_record(defaults, item, root, where)
            if finding:
                registry.findings.append(finding)
            if record:
                registry.records.append(record)
    _dedupe_findings(registry.findings)
    return registry


def _source_record(
    defaults: dict, item: dict, root: Path, where: str
) -> tuple[SourceRecord | None, str | None]:
    if not isinstance(item, dict):
        raise CorpusError(f"{where} 必须是映射")
    merged = {**defaults, **item}
    source_id = str(merged.get("id", "")).strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_]{2,79}", source_id):
        raise CorpusError(f"{where} 的来源 id 非法：{source_id!r}")
    extracted_rel = merged.get("extracted")
    raw_rel = merged.get("raw")
    extracted_path = (root / str(extracted_rel)).resolve() if extracted_rel else None
    raw_path = (root / str(raw_rel)).resolve() if raw_rel else None
    status = str(merged.get("status", "ok")).strip()
    if status != "ok":
        # 抓取失败的来源仍然登记，让"缺口"是可见的事实而不是沉默。
        return (
            SourceRecord(
                source=_build_source(merged, source_id, status, raw_path, extracted_path),
                extracted_path=None,
                raw_path=None,
            ),
            None,
        )
    if extracted_path is None or not extracted_path.is_file():
        return None, f"{where} 抽取文本缺失，已跳过：{extracted_rel}"
    text = extracted_path.read_text(encoding="utf-8", errors="replace")
    if len(text.strip()) < MIN_SECTION_CHARS:
        return None, f"{where} 抽取文本过短，已跳过：{extracted_rel}"
    return (
        SourceRecord(
            source=_build_source(merged, source_id, status, raw_path, extracted_path, text),
            extracted_path=extracted_path,
            raw_path=raw_path,
        ),
        None,
    )


def _build_source(
    merged: dict,
    source_id: str,
    status: str,
    raw_path: Path | None,
    extracted_path: Path | None,
    text: str | None = None,
) -> Source:
    return Source(
        source_id=source_id,
        publisher=str(merged.get("publisher", "")).strip(),
        publisher_slug=str(merged.get("publisher_slug", "")).strip(),
        title=str(merged.get("title", "")).strip(),
        url=str(merged.get("url", "")).strip(),
        license=str(merged.get("license", "")).strip(),
        license_class=LicenseClass(str(merged.get("license_class", "reference-only"))),
        evidence_class=EvidenceClass(str(merged.get("evidence_class", "authoritative-website"))),
        credibility_tier=int(merged.get("credibility_tier", 3)),
        accessed_at=_date(merged.get("accessed_at")) or "",
        language=str(merged.get("language", "en")),
        http_status=int(merged["http_status"]) if merged.get("http_status") else None,
        content_type=(str(merged.get("content_type")) if merged.get("content_type") else None),
        raw_path=_rel(raw_path) if raw_path else None,
        extracted_path=_rel(extracted_path) if extracted_path else None,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None,
        bytes=len(text.encode("utf-8")) if text else None,
        topics=tuple(str(t).strip() for t in (merged.get("topics") or []) if str(t).strip()),
        status=status,
        status_note=(str(merged["status_note"]).strip() if merged.get("status_note") else None),
        recheck_after=_date(merged.get("recheck_after")),
    )


def _rel(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return path.relative_to(repo_root()).as_posix()
    except ValueError:
        return path.as_posix()


# --------------------------------------------------------------------------- 正文切分


def split_sections(source_id: str, text: str) -> list[ExcerptSection]:
    """按 [[SECTION:标题]] 切段，locator 用标题slug，重复时追加序号。

    第一个标记之前的内容属于站点导航与版权样板，不进锚点：引文只能引用
    真正的正文，否则"已验证"会变成对样板文字的验证。
    """
    buckets: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        match = SECTION_MARKER.match(line.strip())
        if match:
            current = []
            buckets.append((match.group(1).strip(), current))
            continue
        if current is not None:
            current.append(line)
    sections: list[ExcerptSection] = []
    seen: dict[str, int] = {}
    for ordinality, (heading, lines) in enumerate(buckets, start=1):
        body = "\n".join(lines).strip()
        if len(body) < MIN_SECTION_CHARS:
            continue
        base = "#" + (_slugify(heading) or "section")
        count = seen.get(base, 0)
        seen[base] = count + 1
        locator = base if count == 0 else f"{base}-{count + 1}"
        sections.append(
            ExcerptSection(
                source_id=source_id,
                locator=locator,
                heading=heading,
                body=body,
                body_sha256=hashlib.sha256(normalize_for_match(body).encode("utf-8")).hexdigest(),
                ordinality=ordinality,
            )
        )
    return sections


def whole_document_section(source_id: str, text: str) -> ExcerptSection | None:
    """没有标题锚点的正文（PDF、摘要、数据导出）整篇作为一个锚点。

    这类文件本身不含导航样板，因此"第一个标记之前丢弃"的规则在这里不适用；
    没有锚点就无法验证引文，宁可用一个粗锚点也不能让来源变成不可引用。
    """
    body = text.strip()
    if len(body) < MIN_SECTION_CHARS:
        return None
    return ExcerptSection(
        source_id=source_id,
        locator="#全文",
        heading="全文",
        body=body,
        body_sha256=hashlib.sha256(normalize_for_match(body).encode("utf-8")).hexdigest(),
        ordinality=1,
    )


def normalize_for_match(text: str) -> str:
    """引文比对用的归一化：全角转半角、统一引号破折号、折叠空白、casefold。"""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTE_REPLACEMENTS)
    return " ".join(text.split()).casefold()


# --------------------------------------------------------------------------- 断言语料


@dataclass(slots=True)
class CorpusBuild:
    sources: list[Source] = field(default_factory=list)
    sections: list[ExcerptSection] = field(default_factory=list)
    assertions: list[Assertion] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    gaps: list[tuple[str, str]] = field(default_factory=list)

    def sections_by_source(self) -> dict[str, list[ExcerptSection]]:
        grouped: dict[str, list[ExcerptSection]] = {}
        for section in self.sections:
            grouped.setdefault(section.source_id, []).append(section)
        return grouped

    def counts(self) -> dict[str, int]:
        published = [a for a in self.assertions if a.status is ReviewStatus.PUBLISHED]
        return {
            "sources": len(self.sources),
            "sections": len(self.sections),
            "assertions": len(self.assertions),
            "published": len(published),
            "draft": len(self.assertions) - len(published),
            "gaps": len(self.gaps),
        }


def compile_corpus(
    root: Path,
    taxonomy: Taxonomy | None = None,
    only_files: tuple[str, ...] = (),
) -> CorpusBuild:
    """编译语料。only_files 只挑这几个断言文件——分域编写时可以单独校验自己那份，
    不必因为别人正在写一半的文件而看到无关的报错。"""
    taxonomy = taxonomy or load_taxonomy_file(root / "knowledge" / "taxonomy.yaml")
    build = CorpusBuild()
    registry = load_source_registry(root)
    build.findings.extend(registry.findings)
    sections_by_source: dict[str, list[ExcerptSection]] = {}
    sources_by_id: dict[str, Source] = {}
    for record in registry.records:
        build.sources.append(record.source)
        sources_by_id[record.source.source_id] = record.source
        if record.extracted_path is None:
            continue
        if record.source.license_class is LicenseClass.RESTRICTED:
            # 许可不明的来源只留元数据：正文不进库，就不可能被引成"我们的内容"。
            build.findings.append(f"来源 {record.source.source_id} 许可为 restricted，正文不入库")
            continue
        text = record.extracted_path.read_text(encoding="utf-8", errors="replace")
        sections = split_sections(record.source.source_id, text)
        if not sections:
            fallback = whole_document_section(record.source.source_id, text)
            if fallback is not None:
                sections = [fallback]
        build.sections.extend(sections)
        sections_by_source[record.source.source_id] = sections
    folder = root / "knowledge" / "corpus"
    if not folder.is_dir():
        build.findings.append("缺少 knowledge/corpus/ 断言语料目录")
        build.gaps = compute_gaps(taxonomy, build.assertions)
        return build
    paths = sorted(folder.glob("*.yaml"))
    if only_files:
        wanted = {name if name.endswith(".yaml") else f"{name}.yaml" for name in only_files}
        paths = [path for path in paths if path.name in wanted]
        if len(paths) != len(wanted):
            missing = wanted.difference(path.name for path in paths)
            raise CorpusError(f"断言文件不存在：{'、'.join(sorted(missing))}")
    for path in paths:
        document = _read_yaml(path)
        if document.get("schema") != CORPUS_SCHEMA:
            raise CorpusError(f"{path.name} 缺少 schema: {CORPUS_SCHEMA}")
        for position, item in enumerate(document.get("assertions") or []):
            assertion, findings = _assertion(
                item, taxonomy, sections_by_source, f"{path.name}.assertions[{position}]"
            )
            build.findings.extend(findings)
            if assertion:
                build.assertions.append(assertion)
    build.findings.extend(_licence_rules(sources_by_id, build.assertions))
    _dedupe_findings(build.findings)
    build.gaps = () if only_files else compute_gaps(taxonomy, build.assertions)
    return build


def _licence_rules(sources: dict[str, Source], assertions: list[Assertion]) -> list[str]:
    """许可合规检查（docs/11 §12 License 行）：违规条目不能进召回。

    reference-only 只允许"短引文 + 自有转述 + 出处链接"，因此引文长度有硬上限；
    restricted 的正文压根不建锚点，任何指向它的引文都会在校验时掉出来。
    """
    findings: list[str] = []
    for assertion in assertions:
        if assertion.status is not ReviewStatus.PUBLISHED:
            continue
        for citation in assertion.citations:
            source = sources.get(citation.source_id)
            if source is None:
                continue
            if source.license_class is LicenseClass.RESTRICTED:
                findings.append(
                    f"{assertion.assertion_id} 引用了 restricted 来源 {citation.source_id}"
                )
            elif (
                source.license_class is LicenseClass.REFERENCE_ONLY
                and len(citation.quote) > REFERENCE_ONLY_QUOTE_CHARS
            ):
                findings.append(
                    f"{assertion.assertion_id} 对 {citation.source_id} 的引文超过 "
                    f"{REFERENCE_ONLY_QUOTE_CHARS} 字上限"
                )
    return findings


def _read_yaml(path: Path) -> dict:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CorpusError(f"{path.name} 解析失败：{exc}") from exc
    if not isinstance(document, dict):
        raise CorpusError(f"{path.name} 顶层必须是映射")
    return document


def _dedupe_findings(findings: list[str]) -> None:
    unique = sorted(set(findings))
    findings.clear()
    findings.extend(unique)


def compute_gaps(taxonomy: Taxonomy, assertions: list[Assertion]) -> list[tuple[str, str]]:
    """没有任何已发布断言覆盖的落点概念即为知识缺口。"""
    covered: set[str] = set()
    for assertion in assertions:
        if assertion.status is not ReviewStatus.PUBLISHED:
            continue
        for slug in (assertion.primary_concept, *assertion.related_concepts):
            covered.update(taxonomy.path_slugs(slug))
        covered.add(assertion.primary_concept)
    return [(slug, "no-source") for slug in taxonomy.level_slugs(3) if slug not in covered]


def _assertion(
    item: dict,
    taxonomy: Taxonomy,
    sections_by_source: dict[str, list[ExcerptSection]],
    where: str,
) -> tuple[Assertion | None, list[str]]:
    if not isinstance(item, dict):
        raise CorpusError(f"{where} 必须是映射")
    findings: list[str] = []
    assertion_id = str(item.get("id", "")).strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.:/-]{2,159}", assertion_id):
        raise CorpusError(f"{where} 的断言 id 非法：{assertion_id!r}")
    concept = str(item.get("concept", "")).strip()
    if not taxonomy.exists(concept):
        raise CorpusError(f"{where} 的概念不存在：{concept}")
    body = str(item.get("body", "")).strip()
    if len(body) < 8:
        raise CorpusError(f"{where} 的 body 过短")
    related = _slugs(item.get("related_concepts"), taxonomy, f"{where}.related_concepts", findings)
    referrals = _slugs(
        item.get("referral_concepts"), taxonomy, f"{where}.referral_concepts", findings
    )
    evidence = _dict(item.get("evidence"))
    citations, citation_findings = _citations(item.get("citations"), sections_by_source, where)
    findings.extend(citation_findings)
    status = ReviewStatus(str(item.get("status", "draft")).strip() or "draft")
    quote_verified = bool(citations) and all(citation.locator for citation in citations)
    if status is ReviewStatus.PUBLISHED and not quote_verified:
        findings.append(f"{where} 状态为 published 但引文未全部校验通过，已按 draft 处理")
        status = ReviewStatus.DRAFT
    quantity = _quantity(item.get("quantity"))
    uncertainty = _uncertainty(item.get("uncertainty"))
    safety_class = _safety_for(item, taxonomy, concept)
    # 复核期限在编译期定下来：库里必须只由语料决定，不能让构建日期参与"这条过期了没有"。
    stale_after = resolve_stale_after(
        status=status,
        safety_class=safety_class,
        reviewed_at=item.get("reviewed_at"),
        declared=item.get("stale_after"),
    )
    # 写坏了的期限会被政策值悄悄顶掉，那等于作者以为这条 2027 年要回头看、系统却当成
    # 永不过期。报出来，不让它静默。
    if (
        status is ReviewStatus.PUBLISHED
        and item.get("stale_after")
        and not parse_date(item.get("stale_after"))
    ):
        findings.append(
            f"{where} 声明的 stale_after 不是 ISO 日期：{item['stale_after']!r}，已按政策推导"
        )
    if status is ReviewStatus.PUBLISHED and not stale_after:
        findings.append(
            f"{where} 已发布但定不出复核期限：声明一个 stale_after，或写一个能解析的 reviewed_at"
        )
    assertion = Assertion(
        assertion_id=assertion_id,
        title=str(item.get("title", "")).strip() or concept,
        predicate=Predicate(str(item.get("predicate", "definition"))),
        primary_concept=concept,
        body=body,
        related_concepts=related,
        quantity=quantity,
        audience=_audience(item.get("audience")),
        scenes=_texts(item.get("scenes")),
        uncertainty=uncertainty,
        applicability=Applicability(str(item.get("applicability", "background"))),
        safety_class=safety_class,
        requires_referral=bool(item.get("requires_referral", False)),
        referral_concepts=referrals,
        contraindications=_texts(item.get("contraindications")),
        evidence_quality=EvidenceQuality(str(evidence.get("quality", "low"))),
        evidence_direction=EvidenceDirection(str(evidence.get("direction", "limited"))),
        recommendation_strength=RecommendationStrength(
            str(evidence.get("strength", "not-a-recommendation"))
        ),
        citations=citations,
        aliases=_texts(item.get("aliases")),
        status=status,
        reviewed_by=(str(item["reviewed_by"]) if item.get("reviewed_by") else None),
        reviewed_at=_date(item.get("reviewed_at")),
        stale_after=stale_after,
        supersedes=(str(item["supersedes"]) if item.get("supersedes") else None),
        note=(str(item["note"]).strip() if item.get("note") else None),
    )
    findings.extend(_assertion_rules(assertion, evidence))
    return assertion, findings


def _texts(raw: object) -> tuple[str, ...]:
    return tuple(str(v).strip() for v in (raw or []) if str(v).strip())


def _slugs(raw: object, taxonomy: Taxonomy, where: str, findings: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    for value in raw or []:
        slug = str(value).strip()
        if not slug:
            continue
        if not taxonomy.exists(slug):
            findings.append(f"{where} 引用了不存在的概念：{slug}")
            continue
        out.append(slug)
    return tuple(out)


def _safety_for(item: dict, taxonomy: Taxonomy, concept: str) -> SafetyClass:
    """断言不写安全等级时继承概念的默认等级（继承在加载本体时已解析完）。"""
    raw = item.get("safety_class")
    if raw in (None, ""):
        return taxonomy.concepts[concept].safety_class
    return SafetyClass(str(raw).strip())


def _dict(raw: object) -> dict:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise CorpusError(f"期望映射，实际是 {type(raw).__name__}")
    return raw


def _audience(raw: object) -> Audience:
    try:
        normalized = normalize_audience(_dict(raw))
    except ValueError as error:
        raise CorpusError(str(error)) from error
    return Audience(**normalized)


def _quantity(raw: object) -> Quantity | None:
    if raw in (None, ""):
        return None
    data = _dict(raw)
    return Quantity(
        value=_number(data.get("value")),
        low=_number(data.get("low")),
        high=_number(data.get("high")),
        unit=(str(data["unit"]).strip() if data.get("unit") else None),
        basis=(str(data["basis"]).strip() if data.get("basis") else None),
        comparison=(str(data["comparison"]).strip() if data.get("comparison") else None),
    )


def _number(raw: object) -> float | None:
    if raw in (None, ""):
        return None
    return float(raw)


def _uncertainty(raw: object) -> Uncertainty | None:
    if raw in (None, ""):
        return None
    data = _dict(raw)
    return Uncertainty(
        interval=(str(data["interval"]).strip() if data.get("interval") else None),
        basis=(str(data["basis"]).strip() if data.get("basis") else None),
        disagreement=(str(data["disagreement"]).strip() if data.get("disagreement") else None),
    )


def _citations(
    raw: object,
    sections_by_source: dict[str, list[ExcerptSection]],
    where: str,
) -> tuple[tuple[Citation, ...], list[str]]:
    """引文逐条比对抽取正文：对不上就丢弃该条并记录，绝不放行"看起来像"的引用。"""
    findings: list[str] = []
    citations: list[Citation] = []
    accepted: set[tuple[str, str, str]] = set()
    for position, item in enumerate(raw or []):
        entry_where = f"{where}.citations[{position}]"
        if not isinstance(item, dict):
            raise CorpusError(f"{entry_where} 必须是映射")
        source_id = str(item.get("source", "")).strip()
        quote = str(item.get("quote", "")).strip()
        if source_id not in sections_by_source:
            findings.append(f"{entry_where} 来源未登记或正文不可用：{source_id}")
            continue
        if len(normalize_for_match(quote)) < MIN_QUOTE_CHARS:
            findings.append(f"{entry_where} 引文过短，无法作为证据")
            continue
        if len(quote) > MAX_QUOTE_CHARS:
            findings.append(f"{entry_where} 引文超过 {MAX_QUOTE_CHARS} 字符")
            continue
        located = locate_quote(quote, sections_by_source[source_id])
        if located is None:
            findings.append(f"{entry_where} 引文在 {source_id} 的抽取正文中找不到，已丢弃")
            continue
        if (declared := str(item.get("locator", "")).strip()) and declared != located.locator:
            findings.append(
                f"{entry_where} 声明的 locator {declared} 与引文实际所在的 "
                f"{located.locator} 不符，按实际位置记录"
            )
        # 同一段原文粘两遍不增加证据，落库时会撞主键，这里直接拒掉。
        key = (source_id, located.locator, normalize_for_match(quote))
        if key in accepted:
            findings.append(f"{entry_where} 与前面一条出处完全重复，已丢弃")
            continue
        accepted.add(key)
        citations.append(
            Citation(
                source_id=source_id,
                locator=located.locator,
                quote=quote,
                note=(str(item["note"]).strip() if item.get("note") else None),
            )
        )
    return tuple(citations), findings


def locate_quote(quote: str, sections: list[ExcerptSection]) -> ExcerptSection | None:
    """返回引文所在段落；命中多段时取最短的那段，定位更精确。"""
    needle = normalize_for_match(quote)
    matches = [section for section in sections if needle in normalize_for_match(section.body)]
    if not matches:
        return None
    return min(matches, key=lambda section: (len(section.body), section.locator))


def _assertion_rules(assertion: Assertion, evidence: dict) -> list[str]:
    """条目级治理规则；违规只记录，最终能否 published 由数据库触发器兜底。"""
    findings: list[str] = []
    where = assertion.assertion_id
    if len(assertion.citations) > 20:
        findings.append(f"{where} 引用来源超过 20 条")
    if assertion.applicability is Applicability.ACTIONABLE and assertion.safety_class in (
        SafetyClass.CLINICAL,
        SafetyClass.CRISIS,
    ):
        findings.append(f"{where} 临床/危机条目不得标为可直接照做（actionable）")
    if assertion.safety_class is SafetyClass.CRISIS:
        if assertion.applicability is not Applicability.EMERGENCY:
            findings.append(f"{where} 危机条目必须是 emergency")
        if not assertion.requires_referral:
            findings.append(f"{where} 危机条目必须给出转介")
    if assertion.quantity is not None:
        interval = assertion.quantity.interval()
        if interval and interval[0] > interval[1]:
            findings.append(f"{where} 数值区间下限大于上限")
    if assertion.status is ReviewStatus.PUBLISHED:
        if not assertion.citations:
            findings.append(f"{where} 已发布但没有任何引用")
        if not assertion.reviewed_by:
            findings.append(f"{where} 已发布但没有审阅人")
    if assertion.predicate is Predicate.RECOMMEND and assertion.status is ReviewStatus.PUBLISHED:
        if evidence.get("quality") not in {"high", "moderate"}:
            findings.append(f"{where} 推荐类断言的证据等级过低")
    if assertion.requires_referral and not assertion.referral_concepts:
        findings.append(f"{where} 声明需要转介但没有转介目标概念")
    return findings
