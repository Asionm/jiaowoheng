"""本体文件的加载与校验。

knowledge/taxonomy.yaml 是概念层的唯一真源。文件里每个节点只写自己的短
slug，完整路径（域/分支/落点）由加载器拼接——断言、别名、关系引用的一律是
完整路径，避免不同分支下的同名短 slug 互相冲突。

加载分两档：结构错误（schema 不符、层级越界、路径重复）直接抛错；
语义缺陷（关系悬空、别名跨子树重复、孤立分支）汇总成 findings，由构建与
CI 决定是否阻断。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.modules.knowledge.domain.errors import TaxonomyError
from app.modules.knowledge.domain.models import Concept, ConceptRelation, RelationKind, SafetyClass

# 节点只写本级短 slug，完整路径由加载器拼接，因此这里禁止斜杠。
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
MAX_LEVEL = 3
LEVEL_NAMES = {1: "domain", 2: "branch", 3: "leaf"}
ALLOWED_RELATION_KINDS = frozenset(
    {
        "related_to",
        "reduces_risk",
        "worsens",
        "contradicts",
        "requires_referral",
        "assessed_by",
        "interacts_with",
    }
)
ALLOWED_SAFETY = {s.value for s in SafetyClass}
CHILD_KEYS = ("branches", "children")


@dataclass(frozen=True, slots=True)
class AliasEntry:
    term: str
    slug: str
    lang: str


@dataclass(slots=True)
class Taxonomy:
    version: str = ""
    concepts: dict[str, Concept] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    relations: list[ConceptRelation] = field(default_factory=list)
    aliases: list[AliasEntry] = field(default_factory=list)
    alias_index: dict[str, list[str]] = field(default_factory=dict)

    # ------------------------------------------------------------------ 查询
    def exists(self, slug: str) -> bool:
        return slug in self.concepts

    def title(self, slug: str) -> str:
        concept = self.concepts.get(slug)
        return concept.title_zh if concept else slug

    def descendants(self, slug: str) -> list[str]:
        """含自身的子树，广度优先后按 slug 排序，保证结果稳定。"""
        collected: list[str] = []
        queue = [slug]
        while queue:
            current = queue.pop(0)
            collected.append(current)
            queue.extend(sorted(self.children.get(current, [])))
        return sorted(set(collected))

    def ancestors(self, slug: str) -> list[str]:
        chain: list[str] = []
        concept = self.concepts.get(slug)
        while concept and concept.parent_slug:
            chain.append(concept.parent_slug)
            concept = self.concepts.get(concept.parent_slug)
        return chain

    def path_slugs(self, slug: str) -> list[str]:
        return [*reversed(self.ancestors(slug)), slug]

    def domain_of(self, slug: str) -> str | None:
        for candidate in self.path_slugs(slug):
            if self.concepts[candidate].level == 1:
                return candidate
        return None

    def index_terms(self, slug: str, with_aliases: bool = True) -> list[str]:
        """概念路径上的中文说法：本级与各级父节点的标题（别名可选）。

        语料正文写术语（"呼吸暂停"），学生提问写口语（"打着打着没声音"），两者的词元对不上；
        本体别名就是为这座桥登记的，不把它写进检索索引等于把对照表留给人看、不给机器用。
        """
        terms: list[str] = []
        for path_slug in self.path_slugs(slug):
            concept = self.concepts.get(path_slug)
            if concept is None:
                continue
            terms.append(concept.title_zh)
            if concept.title_en:
                terms.append(concept.title_en)
            if with_aliases:
                terms.extend(concept.aliases)
        return list(dict.fromkeys(term for term in terms if term))

    def own_terms(self, slug: str) -> list[str]:
        """只取本级节点的标题与别名，不含父节点。

        精确别名命中是"用户说出了这个说法"级别的证据，父节点标题（"睡眠卫生与行为"）
        太宽，拿来当精确命中会把整个子树一起点亮，失去区分度。
        """
        concept = self.concepts.get(slug)
        if concept is None:
            return []
        terms = [concept.title_zh, *concept.aliases]
        if concept.title_en:
            terms.append(concept.title_en)
        return list(dict.fromkeys(term for term in terms if term))

    def related(self, slug: str) -> list[tuple[str, str]]:
        out = [
            (relation.kind.value, relation.to_slug)
            for relation in self.relations
            if relation.from_slug == slug
        ]
        out += [
            (relation.kind.value, relation.from_slug)
            for relation in self.relations
            if relation.to_slug == slug
        ]
        return out

    def level_slugs(self, level: int) -> list[str]:
        return sorted(slug for slug, c in self.concepts.items() if c.level == level)

    def counts(self) -> dict[str, int]:
        result = {name: 0 for name in LEVEL_NAMES.values()}
        for concept in self.concepts.values():
            result[LEVEL_NAMES.get(concept.level, "other")] += 1
        result["relations"] = len(self.relations)
        result["aliases"] = len(self.aliases)
        return result


# --------------------------------------------------------------------------- 加载
def lang_of(term: str) -> str:
    has_cjk = bool(re.search(r"[一-鿿]", term))
    has_latin = bool(re.search(r"[A-Za-z]", term))
    has_digit = bool(re.search(r"\d", term))
    if has_cjk and (has_latin or has_digit):
        return "mixed"
    if has_cjk:
        return "zh"
    if has_digit and has_latin:
        return "mixed"
    if has_digit:
        return "num"
    return "en"


def load_taxonomy(text: str) -> Taxonomy:
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise TaxonomyError(f"taxonomy.yaml 解析失败：{exc}") from exc
    if not isinstance(document, dict):
        raise TaxonomyError("taxonomy.yaml 顶层必须是映射")
    if document.get("schema") != "jwh-knowledge-taxonomy/1":
        raise TaxonomyError("taxonomy.yaml 缺少或错误的 schema 标识")

    taxonomy = Taxonomy(version=str(document.get("version", "")))
    defaults = document.get("defaults") or {}
    default_safety = _safety(defaults.get("safety_class", "informational"))

    domains = document.get("domains")
    if not isinstance(domains, list) or not domains:
        raise TaxonomyError("taxonomy.yaml 缺少 domains 列表")
    for index, domain in enumerate(domains):
        _visit(domain, None, 1, default_safety, taxonomy, f"domains[{index}]")

    for alias in taxonomy.aliases:
        taxonomy.alias_index.setdefault(alias.term.casefold(), []).append(alias.slug)

    for position, relation in enumerate(document.get("relations") or []):
        if not isinstance(relation, dict):
            raise TaxonomyError(f"relations[{position}] 必须是映射")
        kind = str(relation.get("kind", ""))
        if kind not in ALLOWED_RELATION_KINDS:
            raise TaxonomyError(f"relations[{position}] 关系类型未知：{kind!r}")
        source, target = str(relation.get("from", "")).strip(), str(relation.get("to", "")).strip()
        if not source or not target:
            raise TaxonomyError(f"relations[{position}] 缺少 from 或 to")
        taxonomy.relations.append(
            ConceptRelation(
                kind=RelationKind(kind),
                from_slug=source,
                to_slug=target,
                note=(str(relation["note"]).strip() if relation.get("note") else None),
            )
        )
    return taxonomy


def load_taxonomy_file(path: Path | str) -> Taxonomy:
    """从仓库内的本体文件加载。路径由调用方（脚本/服务）决定。"""
    return load_taxonomy(Path(path).read_text(encoding="utf-8"))


def _safety(raw: str) -> SafetyClass:
    if raw not in ALLOWED_SAFETY:
        raise TaxonomyError(f"未知 safety_class：{raw!r}")
    return SafetyClass(raw)


def _visit(
    node: dict,
    parent: str | None,
    level: int,
    inherited: SafetyClass,
    taxonomy: Taxonomy,
    where: str,
) -> None:
    if not isinstance(node, dict):
        raise TaxonomyError(f"{where} 必须是映射")
    short = str(node.get("slug", "")).strip()
    if not short or not SLUG_RE.fullmatch(short):
        raise TaxonomyError(f"{where} 的 slug 非法：{short!r}")
    if level > MAX_LEVEL:
        raise TaxonomyError(f"{short} 超出最大层级 {MAX_LEVEL}")
    title_zh = str(node.get("title_zh", "")).strip()
    if not title_zh:
        raise TaxonomyError(f"{short} 缺少 title_zh")
    title_en = str(node["title_en"]).strip() if node.get("title_en") else None
    full = short if parent is None else f"{parent}/{short}"
    if full in taxonomy.concepts:
        raise TaxonomyError(f"完整路径重复：{full}")

    declared = "safety_class" in node
    safety = _safety(node["safety_class"]) if declared else inherited
    raw_aliases = node.get("aliases") or []
    if not isinstance(raw_aliases, list):
        raise TaxonomyError(f"{full} 的 aliases 必须是列表")
    aliases = tuple(str(a).strip() for a in raw_aliases if str(a).strip())

    concept = Concept(
        slug=full,
        parent_slug=parent,
        level=level,
        path=full,
        title_zh=title_zh,
        title_en=title_en,
        aliases=aliases,
        safety_class=safety,
        sort=len(taxonomy.children.get(parent, [])) if parent else len(taxonomy.concepts),
    )
    taxonomy.concepts[full] = concept
    if parent:
        taxonomy.children.setdefault(parent, []).append(full)

    terms = [title_zh, *aliases]
    if title_en:
        terms.append(title_en)
    for term in terms:
        taxonomy.aliases.append(AliasEntry(term=term, slug=full, lang=lang_of(term)))

    for key in CHILD_KEYS:
        kids = node.get(key)
        if kids is None:
            continue
        if not isinstance(kids, list):
            raise TaxonomyError(f"{full}.{key} 必须是列表")
        for index, child in enumerate(kids):
            _visit(child, full, level + 1, safety, taxonomy, f"{full}.{key}[{index}]")


# --------------------------------------------------------------------------- 语义校验


def validate_taxonomy(taxonomy: Taxonomy) -> list[str]:
    findings: list[str] = []
    findings += _validate_relation_endpoints(taxonomy)
    findings += _validate_alias_collisions(taxonomy)
    findings += _validate_leaf_density(taxonomy)
    return findings


def _validate_relation_endpoints(taxonomy: Taxonomy) -> list[str]:
    out: list[str] = []
    for relation in taxonomy.relations:
        for side, slug in (("from", relation.from_slug), ("to", relation.to_slug)):
            if slug not in taxonomy.concepts:
                out.append(f"关系 {relation.kind.value} 的 {side} 指向不存在的概念：{slug}")
        if relation.from_slug == relation.to_slug:
            out.append(f"关系 {relation.kind.value} 自指：{relation.from_slug}")
    return out


def _validate_alias_collisions(taxonomy: Taxonomy) -> list[str]:
    out: list[str] = []
    for term, slugs in taxonomy.alias_index.items():
        unique = sorted(set(slugs))
        if len(unique) > 1 and not _within_one_subtree(taxonomy, unique):
            out.append(f"别名 {term!r} 同时挂在互不相关的概念上：{unique}")
    return out


def _within_one_subtree(taxonomy: Taxonomy, slugs: list[str]) -> bool:
    """全部落在同一个分支或同一个域的子树内时算作可接受的近义分布。"""
    for anchor in slugs:
        subtree = set(taxonomy.descendants(anchor))
        if all(slug in subtree for slug in slugs):
            return True
        domain = taxonomy.domain_of(anchor)
        if domain and set(taxonomy.descendants(domain)) >= set(slugs):
            return True
    return False


def _validate_leaf_density(taxonomy: Taxonomy) -> list[str]:
    out: list[str] = []
    for branch in taxonomy.level_slugs(2):
        if not taxonomy.children.get(branch):
            out.append(f"分支没有任何落点概念：{branch}")
    return out
