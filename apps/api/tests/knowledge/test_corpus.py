"""语料编译与治理规则测试。

这一组测试是"知识库不会变成自我编造"的机器保证：引文必须逐字命中抽取正文，
许可类别限制引用方式，安全分级决定能否照做。每条规则都要有正反两个用例。
"""

from pathlib import Path

import pytest
import yaml

from app.modules.knowledge.domain.taxonomy import load_taxonomy_file
from app.modules.knowledge.infrastructure.corpus import (
    CORPUS_SCHEMA,
    SOURCES_SCHEMA,
    CorpusError,
    compile_corpus,
    whole_document_section,
)

TAXONOMY = """
schema: jwh-knowledge-taxonomy/1
version: "test"
domains:
  - slug: sleep-circadian
    title_zh: 睡眠与节律
    branches:
      - slug: sleep-hygiene-behaviour
        title_zh: 睡眠卫生与行为
        children:
          - slug: caffeine-timing
            title_zh: 咖啡因与入睡时机
          - slug: screen-light-before-bed
            title_zh: 睡前屏幕与蓝光
      - slug: insomnia-maintenance
        title_zh: 失眠的维持因素
        children:
          - slug: cbt-i-core-elements
            title_zh: 失眠认知行为治疗要素
  - slug: care-navigation
    title_zh: 就医与危机导航
    safety_class: clinical
    branches:
      - slug: emergency-crisis-lines
        title_zh: 危机与急救联络
        children:
          - slug: campus-crisis-contacts
            title_zh: 校内危机联络路径
"""

# 第一个标记之前的内容属于导航样板，不允许被引成证据。
LONG_PASSAGE = (
    "Sleep restriction is used deliberately in cognitive behavioural therapy for insomnia: the "
    "time spent in bed is narrowed to the sleep a person actually gets, then widened again as "
    "efficiency improves, which is why self-prescribed tablets are a poor substitute for "
    "treating the maintaining factors, and why clinicians prefer a graded approach that also "
    "addresses caffeine, light exposure and the worry that keeps students activated at night."
)
EXTRACTED = f"""Site navigation and copyright boilerplate.

[[SECTION:Caffeine and sleep]]
Avoid caffeine at least 4 hours before bed; an afternoon coffee can shorten night sleep.
People who drink coffee late often don't fall asleep until well past midnight.

[[SECTION:Screen light]]
Blue light in the evening delays melatonin release and pushes your sleep window later.

[[SECTION:Long passage for licence checks]]
{LONG_PASSAGE}
"""

LEAF = "sleep-circadian/sleep-hygiene-behaviour/caffeine-timing"
QUOTE = "Avoid caffeine at least 4 hours before bed"


def _sources(license_class: str = "public-domain") -> dict:
    return {
        "schema": SOURCES_SCHEMA,
        "publisher": "Demo Publisher",
        "publisher_slug": "demo",
        "license": "CC0",
        "license_class": license_class,
        "language": "en",
        "accessed_at": "2026-11-17",
        "documents": [
            {
                "id": "demo_open",
                "title": "Sleep basics",
                "url": "https://example.org/sleep",
                "evidence_class": "guideline",
                "credibility_tier": 1,
                "topics": ["sleep"],
                "extracted": "knowledge/extracted/test/demo_open.txt",
            }
        ],
    }


def _assertion(**overrides) -> dict:
    base = {
        "id": "slp.caffeine.timing",
        "concept": LEAF,
        "title": "咖啡因时机",
        "predicate": "recommend",
        "body": "下午之后不再摄入咖啡因，睡前至少四小时是保守边界。",
        "evidence": {"quality": "high", "direction": "consistent", "strength": "strong"},
        "citations": [{"source": "demo_open", "quote": QUOTE}],
        "status": "published",
        "reviewed_by": "kb-autoreview",
        "reviewed_at": "2026-06-01",
    }
    return {**base, **overrides}


def _root(tmp_path: Path, assertions: list[dict], license_class: str = "public-domain") -> Path:
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir(parents=True, exist_ok=True)
    (knowledge / "taxonomy.yaml").write_text(TAXONOMY, encoding="utf-8")
    extracted = knowledge / "extracted" / "test"
    extracted.mkdir(parents=True, exist_ok=True)
    (extracted / "demo_open.txt").write_text(EXTRACTED, encoding="utf-8")
    sources = knowledge / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "demo.yaml").write_text(
        yaml.safe_dump(_sources(license_class), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    corpus = knowledge / "corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    payload = {"schema": CORPUS_SCHEMA, "domain": "sleep-circadian", "assertions": assertions}
    (corpus / "sleep-circadian.yaml").write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return tmp_path


def _compile(tmp_path: Path) -> tuple[list[str], list]:
    taxonomy = load_taxonomy_file(tmp_path / "knowledge" / "taxonomy.yaml")
    build = compile_corpus(tmp_path, taxonomy)
    return build.findings, build.assertions


def test_clean_assertion_compiles_to_published_with_verified_citation(tmp_path):
    _root(tmp_path, [_assertion()])
    findings, assertions = _compile(tmp_path)
    assert findings == []
    assertion = assertions[0]
    assert assertion.status.value == "published"
    # locator 由编译器按引文实际落点补齐，作者不需要手写。
    assert assertion.citations[0].locator == "#caffeine-and-sleep"


def test_paraphrased_quote_is_rejected_and_assertion_downgraded(tmp_path):
    _root(tmp_path, [_assertion(citations=[{"source": "demo_open", "quote": "咖啡会让人睡不着"}])])
    findings, assertions = _compile(tmp_path)
    assert any("找不到" in item for item in findings)
    assert any("已按 draft 处理" in item for item in findings)
    assert assertions[0].status.value == "draft"


@pytest.mark.parametrize(
    "quote",
    [
        QUOTE.replace(" ", "\n  "),  # 抽取正文里的换行折叠
        "avoid caffeine at least 4 hours before bed",  # 大小写
        "often don’t fall asleep",  # 弯引号与直引号等价
    ],
)
def test_quote_matching_folds_whitespace_case_and_wrapping(tmp_path, quote):
    _root(tmp_path, [_assertion(citations=[{"source": "demo_open", "quote": quote}])])
    findings, assertions = _compile(tmp_path)
    assert findings == []
    assert assertions[0].status.value == "published"


def test_quote_with_invented_words_is_not_rescued_by_punctuation_folding(tmp_path):
    # 引文末尾加个原文没有的句号，也必须算对不上：允许"差不多"就等于允许编造。
    _root(
        tmp_path,
        [_assertion(citations=[{"source": "demo_open", "quote": f"{QUOTE}."}])],
    )
    findings, _ = _compile(tmp_path)
    assert any("找不到" in item for item in findings)


def test_boilerplate_before_the_first_section_marker_is_not_citable(tmp_path):
    _root(
        tmp_path,
        [_assertion(citations=[{"source": "demo_open", "quote": "copyright boilerplate"}])],
    )
    findings, _ = _compile(tmp_path)
    assert any("找不到" in item for item in findings)


def test_wrong_locator_is_corrected_and_reported(tmp_path):
    _root(
        tmp_path,
        [
            _assertion(
                citations=[{"source": "demo_open", "quote": QUOTE, "locator": "#screen-light"}]
            )
        ],
    )
    findings, assertions = _compile(tmp_path)
    assert any("与引文实际所在的" in item for item in findings)
    assert assertions[0].citations[0].locator == "#caffeine-and-sleep"


def test_reference_only_source_enforces_the_short_quote_cap(tmp_path):
    # 逐字命中但太长：reference-only 只允许"短引文 + 自有转述 + 出处"。
    _root(
        tmp_path,
        [_assertion(citations=[{"source": "demo_open", "quote": LONG_PASSAGE}])],
        license_class="reference-only",
    )
    findings, assertions = _compile(tmp_path)
    assert any("字上限" in item for item in findings)
    assert assertions[0].citations[0].locator == "#long-passage-for-licence-checks"


def test_the_same_long_quote_is_allowed_from_a_public_domain_source(tmp_path):
    _root(
        tmp_path,
        [_assertion(citations=[{"source": "demo_open", "quote": LONG_PASSAGE}])],
        license_class="public-domain",
    )
    findings, _ = _compile(tmp_path)
    assert findings == []


def test_restricted_source_gets_no_anchor_and_cannot_be_cited(tmp_path):
    _root(tmp_path, [_assertion()], license_class="restricted")
    findings, assertions = _compile(tmp_path)
    assert any("许可为 restricted" in item for item in findings)
    assert any("来源未登记或正文不可用" in item for item in findings)
    assert assertions[0].status.value == "draft"


def test_crisis_assertion_must_be_emergency_and_carry_a_referral(tmp_path):
    crisis_concept = "care-navigation/emergency-crisis-lines/campus-crisis-contacts"
    _root(
        tmp_path,
        [
            _assertion(
                id="car.crisis.self-harm",
                concept=crisis_concept,
                predicate="red_flag",
                body="出现自伤念头时，先确保身边没有可致伤的工具，并立即联系校内危机联络路径。",
                safety_class="crisis",
                applicability="actionable",
            )
        ],
    )
    findings, _ = _compile(tmp_path)
    assert any("危机条目必须是 emergency" in item for item in findings)
    assert any("危机条目必须给出转介" in item for item in findings)
    assert any("不得标为可直接照做" in item for item in findings)


def test_recommend_with_weak_evidence_cannot_be_published(tmp_path):
    _root(
        tmp_path,
        [
            _assertion(
                evidence={"quality": "low", "direction": "limited", "strength": "conditional"}
            )
        ],
    )
    findings, _ = _compile(tmp_path)
    assert any("推荐类断言的证据等级过低" in item for item in findings)


def test_referral_flag_without_target_and_bad_slug_are_reported(tmp_path):
    _root(
        tmp_path,
        [
            _assertion(
                requires_referral=True,
                referral_concepts=["care-navigation/emergency-crisis-lines/does-not-exist"],
                related_concepts=["sleep-circadian/made-up/leaf"],
            )
        ],
    )
    findings, _ = _compile(tmp_path)
    assert any("声明需要转介但没有转介目标概念" in item for item in findings)
    assert any("引用了不存在的概念" in item for item in findings)


def test_inverted_quantity_interval_is_rejected(tmp_path):
    _root(tmp_path, [_assertion(quantity={"low": 8, "high": 4, "unit": "h"})])
    findings, _ = _compile(tmp_path)
    assert any("数值区间下限大于上限" in item for item in findings)


def test_published_without_reviewer_is_rejected(tmp_path):
    _root(tmp_path, [_assertion(reviewed_by=None)])
    findings, _ = _compile(tmp_path)
    assert any("已发布但没有审阅人" in item for item in findings)


def test_published_entry_gets_a_policy_review_deadline(tmp_path):
    _root(tmp_path, [_assertion(reviewed_at="2026-06-01")])
    findings, assertions = _compile(tmp_path)
    assert findings == []
    # 没手写 stale_after 时按安全档从审阅日往后推：语料不用记住这个政策，但库里必须有期限。
    assert assertions[0].stale_after > assertions[0].reviewed_at


def test_declared_deadline_survives_the_compile(tmp_path):
    _root(tmp_path, [_assertion(stale_after="2027-03-31")])
    findings, assertions = _compile(tmp_path)
    assert findings == []
    assert assertions[0].stale_after == "2027-03-31"


def test_a_malformed_deadline_is_reported_instead_of_silently_replaced(tmp_path):
    _root(tmp_path, [_assertion(stale_after="2027-13-45")])
    findings, assertions = _compile(tmp_path)
    assert any("不是 ISO 日期" in item for item in findings)
    assert assertions[0].stale_after != "2027-13-45"


def test_published_without_any_review_date_cannot_get_a_deadline(tmp_path):
    _root(tmp_path, [_assertion(reviewed_at=None)])
    findings, assertions = _compile(tmp_path)
    assert any("定不出复核期限" in item for item in findings)
    assert assertions[0].stale_after is None


def test_a_draft_without_dates_is_not_a_governance_failure(tmp_path):
    _root(tmp_path, [_assertion(status="draft", reviewed_at=None, reviewed_by=None)])
    findings, _ = _compile(tmp_path)
    assert not any("复核期限" in item for item in findings)


def test_unknown_concept_and_missing_schema_fail_loudly(tmp_path):
    _root(tmp_path, [_assertion(concept="sleep-circadian/nope/nope")])
    taxonomy = load_taxonomy_file(tmp_path / "knowledge" / "taxonomy.yaml")
    with pytest.raises(CorpusError):
        compile_corpus(tmp_path, taxonomy)

    broken = tmp_path / "knowledge" / "corpus" / "sleep-circadian.yaml"
    payload = yaml.safe_load(broken.read_text(encoding="utf-8"))
    payload["schema"] = "wrong/1"
    broken.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    with pytest.raises(CorpusError):
        compile_corpus(tmp_path, taxonomy)


def test_only_files_isolates_other_domains(tmp_path):
    _root(tmp_path, [_assertion()])
    other = tmp_path / "knowledge" / "corpus" / "nutrition-diet.yaml"
    other.write_text(
        yaml.safe_dump(
            {
                "schema": CORPUS_SCHEMA,
                "domain": "nutrition-diet",
                "assertions": [_assertion(id="nut.broken", citations=[])],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    taxonomy = load_taxonomy_file(tmp_path / "knowledge" / "taxonomy.yaml")
    assert compile_corpus(tmp_path, taxonomy, only_files=("sleep-circadian.yaml",)).findings == []
    # 全域编译时别人那份的问题必须暴露出来（按文件名定位），不能被静默吞掉。
    full = compile_corpus(tmp_path, taxonomy).findings
    assert any("nutrition-diet.yaml" in item for item in full), full
    with pytest.raises(CorpusError):
        compile_corpus(tmp_path, taxonomy, only_files=("not-there.yaml",))


def test_marker_less_source_falls_back_to_a_whole_document_anchor():
    section = whole_document_section("off_demo", "x" * 200)
    assert section is not None
    assert section.locator == "#全文"
    assert whole_document_section("off_demo", "短") is None


def test_uncovered_leaves_are_reported_as_visible_gaps(tmp_path):
    _root(tmp_path, [_assertion()])
    taxonomy = load_taxonomy_file(tmp_path / "knowledge" / "taxonomy.yaml")
    build = compile_corpus(tmp_path, taxonomy)
    uncovered = {slug for slug, _reason in build.gaps}
    assert LEAF not in uncovered
    # 没写断言的叶必须留成可见缺口，而不是悄悄不存在。
    assert "sleep-circadian/sleep-hygiene-behaviour/screen-light-before-bed" in uncovered
    assert build.gaps
