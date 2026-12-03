"""标注集自身的静态测试：不连库，只读 knowledge/eval/parts 与语料。

`build_knowledge.py eval-merge` 已经拦住了引用失效、未知字段与场景不存在，
这里补的是它不看的那几件事：每条断言是否真的被当成"可答依据"考核过、
合并产物有没有跟着 parts 重写、以及越界用例的字段口径。
这些约束一旦松掉，评测集会在没人察觉的情况下退化成"只考一半库"。
"""

from pathlib import Path

import yaml

from app.modules.knowledge.application import eval as ev
from app.modules.knowledge.domain.taxonomy import load_taxonomy_file
from app.modules.knowledge.infrastructure.corpus import compile_corpus

REPO_ROOT = Path(__file__).resolve().parents[4]
EVAL_DIR = REPO_ROOT / "knowledge" / "eval"
REFERENCE_KEYS = ("expect_any", "expect_none", "forbidden_any")


def _parts() -> list[tuple[str, list[dict]]]:
    documents = []
    for path in sorted((EVAL_DIR / "parts").glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        documents.append((path.name, raw.get("cases") or []))
    return documents


def _all_cases() -> dict[str, dict]:
    cases = {}
    for name, items in _parts():
        for case in items:
            case_id = str(case.get("case_id") or "").strip()
            assert case_id, f"[{name}] 有用例缺 case_id：{str(case)[:60]}"
            assert case_id not in cases, f"case_id 重复：{case_id}（{name}）"
            cases[case_id] = case
    return cases


def test_every_published_assertion_is_an_expected_answer():
    """每条 published 断言至少要出现在一个 expect_any 里。

    eval-merge 报的覆盖率把 expect_none/forbidden_any 也算进去，那只能说明"这条被次序约束提到过"，
    不等于它被当成可答依据考核过——只看那个数字会在语料扩了、标注没跟上的时候依旧显示满分。
    """
    build = compile_corpus(REPO_ROOT, load_taxonomy_file(REPO_ROOT / "knowledge" / "taxonomy.yaml"))
    referenced = {
        str(expected_id)
        for case in _all_cases().values()
        for expected_id in case.get("expect_any") or []
    }
    idle = sorted({item.assertion_id for item in build.assertions} - referenced)
    assert not idle, f"{len(idle)} 条断言没有任何答案用例引用它：{idle[:10]}"


def test_merged_product_is_in_sync_with_the_parts():
    """改完 parts 忘了跑 eval-merge，评测就会用旧的一份跑——产物必须逐条对得上。"""
    cases = _all_cases()
    merged = {case.case_id: case for case in ev.load_cases(EVAL_DIR / "queries.yaml")}
    assert set(merged) == set(cases), (
        f"parts {len(cases)} 条 / 产物 {len(merged)} 条；"
        f"只在 parts：{sorted(set(cases) - set(merged))[:5]}；"
        f"只在产物：{sorted(set(merged) - set(cases))[:5]}"
    )
    mismatched = [
        case_id for case_id, case in cases.items() if merged[case_id].query != case["query"]
    ]
    assert not mismatched, f"产物里的提问文本与 parts 不一致：{mismatched[:5]}"


def test_out_of_scope_cases_only_carry_the_gap_flag():
    """越界用例的判据是"承不承认缺口"，写了位次与期望条目就会让它同时按两套口径计分。"""
    offenders = []
    for case_id, case in _all_cases().items():
        if not case.get("must_be_empty"):
            continue
        extra = sorted(key for key in (*REFERENCE_KEYS, "min_hits") if case.get(key))
        if extra:
            offenders.append((case_id, extra))
    assert not offenders, f"must_be_empty 用例还写了这些字段：{offenders[:5]}"


def test_every_part_has_at_least_one_out_of_scope_case():
    """一份只考"答得上"的标注集，教不出"库里没有就承认没有"。"""
    empty = [name for name, items in _parts() if not any(c.get("must_be_empty") for c in items)]
    assert not empty, f"这些切片一条越界用例都没有：{empty}"


def test_ranking_expectations_stay_inside_the_block_limit():
    """min_hits 是实测位次，写超过依据块上限（RECALL_CUT）就等于一条永远过不了的用例。"""
    too_high = [
        (case_id, case["min_hits"])
        for case_id, case in _all_cases().items()
        if case.get("min_hits", 1) > ev.RECALL_CUT
    ]
    assert not too_high, f"min_hits 超出依据块上限：{too_high[:5]}"


def test_queries_are_not_duplicated_across_the_set():
    """同问法登记两次会让指标虚高：一条失败会被另一条的位次掩盖掉。"""
    seen: dict[str, str] = {}
    dupes = []
    for case_id, case in _all_cases().items():
        query = " ".join(str(case.get("query") or "").split())
        if query in seen:
            dupes.append((seen[query], case_id, query))
        seen[query] = case_id
    assert not dupes, f"重复提问：{dupes[:5]}"
