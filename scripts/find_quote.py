"""引文取证工具：写断言前用它找到可以逐字复制的原文，写完后用它校验引文能否命中。

知识库要求每条出处都能在 knowledge/extracted/ 的正文里逐字对上，编译器对不上就丢弃。
靠记忆写引文一定会失败，所以这里把"找原文"和"验原文"变成一条命令。

    # 在某个来源里按关键词找原句（默认打印命中句子 + 它的 locator）
    # 参数之间是"且"，同一个参数里用 / 分隔同义词表示"或"
    python scripts/find_quote.py --source medlineplus_weightcontrol 睡/sleep

    # 全库找（可 --publisher 缩小到某类来源），只看 tier<=2 的权威来源
    python scripts/find_quote.py --max-tier 2 蛋白质/protein 摄入/intake

    # 校验打算写进 YAML 的引文：能否命中、落在哪个 locator、多少字符
    python scripts/find_quote.py --check who_fs_healthy_diet "salt intake should be limited"
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.modules.knowledge.domain.models import LicenseClass  # noqa: E402
from app.modules.knowledge.infrastructure.corpus import (  # noqa: E402
    REFERENCE_ONLY_QUOTE_CHARS,
    ExcerptSection,
    Source,
    load_source_registry,
    locate_quote,
    split_sections,
    whole_document_section,
)

SENTENCE_SPLIT = re.compile(r"(?<=[.!?。！？])\s+|(?<=[。！？])")
MAX_SNIPPETS = 12


def _sections_by_source(root: Path) -> tuple[dict[str, Source], dict[str, list[ExcerptSection]]]:
    registry = load_source_registry(root)
    out: dict[str, list[ExcerptSection]] = {}
    sources: dict[str, Source] = {}
    for record in registry.records:
        sources[record.source.source_id] = record.source
        if record.source.license_class is LicenseClass.RESTRICTED or record.extracted_path is None:
            continue
        text = record.extracted_path.read_text(encoding="utf-8", errors="replace")
        sections = split_sections(record.source.source_id, text)
        if not sections:
            fallback = whole_document_section(record.source.source_id, text)
            sections = [fallback] if fallback else []
        if sections:
            out[record.source.source_id] = sections
    return sources, out


def _spans(body: str) -> list[tuple[int, int]]:
    """切句但保留原始偏移：打印时按偏移取正文，保证屏幕上的每个字符都能直接复制。"""
    spans: list[tuple[int, int]] = []
    position = 0
    for piece in SENTENCE_SPLIT.split(body):
        start = body.find(piece, position)
        if start < 0:
            continue
        end = start + len(piece)
        position = end
        if len(piece.strip()) >= 12:
            spans.append((start, end))
    return spans


def _window(body: str, spans: list[tuple[int, int]], index: int, size: int) -> str:
    return body[spans[index][0] : spans[min(index + size - 1, len(spans) - 1)][1]].strip()


def _matches(sentence: str, words: list[str]) -> bool:
    """每个参数是一组"任一命中"的写法（用 / 分隔同义词），参数之间是全部命中。"""
    lowered = sentence.casefold()
    return all(
        any(alternative.casefold() in lowered for alternative in word.split("/") if alternative)
        for word in words
    )


def _describe(source: Source) -> str:
    return f"{source.evidence_class} tier{source.credibility_tier} {source.license_class.value}"


def command_find(args: argparse.Namespace) -> int:
    sources, sections_by_source = _sections_by_source(ROOT)
    words = [word for word in args.words if word.strip()]
    printed = 0
    seen: set[str] = set()
    for source_id, sections in sorted(sections_by_source.items()):
        if args.source and source_id != args.source:
            continue
        source = sources[source_id]
        if args.max_tier is not None and source.credibility_tier > args.max_tier:
            continue
        if args.publisher and source.publisher_slug != args.publisher:
            continue
        reference_only = source.license_class is LicenseClass.REFERENCE_ONLY
        for section in sections:
            spans = _spans(section.body)
            for index, (start, end) in enumerate(spans):
                if not _matches(section.body[start:end], words):
                    continue
                quote = _window(section.body, spans, index, args.sentences)
                if quote in seen:
                    continue
                seen.add(quote)
                head = f"[{source_id} {section.locator}]"
                if args.max_tier is not None or args.publisher or args.describe:
                    head = f"[{source_id} {section.locator}] {_describe(source)}"
                if reference_only and len(quote) > REFERENCE_ONLY_QUOTE_CHARS:
                    head += f"  ← reference-only 上限 {REFERENCE_ONLY_QUOTE_CHARS}，请截短"
                print(f"{head}\n    {quote}\n")
                printed += 1
                if printed >= args.limit:
                    print(f"（已达 {args.limit} 条上限，用 --limit 放宽或加关键词收窄）")
                    return 0
    if not printed:
        print("没有命中：换更短的关键词，或去掉 --max-tier / --publisher 限制。", file=sys.stderr)
        return 1
    return 0


def command_check(args: argparse.Namespace) -> int:
    sources, sections_by_source = _sections_by_source(ROOT)
    sections = sections_by_source.get(args.source)
    if sections is None:
        print(f"来源未登记或正文不可用：{args.source}", file=sys.stderr)
        return 2
    located = locate_quote(args.quote, sections)
    if located is None:
        print("不能命中：引文与抽取正文不一致。用 find 模式取原句后逐字复制。")
        return 1
    print(f"命中 locator={located.locator}")
    print(f"字符数={len(args.quote)}（reference-only 上限 {REFERENCE_ONLY_QUOTE_CHARS}）")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("words", nargs="*", help="关键词，全部命中才算（中英各给一个更稳）")
    parser.add_argument("--source", help="只在某个来源里找")
    parser.add_argument("--publisher", help="只在某个出版方 slug 里找，如 who / medlineplus")
    parser.add_argument("--max-tier", type=int, help="只看可信度分层 <= 该值的来源")
    parser.add_argument("--limit", type=int, default=MAX_SNIPPETS)
    parser.add_argument(
        "--sentences", type=int, default=2, help="命中句向后合并几句，输出即为可复制的连续原文"
    )
    parser.add_argument(
        "--describe", action="store_true", help="每条都打印来源的证据等级、分层与许可类别"
    )
    parser.add_argument("--check", nargs=2, metavar=("SOURCE", "QUOTE"), help="校验引文能否命中")
    args = parser.parse_args()

    if args.check:
        args.source, args.quote = args.check
        return command_check(args)
    if not args.words:
        parser.error("需要至少一个关键词，或使用 --check SOURCE QUOTE")
    return command_find(args)


if __name__ == "__main__":
    raise SystemExit(main())
