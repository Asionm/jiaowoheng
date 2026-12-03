"""知识库构建与评测入口。

    .venv/Scripts/python.exe scripts/build_knowledge.py validate
    .venv/Scripts/python.exe scripts/build_knowledge.py load [--activate]
    .venv/Scripts/python.exe scripts/build_knowledge.py fetch <url> --id who_xxx
    .venv/Scripts/python.exe scripts/build_knowledge.py eval [--strict]
    .venv/Scripts/python.exe scripts/build_knowledge.py alias-check [--per-domain 8] [--strict]
    .venv/Scripts/python.exe scripts/build_knowledge.py governance-check [--warn-days 90] [--strict]
    .venv/Scripts/python.exe scripts/build_knowledge.py stats

约定：knowledge/ 是知识真源，数据库只是它的编译产物。构建写库放在一个事务里，
失败整体回滚，不允许出现"改了一半"的语料版本。
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_module
import re
import sys
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.core.config import settings  # noqa: E402
from app.modules.knowledge.application import eval as eval_module  # noqa: E402
from app.modules.knowledge.application import governance, landing, selfcheck  # noqa: E402
from app.modules.knowledge.domain.taxonomy import load_taxonomy_file, validate_taxonomy  # noqa: E402
from app.modules.knowledge.infrastructure import repository as repo  # noqa: E402
from app.modules.knowledge.infrastructure.corpus import (  # noqa: E402
    SOURCES_SCHEMA,
    compile_corpus,
    load_source_registry,
    split_sections,
)

RAW_FOLDER = "knowledge/raw"
EXTRACTED_FOLDER = "knowledge/extracted"
SOURCES_FOLDER = "knowledge/sources"
SKIP_TAGS = {"script", "style", "noscript", "svg", "form", "nav", "footer", "header"}
BLOCK_TAGS = {
    "p",
    "li",
    "br",
    "div",
    "tr",
    "td",
    "th",
    "ul",
    "ol",
    "table",
    "section",
    "article",
    "figcaption",
    "blockquote",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}
HEADING_TAGS = {"h1", "h2", "h3", "h4"}


class _TextExtractor(HTMLParser):
    """把网页转成带 [[SECTION:标题]] 锚点的纯文本。

    只保留标题之后的正文：标题之前是站点导航与版权样板，放进锚点会让
    "引用已验证"变成对样板文字的验证。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0
        self.heading: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in SKIP_TAGS:
            self.skip_depth += 1
        elif tag in HEADING_TAGS:
            self.heading = []
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
        elif tag in HEADING_TAGS and self.heading is not None:
            title = " ".join("".join(self.heading).split()).strip()
            if title:
                self.parts.append(f"\n\n[[SECTION:{title}]]\n")
            self.heading = None
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.heading is not None:
            self.heading.append(data)
        else:
            self.parts.append(data)


def extract_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def corpus_version(root: Path = ROOT) -> str:
    """本体 + 来源登记 + 断言语料 + 抽取正文的共同指纹，即本次构建的语料版本。"""
    digests: list[str] = []
    for folder in ("knowledge/sources", "knowledge/corpus", EXTRACTED_FOLDER):
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            digests.append(f"{path.relative_to(root).as_posix()}:{_file_sha(path)}")
    return "kb-" + hashlib.sha256("\n".join(digests).encode("utf-8")).hexdigest()[:12]


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- fetch


def command_fetch(args: argparse.Namespace) -> int:
    if not args.url.startswith("https://"):
        raise SystemExit("只允许 https 来源")
    month = datetime.now(UTC).strftime("%Y-%m")
    raw_dir = ROOT / RAW_FOLDER / month
    extracted_dir = ROOT / EXTRACTED_FOLDER / month
    raw_dir.mkdir(parents=True, exist_ok=True)
    extracted_dir.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        args.url, headers={"User-Agent": "jiawoheng-knowledge-build/1 (+local dev)"}
    )
    with urllib.request.urlopen(request, timeout=args.timeout) as response:
        markup = response.read().decode("utf-8", errors="replace")
        content_type = response.headers.get("Content-Type", "")
        http_status = response.status
    raw_path = raw_dir / f"{args.id}.html"
    text = extract_text(markup)
    extracted_path = extracted_dir / f"{args.id}.txt"
    raw_path.write_text(markup, encoding="utf-8", newline="\n")
    extracted_path.write_text(text, encoding="utf-8", newline="\n")
    sections = split_sections(args.id, text)
    print(f"saved {raw_path.relative_to(ROOT).as_posix()} http={http_status} bytes={len(markup)}")
    print(f"saved {extracted_path.relative_to(ROOT).as_posix()} sections={len(sections)}")
    print(
        "把下面这段并进 knowledge/sources/ 里对应出版者的 documents：\n"
        f"  - id: {args.id}\n"
        f"    title: {_page_title(markup) or args.id}\n"
        f"    url: {args.url}\n"
        f"    raw: {raw_path.relative_to(ROOT).as_posix()}\n"
        f"    extracted: {extracted_path.relative_to(ROOT).as_posix()}\n"
        f"    accessed_at: '{datetime.now(UTC):%Y-%m-%d}'\n"
        f"    http_status: {http_status}\n"
        f"    content_type: {content_type}"
    )
    for section in sections[: args.show_sections]:
        print(f"    {section.locator}  {section.heading}")
    return 0


def _page_title(markup: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", markup, flags=re.S | re.I)
    if not match:
        return ""
    return " ".join(html_module.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).split())


# --------------------------------------------------------------------------- register

# knowledge/manifest/sources.lock.yaml 是抓取现场的证据（URL、HTTP 状态、字节指纹）；
# knowledge/sources/*.yaml 是我们真正使用的登记表。登记表按出版者切分，把出版者级别的
# 字段提成文件级默认值，只在个别条目上覆盖，便于人工审阅而不必逐条重复。
LOCK_FILE = ROOT / "knowledge" / "manifest" / "sources.lock.yaml"

# (evidence_class, credibility_tier)：按出版者给基线，个别条目可覆盖。
PUBLISHER_PROFILE = {
    "medlineplus": ("reference-database", 2),
    "who": ("guideline", 1),
    "whoht": ("authoritative-website", 1),
    "nimh": ("authoritative-website", 1),
    "ninds": ("authoritative-website", 1),
    "nia": ("authoritative-website", 1),
    "nhlbi": ("authoritative-website", 1),
    "niddk": ("authoritative-website", 1),
    "dga": ("guideline", 1),
    "pubmed": ("single-study", 2),
    "cnsoc": ("consensus-statement", 2),
    "off": ("reference-database", 3),
}

# license_class 描述"我们能怎么用"，不是出版者的口号：中国营养学会页面页脚写"版权所有"，
# 但其数值结论可以带出处短引（受下面的引文长度上限约束），因此按 reference-only 登记，
# license 原文仍逐字保留，避免把使用策略伪装成出版者的授权。
LICENSE_CLASS_OVERRIDE = {"cnsoc": "reference-only"}

# 同一出版者内按标题微调证据等级：PubMed 里混着系统综述与 RCT，一刀切成 single-study
# 会让推荐类断言的证据判定失真。
_EVIDENCE_BY_TITLE = (
    (("systematic review", "meta-analysis", "meganalysis"), "systematic-review"),
    (("randomized controlled", "clinical trial", " rct"), "rct"),
    (("cohort", "prospective study", "nhanes"), "cohort-study"),
)


def _lock_entries() -> list[dict]:
    if not LOCK_FILE.is_file():
        raise SystemExit(f"缺少抓取清单：{LOCK_FILE.relative_to(ROOT).as_posix()}")
    document = yaml.safe_load(LOCK_FILE.read_text(encoding="utf-8"))
    entries = document.get("entries") or []
    if not entries:
        raise SystemExit("抓取清单里没有条目")
    return entries


def _registry_document(entry: dict) -> tuple[dict, dict]:
    """把一个清单项拆成"文件级默认候选"与"条目正文"。"""
    publisher_slug = str(entry.get("publisher_slug", "")).strip()
    evidence_class, tier = PUBLISHER_PROFILE.get(publisher_slug, ("authoritative-website", 3))
    title = str(entry.get("title", "")).strip()
    lowered = title.casefold()
    for keywords, kind in _EVIDENCE_BY_TITLE:
        if any(key in lowered for key in keywords):
            evidence_class = kind
            break
    license_class = LICENSE_CLASS_OVERRIDE.get(publisher_slug, entry.get("license_class"))
    defaults = {
        "publisher": entry.get("publisher"),
        "publisher_slug": publisher_slug,
        "license": entry.get("license"),
        "license_class": license_class,
        "language": entry.get("language", "en"),
        "accessed_at": str(entry.get("accessed_at", ""))[:10],
    }
    document = {
        "id": entry["source_id"],
        "title": title or entry["source_id"],
        "url": entry.get("url", ""),
        "evidence_class": evidence_class,
        "credibility_tier": tier,
        "topics": entry.get("topics") or [],
    }
    status = str(entry.get("status", "ok"))
    extracted_path = entry.get("extracted_path")
    if status != "ok" or not extracted_path:
        # 抓失败的来源仍然登记：缺口必须是可见的事实，而不是一个消失的条目。
        document["status"] = "failed"
        document["http_status"] = entry.get("http_status")
        document["status_note"] = str(
            entry.get("note") or entry.get("extract_note") or f"抓取状态 {status}"
        )[:240]
    else:
        document["raw"] = entry.get("raw_path")
        document["extracted"] = extracted_path
    return defaults, document


def command_register(args: argparse.Namespace) -> int:
    groups: dict[str, dict] = {}
    for entry in _lock_entries():
        slug = str(entry.get("publisher_slug", "")).strip() or "unknown"
        defaults, document = _registry_document(entry)
        bucket = groups.setdefault(slug, {"defaults": defaults, "documents": [], "known": set()})
        if document["id"] in bucket["known"]:
            continue
        bucket["known"].add(document["id"])
        bucket["documents"].append(_drop_defaults(document, bucket["defaults"]))
    out_dir = ROOT / SOURCES_FOLDER
    out_dir.mkdir(parents=True, exist_ok=True)
    for slug, bucket in sorted(groups.items()):
        path = out_dir / f"{slug}.yaml"
        documents = bucket["documents"]
        if path.is_file() and not args.force:
            # 人工改过的字段（许可、证据等级）不能被一次重新登记抹掉。
            existing = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            keep = existing.get("documents") or []
            known = {str(item.get("id")) for item in keep}
            documents = keep + [item for item in documents if item["id"] not in known]
            payload = {k: v for k, v in existing.items() if k not in {"documents", "schema"}}
            payload.setdefault("publisher_slug", slug)
        else:
            payload = dict(bucket["defaults"])
        payload = {"schema": SOURCES_SCHEMA, **payload, "documents": documents}
        path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=110),
            encoding="utf-8",
            newline="\n",
        )
        print(f"{path.relative_to(ROOT).as_posix()}: {len(documents)} 条")
    return 0


def _drop_defaults(document: dict, defaults: dict) -> dict:
    """与文件级默认值相同的字段不再逐条重复，保持登记表可读。"""
    return {k: v for k, v in document.items() if defaults.get(k) != v and v not in (None, "", [])}


# --------------------------------------------------------------------------- validate


def _compile(only_files: tuple[str, ...] = ()):
    taxonomy = load_taxonomy_file(ROOT / "knowledge" / "taxonomy.yaml")
    findings = [f"[taxonomy] {item}" for item in validate_taxonomy(taxonomy)]
    findings += [f"[sources] {item}" for item in load_source_registry(ROOT).findings]
    build = compile_corpus(ROOT, taxonomy, only_files=only_files)
    findings += [f"[corpus] {item}" for item in build.findings]
    return taxonomy, build, findings


def command_validate(args: argparse.Namespace) -> int:
    only = tuple(v.strip() for value in args.only for v in value.split(",") if v.strip())
    taxonomy, build, findings = _compile(only)
    if only:
        print(f"仅校验：{'、'.join(only)}（缺口统计已跳过）")
    for finding in findings:
        print(finding)
    counts = build.counts()
    print(
        f"taxonomy={taxonomy.counts()} sources={counts['sources']} sections={counts['sections']}"
        f" assertions={counts['assertions']} published={counts['published']}"
        f" draft={counts['draft']} gaps={counts['gaps']} findings={len(findings)}"
    )
    per_domain: dict[str, dict[str, int]] = {}
    for assertion in build.assertions:
        bucket = per_domain.setdefault(
            assertion.primary_concept.split("/", 1)[0], {"total": 0, "published": 0}
        )
        bucket["total"] += 1
        bucket["published"] += int(assertion.status.value == "published")
    for domain, bucket in sorted(per_domain.items()):
        print(f"  {domain}: {bucket['published']}/{bucket['total']} published")
    return 1 if (findings and args.strict) else 0


# --------------------------------------------------------------------------- load


def command_load(args: argparse.Namespace) -> int:
    only = tuple(v.strip() for value in args.only for v in value.split(",") if v.strip())
    if only and args.activate:
        raise SystemExit("--only 只入库部分语料，不允许激活：生效版本必须是完整编译结果")
    taxonomy, build, findings = _compile(only)
    version = corpus_version()
    print(f"corpus_version={version} counts={build.counts()} findings={len(findings)}")
    for finding in findings:
        print(f"  - {finding}")
    if findings and args.strict:
        raise SystemExit("校验未通过，拒绝入库")
    published = [item for item in build.assertions if item.status.value == "published"]
    if not published:
        raise SystemExit("没有任何 published 条目，拒绝入库")
    conn = repo.connect(settings.database_url)
    try:
        with conn:
            repo.record_build_run(conn, version, "load", build.counts(), findings)
            print("concepts:", repo.upsert_taxonomy(conn, taxonomy))
            print("sources:", repo.upsert_sources(conn, build.sources))
            print("sections:", repo.replace_sections(conn, build.sections))
            print(
                "assertions:",
                repo.upsert_assertions(conn, build.assertions, version, taxonomy),
            )
            print("indexed:", repo.rebuild_search_index(conn, build.assertions, taxonomy))
            documents, average_length = repo.fetch_document_stats(conn)
            repo.write_corpus_stats(
                conn,
                {
                    "documents": documents,
                    "average_token_count": average_length,
                    "published": len(published),
                    "sources": len(build.sources),
                    "domains": len(taxonomy.level_slugs(1)),
                    "leaves": len(taxonomy.level_slugs(3)),
                },
            )
            print("gaps:", repo.replace_gaps(conn, version, build.gaps))
            if args.activate:
                repo.activate(conn, version, note="cli load")
                print("activated", version)
    finally:
        conn.close()
    return 0


def command_activate(args: argparse.Namespace) -> int:
    version = args.version or corpus_version()
    conn = repo.connect(settings.database_url)
    try:
        with conn:
            row = conn.execute(
                "SELECT count(*) c FROM knowledge.build_runs WHERE corpus_version = %s",
                (version,),
            ).fetchone()
            if not row["c"]:
                raise SystemExit(f"未找到语料版本 {version} 的构建记录，请先 load")
            repo.activate(conn, version, note=args.note)
    finally:
        conn.close()
    print("activated", version)
    return 0


def command_stats(args: argparse.Namespace) -> int:
    conn = repo.connect(settings.database_url)
    try:
        for key, value in repo.fetch_stats(conn).items():
            print(f"{key}: {value}")
    finally:
        conn.close()
    return 0


# --------------------------------------------------------------------------- eval & query


EVAL_DIR = ROOT / "knowledge" / "eval"
EVAL_PARTS_DIR = EVAL_DIR / "parts"
EVAL_MERGED_FILE = EVAL_DIR / "queries.yaml"
EVAL_MERGED_HEADER = (
    "# 检索评测标注集：由 knowledge/eval/parts/*.yaml 合并生成，请勿手工编辑；"
    "改标注改 parts 后跑 eval-merge。字段口径见 docs/11-knowledge-system.md §12。\n"
)
# 合并时按这个顺序落盘，和 EvalCase 的字段顺序一致，方便 parts 与产物直接对读。
EVAL_CASE_KEYS = (
    "case_id",
    "query",
    "expect_any",
    "expect_none",
    "forbidden_any",
    "must_be_empty",
    "min_hits",
    "audience",
    "scenes",
    "tags",
    "note",
)
EVAL_REFERENCE_KEYS = ("expect_any", "expect_none", "forbidden_any")


def _eval_part_files() -> list[Path]:
    return sorted(EVAL_PARTS_DIR.glob("*.yaml"))


def _eval_document(raw: dict) -> dict:
    """丢掉空字段，让合并产物只保留真正表达意图的部分。"""
    document = {}
    for key in EVAL_CASE_KEYS:
        value = raw.get(key)
        if value in (None, "", [], {}, False):
            continue
        document[key] = value
    return document


def command_eval_merge(args: argparse.Namespace) -> int:
    """合并 parts/*.yaml 生成 queries.yaml，并把断言引用完整性当成硬门槛。

    语料会改名、会合并，而标注是手写的。引用了已经不存在的 id 时，评测只表现成
    "少命中一条"，不会报错——physiology 那 16 条用例就是这样静默掉出评测集的。
    """
    _, build, _ = _compile()
    known = {item.assertion_id for item in build.assertions}
    known_scenes = {scene for item in build.assertions for scene in item.scenes}

    findings: list[str] = []
    cases: dict[str, dict] = {}
    for part in _eval_part_files():
        try:
            eval_module.load_cases(part)
        except Exception as exc:  # noqa: BLE001 - 合并要一次报全，不让第一条错吃掉后面的
            findings.append(f"[{part.name}] 用例文件读不通：{exc}")
            continue
        document = yaml.safe_load(part.read_text(encoding="utf-8"))
        for raw in (document or {}).get("cases") or []:
            case_id = str(raw.get("case_id") or "").strip()
            if not case_id:
                findings.append(f"[{part.name}] 缺少 case_id：{str(raw)[:60]}")
                continue
            unknown_fields = sorted(set(raw) - set(EVAL_CASE_KEYS))
            if unknown_fields:
                findings.append(f"[{part.name}] {case_id} 有未知字段：{unknown_fields}")
            if case_id in cases:
                findings.append(f"[{part.name}] {case_id} case_id 重复")
                continue
            cases[case_id] = raw
            for key in EVAL_REFERENCE_KEYS:
                for ref in raw.get(key) or []:
                    if str(ref) not in known:
                        findings.append(f"[{part.name}] {case_id}.{key} 引用了不存在的断言：{ref}")
            for scene in raw.get("scenes") or []:
                if str(scene) not in known_scenes:
                    findings.append(f"[{part.name}] {case_id}.scenes 语料里没有这个场景：{scene}")
            if raw.get("must_be_empty") and (raw.get("expect_any") or raw.get("expect_none")):
                findings.append(f"[{part.name}] {case_id} 同时写了 must_be_empty 与期望条目")
            if not raw.get("must_be_empty") and not raw.get("expect_any"):
                findings.append(f"[{part.name}] {case_id} 既不是缺口用例也没有 expect_any")
        if not (document or {}).get("cases"):
            findings.append(f"[{part.name}] 没有 cases")

    for line in _eval_coverage_lines(build, cases):
        print(line)
    if findings:
        for finding in findings:
            print(finding, file=sys.stderr)
        print(
            f"合并被拒绝：{len(findings)} 处问题（修 parts 或补语料，不要改指标）", file=sys.stderr
        )
        return 1

    merged = {
        "schema": "jwh-knowledge-eval/1",
        "cases": [_eval_document(raw) for raw in cases.values()],
    }
    text = EVAL_MERGED_HEADER + yaml.safe_dump(
        merged, allow_unicode=True, sort_keys=False, width=110
    )
    previous = EVAL_MERGED_FILE.read_text(encoding="utf-8") if EVAL_MERGED_FILE.exists() else ""
    if args.check:
        print(
            f"校验通过：{len(cases)} 条用例，产物{'需要重写' if text != previous else '已是最新'}"
        )
        return 0
    EVAL_MERGED_FILE.write_text(text, encoding="utf-8")
    # 产物必须还能被评测端读回去，否则合并只是把错误推迟到 eval。
    reload_count = len(eval_module.load_cases(EVAL_MERGED_FILE))
    print(
        f"已写出 {EVAL_MERGED_FILE.relative_to(ROOT)}：{len(cases)} 条用例，回读 {reload_count} 条"
    )
    if reload_count != len(cases):
        print("回读条数与合并条数不一致", file=sys.stderr)
        return 1
    return 0


def _eval_coverage_lines(build, cases: dict[str, dict]) -> list[str]:
    """标注覆盖率：评测真正在检查多少条断言，哪些域还是空白。"""
    referenced = {
        str(ref)
        for raw in cases.values()
        for key in EVAL_REFERENCE_KEYS
        for ref in raw.get(key) or []
    }
    per_domain: dict[str, list[int]] = {}
    for assertion in build.assertions:
        domain = assertion.primary_concept.split("/", 1)[0]
        bucket = per_domain.setdefault(domain, [0, 0])
        bucket[1] += 1
        if assertion.assertion_id in referenced:
            bucket[0] += 1
    lines = [
        f"覆盖 {domain}: {hit}/{total}"
        for domain, (hit, total) in sorted(
            per_domain.items(), key=lambda kv: (kv[1][0] / kv[1][1], kv[0])
        )
    ]
    lines.append(f"覆盖合计: {len(referenced)}/{len(build.assertions)}")
    idle = sorted(domain for domain, (hit, _) in per_domain.items() if hit == 0)
    if idle:
        lines.append(f"零覆盖域: {'、'.join(idle)}")
    return lines


def command_eval(args: argparse.Namespace) -> int:
    conn = repo.connect(settings.database_url)
    try:
        report = eval_module.run(
            conn,
            cases_file=ROOT / args.cases,
            limit=args.limit,
            persist=not args.no_persist,
        )
    finally:
        conn.close()
    print(eval_module.format_report(report, as_json=args.json))
    if args.strict and not report.passed:
        return 1
    return 0


def command_alias_check(args: argparse.Namespace) -> int:
    """条目的自检索门：不靠人工标注，覆盖 eval 看不见的条目。"""
    conn = repo.connect(settings.database_url)
    try:
        report = selfcheck.run(
            conn, per_domain=args.per_domain, limit=args.limit, domain=args.domain
        )
        # 危机发声检不抽样：它只查别名表，不跑检索，几毫秒就能覆盖全部危机页面。
        voicing = selfcheck.crisis_voicing(conn, domain=args.domain)
    finally:
        conn.close()
    print(selfcheck.format_report(report, voicing, as_json=args.json))
    if not report.checked:
        print(
            "一条都没探到：先确认已 load --activate，--domain 要写一级域 slug（如 nutrition-diet）",
            file=sys.stderr,
        )
    if args.strict and not (report.passed and voicing.passed):
        return 1
    return 0


def command_landing_check(args: argparse.Namespace) -> int:
    """概念级说法的落块门：本体登记过的口语，用户照说时必须把承担它的条目带回来。"""
    conn = repo.connect(settings.database_url)
    try:
        report = landing.run(conn, domain=args.domain, per_domain=args.per_domain, limit=args.limit)
    finally:
        conn.close()
    print(landing.format_report(report, as_json=args.json))
    if not report.checked:
        print(
            "一条都没探到：先确认已 load --activate，"
            "--domain 要写一级域 slug（如 care-navigation）",
            file=sys.stderr,
        )
    if args.strict and not report.passed:
        return 1
    return 0


def command_governance_check(args: argparse.Namespace) -> int:
    """复核期限门：每条已发布知识都要有期限，安全档的条目不得带着过期继续发。"""
    conn = repo.connect(settings.database_url)
    try:
        report = governance.run(conn, warn_days=args.warn_days)
    finally:
        conn.close()
    print(governance.format_report(report, as_json=args.json))
    if not report.published:
        print("一条都没查到：先确认已 load --activate", file=sys.stderr)
    if args.strict and not report.passed:
        return 1
    return 0


def command_query(args: argparse.Namespace) -> int:
    """手工看一条查询的实际排序与打分理由，排查"为什么没命中"用。"""
    from app.modules.knowledge.application import service

    conn = repo.connect(settings.database_url)
    try:
        result = service.search(conn, args.text, limit=args.limit, record=False)
        conn.rollback()
    finally:
        conn.close()
    print(
        f"gap={result.gap} version={result.corpus_version} latency={result.latency_ms}ms"
        f" strategies={','.join(s.value for s in result.strategies)}"
    )
    for note in result.notes:
        print(f"  note: {note}")
    for position, hit in enumerate(result.hits, start=1):
        assertion = hit.assertion
        print(
            f"{position}. {assertion.title} [{assertion.predicate.value}/"
            f"{assertion.safety_class.value}] score={hit.score:.4f} {assertion.assertion_id}"
        )
        print(f"   {assertion.body[:120]}")
        print(f"   reason: {hit.reason}")
        if assertion.citations:
            citation = assertion.citations[0]
            print(f"   cite: {citation.source_id}{citation.locator}")
    return 0


# --------------------------------------------------------------------------- slugs


def command_slugs(args: argparse.Namespace) -> int:
    """列出可用概念 slug（写断言前先确认路径真实存在，别凭印象编）。"""
    taxonomy = load_taxonomy_file(ROOT / "knowledge" / "taxonomy.yaml")
    roots = (
        [args.domain] if args.domain else [slug for slug in taxonomy.concepts if "/" not in slug]
    )
    listed = 0
    for root_slug in roots:
        if not taxonomy.exists(root_slug):
            print(f"概念不存在：{root_slug}", file=sys.stderr)
            return 2
        for slug in taxonomy.descendants(root_slug):
            concept = taxonomy.concepts[slug]
            if args.leaves_only and taxonomy.children.get(slug):
                continue
            print(
                f"{slug}  {concept.title_zh}"
                + (f"  /{'、'.join(concept.aliases[:4])}" if concept.aliases else "")
            )
            listed += 1
            if args.limit and listed >= args.limit:
                print(f"（已达 --limit {args.limit}，去掉或加大 limit 看全部）")
                return 0
    print(f"共 {listed} 个", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="build_knowledge.py", description=__doc__)
    commands = top.add_subparsers(dest="command", required=True)

    fetch = commands.add_parser("fetch", help="抓取一个来源，产出正文与登记条目")
    fetch.add_argument("url")
    fetch.add_argument("--id", required=True)
    fetch.add_argument("--timeout", type=float, default=40.0)
    fetch.add_argument("--show-sections", type=int, default=12)
    fetch.set_defaults(handler=command_fetch)

    register = commands.add_parser("register", help="把抓取清单转成 knowledge/sources/ 来源登记表")
    register.add_argument("--force", action="store_true", help="整体重写，丢弃人工修改")
    register.set_defaults(handler=command_register)

    validate = commands.add_parser("validate", help="只编译与校验，不写库")
    validate.add_argument("--strict", action="store_true")
    validate.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="FILE",
        help="只校验指定断言文件（可逗号分隔或重复传入），用于分域编写时隔离报错",
    )
    validate.set_defaults(handler=command_validate)

    load = commands.add_parser("load", help="编译并写入数据库")
    load.add_argument("--activate", action="store_true")
    load.add_argument("--strict", action="store_true")
    load.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="FILE",
        help="只入库指定断言文件（联调用，不能与 --activate 同用）",
    )
    load.set_defaults(handler=command_load)

    activate = commands.add_parser("activate", help="切换生效语料版本")
    activate.add_argument("--version")
    activate.add_argument("--note", default="cli")
    activate.set_defaults(handler=command_activate)

    stats = commands.add_parser("stats", help="打印语料规模")
    stats.set_defaults(handler=command_stats)

    slugs = commands.add_parser("slugs", help="列出某域（或全域）可用概念 slug")
    slugs.add_argument("domain", nargs="?", help="域 slug，如 sleep-circadian")
    slugs.add_argument("--leaves-only", action="store_true", help="只列叶节点")
    slugs.add_argument("--limit", type=int, default=0)
    slugs.set_defaults(handler=command_slugs)

    merge = commands.add_parser(
        "eval-merge", help="合并 eval/parts/*.yaml 到 queries.yaml，并校验断言引用"
    )
    merge.add_argument("--check", action="store_true", help="只校验不写文件")
    merge.set_defaults(handler=command_eval_merge)

    evaluate = commands.add_parser("eval", help="跑标注检索评测")
    evaluate.add_argument("--cases", default="knowledge/eval/queries.yaml")
    evaluate.add_argument("--limit", type=int, default=0)
    evaluate.add_argument("--json", action="store_true")
    evaluate.add_argument("--strict", action="store_true")
    evaluate.add_argument("--no-persist", action="store_true")
    evaluate.set_defaults(handler=command_eval)

    alias_gate = commands.add_parser(
        "alias-check",
        help="用条目自己的别名跑自检索门，覆盖 eval 标注没写到的条目",
    )
    alias_gate.add_argument(
        "--per-domain",
        type=int,
        default=0,
        help="每个域等距取样这么多条别名（0=全量，用于快速抽检）",
    )
    alias_gate.add_argument("--limit", type=int, default=0, help="最多探多少条（0=不限）")
    alias_gate.add_argument("--domain", default="", help="只探这个域，如 nutrition-diet")
    alias_gate.add_argument("--json", action="store_true")
    alias_gate.add_argument("--strict", action="store_true", help="有失败条目时返回非零")
    alias_gate.set_defaults(handler=command_alias_check)

    landing_gate = commands.add_parser(
        "landing-check",
        help="概念登记的口语说法必须把承担它的条目带回依据块（不靠人工标注）",
    )
    landing_gate.add_argument(
        "--per-domain",
        type=int,
        default=0,
        help="每个域等距取样这么多条说法（0=全量）",
    )
    landing_gate.add_argument("--limit", type=int, default=0, help="最多探多少条（0=不限）")
    landing_gate.add_argument("--domain", default="", help="只探这个域，如 care-navigation")
    landing_gate.add_argument("--json", action="store_true")
    landing_gate.add_argument("--strict", action="store_true", help="有落不回的说法时返回非零")
    landing_gate.set_defaults(handler=command_landing_check)

    governance_gate = commands.add_parser(
        "governance-check",
        help="复核期限治理：已发布条目都要有期限，安全档条目过期即不通过（不靠人工标注）",
    )
    governance_gate.add_argument(
        "--warn-days", type=int, default=90, help="距离期限多少天以内算「即将到期」（默认 90）"
    )
    governance_gate.add_argument("--json", action="store_true")
    governance_gate.add_argument(
        "--strict", action="store_true", help="缺期限或安全档过期时返回非零"
    )
    governance_gate.set_defaults(handler=command_governance_check)

    query = commands.add_parser("query", help="看一条查询的排序与理由")
    query.add_argument("text")
    query.add_argument("--limit", type=int, default=6)
    query.set_defaults(handler=command_query)
    return top


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
