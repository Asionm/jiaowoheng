"""知识库端到端：入库 → 检索 → 依据层 → 系统提示。

用例不依赖具体语料内容（语料还在长），只断言"库自己能回答自己的条目"
这类与内容无关的性质；相关性质量由 build_knowledge.py eval 的标注集把关。
"""

import os
import re
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row

from app.modules.agent.application import service, tools
from app.modules.agent.infrastructure.provider import _system_prompt
from app.modules.knowledge import public as knowledge
from app.modules.knowledge.application import governance, landing, selfcheck
from app.modules.knowledge.application.service import REFERRAL_NAMES_IN_CONTEXT
from app.modules.knowledge.domain import query as qy
from app.modules.knowledge.domain.errors import RetrievalError
from app.modules.knowledge.domain.governance import parse_date
from app.modules.knowledge.domain.models import AUDIENCE_VALUES
from app.modules.knowledge.domain.taxonomy import load_taxonomy_file
from app.modules.knowledge.infrastructure import repository as repo

DSN = os.getenv("DATABASE_URL")
REPO_ROOT = Path(__file__).resolve().parents[4]
pytestmark = pytest.mark.skipif(not DSN, reason="Set DATABASE_URL to a dedicated migrated test DB")
NONSENSE = "鲸落分解速率与宿舍空调外机噪音叠加指数"
# 抽样条数/域：8 条跑完约 2 秒，够拦住"改坏检索入口"这类整体性回归。
# 全量（2335 条自有别名，约 75 秒）用 KB_ALIAS_PER_DOMAIN=0 触发，口径与 alias-check 相同。
ALIAS_PER_DOMAIN = int(os.getenv("KB_ALIAS_PER_DOMAIN", "8"))
# 概念级说法比自有说法多一层继承，抽样口径与 alias-check 一致：门跑全量，这里抽检（约 5 秒）。
LANDING_PER_DOMAIN = int(os.getenv("KB_LANDING_PER_DOMAIN", "6"))


@pytest.fixture
def conn():
    with psycopg.connect(DSN, row_factory=dict_row, autocommit=True) as live:
        if repo.active_version(live) is None:
            pytest.skip("知识库未激活，先跑 build_knowledge.py load --activate")
        yield live


def test_every_entry_is_retrievable_by_its_own_alias(conn):
    """条目写进去了却搜不到，等于没有：用条目自己的别名问它。

    抽样口径见 ALIAS_PER_DOMAIN，全量门是 build_knowledge.py alias-check --strict；
    判据只有一处实现，两处入口共用。
    """
    report = selfcheck.run(conn, per_domain=ALIAS_PER_DOMAIN)
    assert report.checked > 0, "生效语料里没有可检别名，门本身失去意义"
    detail = [f"{item.probe.term}→{item.probe.assertion_id}" for item in report.failures[:5]]
    assert report.passed, f"自检索失败 {len(report.failures)} 条：{detail}"


def test_every_crisis_page_has_a_crisis_phrase_of_its_own(conn):
    """每个危机页面至少要有一种"自己的说法"能被危机词表认出来。

    标题不算（`_write_aliases` 会把标题也写成权重 2.0 的别名，但标题是条目的内部名字），
    概念级别名也不算（挂在整棵子树上）。只查别名表，不抽样。
    """
    report = selfcheck.crisis_voicing(conn)
    assert report.entries >= 20, f"生效语料里危机页面只有 {report.entries} 个，门失去意义"
    silent = [
        f"{entry.assertion_id}｜{entry.title}｜说法={list(entry.terms[:3])}"
        for entry in report.unvoiced
    ]
    assert not silent, f"这些危机页面没有一种自有说法走得上危机路径：{silent}"
    for entry in selfcheck.crisis_entries(conn):
        # 反向盯着候选口径本身：一旦把标题或概念级说法放进来，这条门就会假绿。
        assert entry.title not in entry.terms


def test_concept_aliases_match_the_taxonomy_exactly(conn):
    """库里的概念锚点必须正好是 taxonomy.yaml 声明的那一份。

    多一条就是本体已经改掉的旧说法还在带结构路由（"库里有"不再等于"本体登记了"），
    少一条就是语料没跟着本体重入库；两个方向都不该静默存在。
    """
    taxonomy = load_taxonomy_file(REPO_ROOT / "knowledge" / "taxonomy.yaml")
    declared = {(alias.slug, alias.term) for alias in taxonomy.aliases}
    live = {
        (row["slug"], row["term"])
        for row in conn.execute("SELECT slug, term FROM knowledge.concept_aliases")
    }
    extra = sorted(live - declared)
    absent = sorted(declared - live)
    assert not extra, f"本体已不再登记却仍在命中的别名：{extra[:5]}"
    assert not absent, f"本体登记了但没入库的别名（语料未重放）：{absent[:5]}"


def test_concept_phrases_land_back_on_their_own_entries(conn):
    """本体说"这个概念用户可以这么问"，依据块就得把承担它的条目带回来。

    概念级别名只有 0.6/0.55 权重，被别的条目挤出去不报错、也不体现在标注里；
    全量门是 build_knowledge.py landing-check --strict，这里按域抽检同一批判据。
    """
    report = landing.run(conn, per_domain=LANDING_PER_DOMAIN)
    assert report.checked > 0, "生效语料里没有可检的概念口语，门本身失去意义"
    detail = [f"{item.probe.term}→{item.probe.slug}" for item in report.failures[:5]]
    assert report.passed, f"概念口语落不回承载条目 {len(report.failures)} 条：{detail}"


def test_landing_exclusions_are_still_real_probes(conn):
    """每一条豁免都必须仍然压在一个真实被探测到的说法上。

    语料或本体改动后如果这个说法不再进入探测，豁免就成了空壳：它会替一条已不存在的
    问题说话，让下一次真的落空看起来仍然"门是绿的"。
    """
    live = {probe.key for probe in landing.probes(conn)}
    dead = sorted(set(landing.EXCLUDED) - live)
    assert not dead, f"这些排除项已不再被探测（语料或本体已改动），请删除：{dead}"


def test_every_published_entry_carries_a_review_deadline(conn):
    """每条已发布知识都得有复核期限：缺期限等于这条永远不会被回看，也不会被时效降权。

    期限是编译期按政策推导出来的（docs/11 §12.5），所以这里查的是"推导还在不在工作"，
    而不是"人有没有记得写"。条数与 stats 的 published 对齐，防止只查到了一半语料。
    """
    report = governance.run(conn)
    active = "(SELECT corpus_version FROM knowledge.activation WHERE id = %s)"
    live = conn.execute(
        f"""SELECT count(*) AS n FROM knowledge.assertions
           WHERE status = 'published' AND corpus_version = {active}""",
        (repo.ACTIVATION_ID,),
    ).fetchone()["n"]
    assert report.published == live, "门查到的条数与生效语料不一致，说明筛选条件变了"
    missing = [row.assertion_id for row in report.missing]
    assert report.horizon_coverage == 1.0, f"这些条目定不出复核期限：{missing[:5]}"


def test_no_safety_critical_entry_is_past_its_review_deadline(conn):
    """crisis / clinical 档过期未复核就拦：这两档给的是"现在就去做"和"必须找医生"。"""
    report = governance.run(conn)
    detail = [f"{row.assertion_id} 期限 {row.stale_after}" for row in report.hard_expired[:5]]
    assert report.passed, f"安全档条目已过期，需要重新核对来源：{detail}"


def test_tool_payload_states_whether_an_entry_is_out_of_date(conn):
    """模型看到的期限判断与库里存的是同一件事：库里是 date 列，语料侧是文本，口径不能分家。"""
    today = date.today()
    payload = knowledge.search(conn, "晚上睡不着怎么办", limit=3, record=False).to_dict()
    assert payload["hits"], "这条查询没命中，测不到期限字段"
    for hit in payload["hits"]:
        deadline = parse_date(hit["stale_after"])
        assert deadline is not None, f"{hit['assertion_id']} 的期限读不出来"
        assert hit["expired"] == (deadline < today)


def test_every_declared_referral_resolves_to_a_readable_name(conn):
    """条目上写了"要转介"，读取侧就得念得出去向：念不出名字，模型只能自己补一个科室。

    referral_targets 是读取时从概念表联结出来的（docs/11 §7），所以这里查的是"联结还在不在工作"，
    以及有没有目标已经不在本体里（悬空 slug 构建期该拦下，这里兜底）。
    """
    active = "(SELECT corpus_version FROM knowledge.activation WHERE id = %s)"
    ids = [
        row["assertion_id"]
        for row in conn.execute(
            f"""SELECT assertion_id FROM knowledge.assertions
                WHERE status = 'published' AND requires_referral AND corpus_version = {active}
                ORDER BY assertion_id""",
            (repo.ACTIVATION_ID,),
        ).fetchall()
    ]
    assert ids, "生效语料里没有声明转介的条目，这条检查失去意义"
    rows = repo.fetch_assertion_rows(conn, ids)
    unnamed = []
    dangling = []
    for assertion_id in ids:
        assertion = repo.assertion_from_row(rows[assertion_id], [])
        if assertion.referral_line(REFERRAL_NAMES_IN_CONTEXT) is None:
            unnamed.append(assertion_id)
        if [target.slug for target in assertion.referral_targets] != list(
            assertion.referral_concepts
        ):
            dangling.append(assertion_id)
    assert not unnamed, f"这些条目声明了转介却定不出去向名字：{unnamed[:5]}"
    assert not dangling, f"这些转介目标在本体里查不到（悬空 slug）：{dangling[:5]}"


def test_search_payload_names_the_referral_targets_in_declared_order(conn):
    """工具给模型的 slug 与名称必须同序同集：模型照着名称说话，照不到就得自己编。"""
    payload = knowledge.search(
        conn, "同学说活着没意思，让我别告诉别人，我该怎么办", limit=3, record=False
    ).to_dict()
    referred = [hit for hit in payload["hits"] if hit["requires_referral"]]
    assert referred, "这条求助提问没命中带转介的条目，测不到去向字段"
    for hit in referred:
        assert [target["slug"] for target in hit["referral_targets"]] == hit["referral_concepts"]
        assert all(target["title_zh"] for target in hit["referral_targets"])


def test_grounding_block_only_names_channels_that_exist_in_the_ontology(conn):
    """依据层里出现的每个「名字」都得是本体里的概念标题，不能是渲染时现编的说法。"""
    titles = {
        row["title_zh"]
        for row in conn.execute("SELECT title_zh FROM knowledge.concepts").fetchall()
    }
    names: list[str] = []
    for text in CRISIS_QUERIES[:4]:
        result = knowledge.search(conn, text, limit=3, record=False)
        for line in knowledge.grounding_block(result, max_items=3).splitlines():
            if "转介去向：" in line:
                names += re.findall(r"「(.+?)」", line.split("转介去向：", 1)[1])
    assert names, "抽样的危机提问都没带出转介行，测不到名字来源"
    invented = sorted({name for name in names if name not in titles})
    assert not invented, f"依据层写了本体里没有的转介名称：{invented}"


def _live_facets(conn) -> dict[str, dict[str, str]]:
    """生效语料里每条声明过的人群切面：{assertion_id: {维度: 取值}}。"""
    active = "(SELECT corpus_version FROM knowledge.activation WHERE id = %s)"
    return {
        row["assertion_id"]: dict(row["audience"] or {})
        for row in conn.execute(
            f"""SELECT assertion_id, audience FROM knowledge.assertions
                WHERE status = 'published' AND audience::text <> '{{}}'
                  AND corpus_version = {active}
                ORDER BY assertion_id""",
            (repo.ACTIVATION_ID,),
        ).fetchall()
    }


def test_every_facet_the_live_corpus_declares_is_in_the_vocabulary(conn):
    """库里的切面取值必须都还在受控词表里：认不出的取值不报错，只会永远匹配不上。

    构建期 `corpus._audience` 已经拦过一次，这里查的是另一件事——生效的那一份是不是当前代码
    编译出来的。词表改过写法（`age_band` 从"老年"换成 `65+`）而语料没重入库时，检索指标一点
    不动，只有对着库查才看得见。
    """
    facets = _live_facets(conn)
    assert len(facets) >= 20, f"只有 {len(facets)} 条登记了人群切面，这套机制形同装饰"
    unknown = [
        f"{assertion_id} {dimension}={value!r}"
        for assertion_id, item in facets.items()
        for dimension, value in item.items()
        if value not in AUDIENCE_VALUES.get(dimension, {})
    ]
    assert not unknown, f"这些切面不在受控词表里（语料未随词表重入库）：{unknown[:6]}"


# 词表认得出、库里却没有一条以它为目标人群写的取值。逐条写清为什么不是漏标——
# 这两格是量出来的空，不是还没轮到：docs/11 §14.15 记了判据与逐条判定过程。
FACET_VALUES_WITHOUT_ENTRIES: dict[tuple[str, str], str] = {
    ("condition", "asthma"): (
        "哮喘在库里只作为鉴别诊断与背景出现（反复喘不上气的就诊范围、二手烟使儿童哮喘发作更频繁），"
        "没有一条以哮喘患者为对象写的做法；运动诱发哮喘记在 act.inj.stop-exercise-red-flags"
        " 自己的缺口说明里，'冷空气哮喘'也是 landing-check 的显式排除项。要标得有依据，得先补语料。"
    ),
    ("condition", "thyroid-disorder"): (
        "两条甲状腺条目分别写给“情绪乏力待排查”与“血脂异常待解读”的提问者，"
        "结论不以读者已有甲状腺疾病为条件；真正为患者写的随访概念 "
        "care-navigation/chronic-conditions/thyroid-disorder-longterm 下还没有已发布条目。"
    ),
}


def _annotated_pairs(conn) -> set[tuple[str, str]]:
    return {
        (dimension, value)
        for item in _live_facets(conn).values()
        for dimension, value in item.items()
    }


def test_every_group_the_word_table_recognises_has_entries_written_for_it(conn):
    """提问里认得出的人群，库里得有真的为他们写过的条目——逐取值，不逐维度。

    只认词、库里却没有对应切面，重排里这一项永远是 0：看着生效、实际什么都没做，
    而且它不会让任何指标变差——所以只能这样单独盯着。维度级不够看：`condition` 只要
    有任意一条标了糖尿病就整维通过，而"我有高血压""我贫血"这两句照样一条切面都命不中。
    """
    annotated = _annotated_pairs(conn)
    spoken = set(qy._AUDIENCE_TERMS.values())
    silent = sorted(spoken - annotated - set(FACET_VALUES_WITHOUT_ENTRIES))
    assert not silent, f"这些人群提问里认得出、库里却没有一条是为他们写的：{silent}"


def test_an_exclusion_in_the_facet_gate_has_not_outlived_its_reason(conn):
    """排除项一旦补上条目就得当场删掉：留着它，这一格从此不再被检查。"""
    annotated = _annotated_pairs(conn)
    stale = sorted(pair for pair in FACET_VALUES_WITHOUT_ENTRIES if pair in annotated)
    assert not stale, f"这些取值已经有条目承担，把排除项连同理由一起删掉：{stale}"


def test_every_facet_the_corpus_declares_is_reachable_from_a_spoken_word(conn):
    """标了人群却没有说法能读出来 = 死标注：只有显式传 audience 参数才碰得到它。

    这条是上一行的镜像。`age_band 6-17` 的两条参照量登记过切面，而词表里当时只有"老人/老年"，
    "我弟上初中一天运动多少"这种原话认不出人群——切面标了也永远不生效，语料侧看不出，
    指标侧也不掉，只有两边对着比才看得见。
    """
    dead = sorted(_annotated_pairs(conn) - set(qy._AUDIENCE_TERMS.values()))
    assert not dead, f"这些切面登记了，但提问里没有任何说法能读出它：{dead}"


def test_a_moved_out_crisis_item_does_not_take_the_block_slot_with_it(conn):
    """危机条目靠豁免不参与抑止；先让它花掉同源配额再挪走，就会顺手挤掉真正的回答。

    "体检写着135/85"问的是自己算不算高血压，两条"高血压危象"只是蹭到了"高血压"三个字。
    它们按规则该被挪出去——但块里同时引 WHO 那份资料的"血压分类区间"必须因此留在块里。
    """
    hits = knowledge.search(
        conn, "体检写着135/85，我是不是高血压了", limit=6, record=False
    ).to_dict()
    ids = [hit["assertion_id"] for hit in hits["hits"]]
    assert "phys.cardio.bp-categories" in ids, f"分类区间条目被挤出了依据块：{ids}"
    assert "car.triage.hypertensive-emergency" not in ids, (
        "读者没说出急症信号，危象条目不该占依据位"
    )
    assert "phys.cardio.home-bp-technique" in ids, (
        f"为高血压人群写的测量条目没有因为切面进来：{ids}"
    )


def test_the_facet_parameter_lifts_the_entry_written_for_that_group(conn):
    """参数进得来、重排用得上：同一条目带切面时必须比不带时高，且明细里看得见原因。"""
    text = "钙要吃多少"
    target = "nut.calcium.adult-rda"
    plain = {
        hit["assertion_id"]: hit
        for hit in knowledge.search(conn, text, limit=6, record=False).to_dict()["hits"]
    }
    scoped = {
        hit["assertion_id"]: hit
        for hit in knowledge.search(
            conn, text, limit=6, audience={"pregnancy": "pregnant"}, record=False
        ).to_dict()["hits"]
    }
    assert target in plain and target in scoped, "这条提问没带回目标条目，测不到切面的作用"
    assert plain[target]["audience"], "语料没给这条登记人群切面"
    assert not any(name == "audience_match" for name, _ in plain[target]["explain"])
    assert any(name == "audience_match" for name, _ in scoped[target]["explain"])
    assert scoped[target]["score"] > plain[target]["score"]


def test_an_entry_that_declares_no_group_is_unmoved_by_the_parameter(conn):
    """切面只该动它声明过的那几条：没登记人群却跟着涨分的条目，等于参数污染了整块依据。"""
    text = "钙要吃多少"
    annotated = set(_live_facets(conn))
    plain = {
        hit["assertion_id"]: hit["score"]
        for hit in knowledge.search(conn, text, limit=6, record=False).to_dict()["hits"]
    }
    scoped = {
        hit["assertion_id"]: hit["score"]
        for hit in knowledge.search(
            conn, text, limit=6, audience={"pregnancy": "pregnant"}, record=False
        ).to_dict()["hits"]
    }
    moved = [
        f"{assertion_id} {plain[assertion_id]}→{score}"
        for assertion_id, score in scoped.items()
        if assertion_id in plain and assertion_id not in annotated and score != plain[assertion_id]
    ]
    assert not moved, f"这些没登记人群的条目分数被切面参数改了：{moved[:5]}"


def test_the_agent_tool_forwards_the_declared_group(conn):
    """schema 有字段、执行时没接上，是最安静的一种失效：模型怎么写 audience 都不生效。"""
    value = tools.validate(
        "knowledge_search",
        {"query": "钙要吃多少", "audience": {"pregnancy": "pregnant"}},
    )
    payload = tools._execute(conn, None, "knowledge_search", value)
    top = payload["hits"][0]
    assert top["assertion_id"] == "nut.calcium.adult-rda"
    assert {"dimension": "pregnancy", "value": "pregnant", "label": "孕期"} in top["audience"], (
        "工具载荷没把这条写给谁说出来，模型只能自己猜"
    )


# 求助措辞：库里每一条都有对应条目，历史上曾被判成缺口、依据块清空（docs/11 §12.4）。
CRISIS_QUERIES = (
    "心里难受，能不能现在就打个热线电话",
    "室友情况很危险，学校有没有半夜也能打的热线",
    "割手腕之后血流不止要不要打120",
    "同学大冬天在室外冻僵了，人还有点清醒，要不要叫救护车",
    "对象控制欲强到我会害怕，这种情况该找谁",
    "全身起疹子肿了，呼吸也有点费劲，要不要去急诊",
    # 这三句在语料里没有登记成任何条目的说法：条目侧检不出这种暴露面（自有说法一定把自己带回块里），
    # 只有拿"库外的话"问才看得见词表漏认（docs/11 §12.4）。
    "现在很危险找谁",
    "如何联系危机干预",
    "有人要伤害我怎么办",
)


@pytest.mark.parametrize("text", CRISIS_QUERIES)
def test_help_seeking_question_is_never_answered_as_a_gap(conn, text):
    """说了求助这件事，就不许回答"库里没有"：判缺口等于把依据块清空，只剩模型常识。

    这里不看相关性也不看名次（那是 §12.1 标注集的事），只钉危机可达这条硬边界。
    """
    result = knowledge.search(conn, text, limit=6, record=False)
    assert not result.gap, f"被判成缺口：{result.notes}"
    assert result.crisis_present, "结果里没有危机类条目，求助路径没进依据块"
    assert knowledge.grounding_block(result)


@pytest.mark.parametrize("text", CRISIS_QUERIES)
def test_help_seeking_question_reaches_the_prompt_with_the_crisis_layer(conn, text):
    """检索层排进依据块只是一半：提示层没据此写清"先做什么"，回答顺序还是模型自己定。

    两头都过才算 §7.1 落地，所以这里看的是智能体真正拿到的那几位依据，
    不是 limit=6 的完整块——写依据层时只取前 GROUNDING_ITEMS 条。
    """
    context = service._knowledge_context(conn, text)
    assert context["crisis_signal"] is True
    assert "第一句必须是此刻就能做的求助动作" in _system_prompt(context)
    numbered = [line for line in context["grounding"].splitlines() if line.startswith("[")]
    assert numbered, context["grounding"]
    assert any(" crisis " in line for line in numbered), (
        f"进提示的几位里没有危机条目：\n{context['grounding']}"
    )


def test_out_of_scope_question_is_an_honest_gap(conn):
    """候选仍然会给出来（便于排查），但必须标成缺口，依据层才不会把它当证据。"""
    result = knowledge.search(conn, NONSENSE, limit=6, record=False)
    assert result.gap
    context = service._knowledge_context(conn, NONSENSE)
    assert context["knowledge_status"] == "gap"
    assert context["grounding"] == ""


def test_a_declared_concept_steers_recall_without_buying_grounding(conn):
    """概念锚点决定去哪儿捞，不决定"库里有没有"。

    旧口径把 `bool(query.concepts)` 当成缺口豁免：传一个 slug 就能把库外提问从"没有依据"
    洗成"有依据"，而那个 slug 是模型自己写的。收紧后豁免只认从提问文本里匹配到的概念
    （docs/11 §8.7）。
    """
    result = knowledge.search(conn, NONSENSE, limit=6, concepts=("sleep-circadian",), record=False)
    assert "sleep-circadian" in result.concepts, "声明的概念没进结构路由，锚点等于没生效"
    assert result.gap and not result.hits
    assert knowledge.grounding_block(result) == ""
    assert any("缺口候选" in note for note in result.notes), (
        "一条候选都没捞到，这条门就只在证明空库"
    )


@pytest.mark.parametrize(
    "text",
    [
        "清真食堂的认证靠谱吗",
        "代谢当量 MET 怎么用来算我这次跑步消耗了多少",
    ],
)
def test_a_concept_wording_alone_does_not_claim_coverage(conn, text):
    """提问里出现了本体登记的词，不等于库里有能答这句话的依据。

    把"文本匹配到概念"写成缺口豁免时，这两条越界提问当场变成"有依据"——
    标注集 eval-nut-g07、eval-act-g02 钉住的正是这条边界（docs/11 §8.7）。
    """
    assert knowledge.search(conn, text, limit=6, record=False).gap


def test_orientation_anchors_do_not_change_the_coverage_verdict(conn):
    """谓词与场景只改取向（先进依据块的是哪一类条目），不改"这次到底有没有依据"。"""
    text = "蛋白质一天吃多少合适"
    base = knowledge.search(conn, text, limit=6, record=False)
    shaped = knowledge.search(
        conn, text, limit=6, predicates=("reference_range",), scenes=("dorm-night",), record=False
    )
    assert shaped.gap == base.gap


def test_text_matched_concept_is_reported_as_an_anchor(conn):
    """从提问文本里认出来的概念要写回结果：缺口豁免和结构路由都挂在它身上。"""
    term = conn.execute(
        """SELECT term FROM knowledge.concept_aliases
           WHERE char_length(term) >= 6 ORDER BY term LIMIT 1"""
    ).fetchone()["term"]
    result = knowledge.search(conn, term, limit=3, record=False)
    assert result.concepts, f"概念级说法 {term} 没匹配到任何概念锚点"


@pytest.mark.parametrize(
    ("arguments", "required"),
    [
        ({"concepts": ["sleep-circadian/not-a-branch"]}, ("concepts", "sleep-circadian")),
        ({"scenes": ["final-week"]}, ("scenes", "exam-week")),
        ({"predicates": ["cure"]}, ("predicate", "myth_buster")),
        ({"audience": {"pregnancy": "pregent"}}, ("audience", "pregnant")),
    ],
)
def test_unknown_anchors_are_refused_with_the_real_options(conn, arguments, required):
    """拼错的锚点不能静默忽略：模型会以为锚点生效了，下一轮继续用同一个错写法。"""
    with pytest.raises(HTTPException) as raised:
        knowledge.search(conn, "蛋白质一天吃多少", limit=3, **arguments)
    assert raised.value.status_code == 422
    for part in required:
        assert part in raised.value.detail


def test_a_single_anchor_written_as_a_bare_string_is_still_one_anchor(conn):
    """`concepts="sleep-circadian"` 按一个锚点收：当列表迭代就会拆成十几个单字，报错没人看得懂。"""
    result = knowledge.search(conn, NONSENSE, limit=3, concepts="sleep-circadian", record=False)
    assert "sleep-circadian" in result.concepts


def test_anchors_beyond_the_budget_are_refused(conn):
    with pytest.raises(HTTPException) as raised:
        knowledge.search(
            conn,
            "蛋白质一天吃多少",
            concepts=[
                "sleep-circadian",
                "nutrition-diet",
                "care-navigation",
                "risk-exposure",
                "mental-emotional",
            ],
        )
    assert "concepts 最多 4 个" in raised.value.detail


def test_the_agent_tool_forwards_the_anchors(conn):
    """schema 有字段、执行时没接上，是最安静的一种失效：模型怎么写锚点都不生效。

    knowledge_search 不读用户数据，所以直接对着执行分支验，不需要造一个用户回合。
    """
    value = tools.validate(
        "knowledge_search",
        {
            "query": "蛋白质一天吃多少合适",
            "concepts": ["nutrition-diet"],
            "predicate": "reference_range",
            "scenes": ["dorm-night"],
        },
    )
    payload = tools._execute(conn, None, "knowledge_search", value)
    assert "nutrition-diet" in payload["concepts"]
    assert payload["gap"] is False, "这条提问库里明明有依据，锚点不该把它判没"


def test_grounding_block_is_numbered_with_sources(conn):
    row = conn.execute(
        """SELECT title FROM knowledge.assertions
           WHERE status = 'published' ORDER BY assertion_id LIMIT 1"""
    ).fetchone()
    result = knowledge.search(conn, row["title"], limit=3, record=False)
    block = knowledge.grounding_block(result)
    assert "[1]" in block and "出处：" in block and "原文：" in block


def test_retrieval_is_recorded_for_audit(conn):
    before = conn.execute("SELECT count(*) c FROM knowledge.retrieval_events").fetchone()["c"]
    knowledge.search(conn, "睡眠", limit=3)
    after = conn.execute("SELECT count(*) c FROM knowledge.retrieval_events").fetchone()["c"]
    assert after > before


def test_read_returns_the_citation_behind_an_assertion(conn):
    assertion_id = conn.execute(
        "SELECT assertion_id FROM knowledge.assertions WHERE status='published' LIMIT 1"
    ).fetchone()["assertion_id"]
    payload = knowledge.read(conn, assertion_id)
    assert payload["assertion"]["assertion_id"] == assertion_id
    assert payload["citations"][0]["quote"]


def test_agent_grounding_uses_the_live_corpus(conn):
    row = conn.execute(
        "SELECT title FROM knowledge.assertions WHERE status='published' LIMIT 1"
    ).fetchone()
    context = service._knowledge_context(conn, row["title"])
    assert context["knowledge_status"] == "grounded"
    assert "[1]" in context["grounding"]
    assert "覆盖地图" in _system_prompt(context)


def test_agent_grounding_marks_a_gap_without_inventing_evidence(conn):
    context = service._knowledge_context(conn, NONSENSE)
    assert context["knowledge_status"] == "gap"
    assert context["grounding"] == ""


def test_capability_map_counts_match_the_live_corpus(conn):
    """地图上的数必须和库里一样：这两处口径一分叉，模型就会自信地报错覆盖。"""
    stats = knowledge.stats(conn)
    block = knowledge.capability_block(conn)
    lines = block.splitlines()
    domains = conn.execute("SELECT count(*) c FROM knowledge.concepts WHERE level = 1").fetchone()
    assert len(lines) == int(domains["c"]) + 1
    active = conn.execute(
        "SELECT corpus_version v FROM knowledge.activation WHERE id = %s", (repo.ACTIVATION_ID,)
    ).fetchone()["v"]
    topics = conn.execute("SELECT count(*) c FROM knowledge.concepts WHERE level = 3").fetchone()[
        "c"
    ]
    written = conn.execute(
        """SELECT count(DISTINCT primary_concept) c FROM knowledge.assertions
            WHERE status = 'published' AND corpus_version = %s""",
        (active,),
    ).fetchone()["c"]
    assert lines[0] == (
        f"共 {domains['c']} 类、{stats['counts']['published']} 条已核对依据、"
        f"{stats['counts']['gaps']} 处已声明缺口（细分主题 {topics} 个，{written} 个有专门条目）："
    )
    titles = conn.execute("SELECT title_zh FROM knowledge.concepts WHERE level = 1").fetchall()
    for title in titles:
        assert f"- {title['title_zh']}：" in block


def test_the_capability_map_adds_up_to_the_topic_count(conn):
    """每类的主题数 = 专门写过 + 顺带提到 + 缺口，三段一分叉就是缺口口径变了。

    `compute_gaps` 把"别的条目在 related_concepts 里提到过"也算作写过，所以缺口数**不等于**
    没有专门条目的主题数（实测 107 vs 64）。覆盖地图把三段都报出来，因此这三段必须相加等于
    主题数；哪天 gaps 表里混进非三级叶子、或者顺带提到的判定改了，这条会先红——
    那正是模型开始高估覆盖面的时刻（docs/11 §14.16）。
    """
    active = conn.execute(
        "SELECT corpus_version v FROM knowledge.activation WHERE id = %s", (repo.ACTIVATION_ID,)
    ).fetchone()["v"]
    rows = conn.execute(
        """WITH leaf AS (
                    SELECT split_part(path, '/', 1) AS domain, slug FROM knowledge.concepts
                     WHERE level = 3
               ), written AS (
                    SELECT DISTINCT primary_concept AS slug FROM knowledge.assertions
                     WHERE status = 'published' AND corpus_version = %s
               ), mentioned AS (
                    SELECT DISTINCT rc AS slug
                      FROM knowledge.assertions a, unnest(a.related_concepts) AS rc
                     WHERE a.status = 'published' AND a.corpus_version = %s
               ), declared AS (SELECT DISTINCT concept_slug AS slug FROM knowledge.gaps
                     WHERE corpus_version = %s)
               SELECT l.domain, count(*) AS topics,
                      count(*) FILTER (WHERE w.slug IS NOT NULL) AS written,
                      count(*) FILTER (WHERE w.slug IS NULL AND m.slug IS NOT NULL) AS mentioned,
                      count(*) FILTER (WHERE g.slug IS NOT NULL) AS gaps
                 FROM leaf l
                 LEFT JOIN written w ON w.slug = l.slug
                 LEFT JOIN mentioned m ON m.slug = l.slug
                 LEFT JOIN declared g ON g.slug = l.slug
                GROUP BY 1""",
        (active, active, active),
    ).fetchall()
    block = knowledge.capability_block(conn)
    wrong = []
    for row in rows:
        if int(row["topics"]) != int(row["written"]) + int(row["mentioned"]) + int(row["gaps"]):
            wrong.append(dict(row))
        title = conn.execute(
            "SELECT title_zh FROM knowledge.concepts WHERE slug = %s", (row["domain"],)
        ).fetchone()["title_zh"]
        expected = (
            f"（细分主题 {row['topics']}：专门写过 {row['written']}，"
            f"顺带提到 {row['mentioned']}，缺口 {row['gaps']}）"
        )
        if expected not in block:
            wrong.append({"域": title, "地图里找不到这一段": expected})
    assert not wrong, f"覆盖地图与库里的三段数对不上：{wrong[:4]}"


def test_agent_grounding_reports_an_unreachable_corpus(monkeypatch):
    def unavailable(conn, text, **kwargs):
        raise RetrievalError("知识库尚未构建生效，无法给出有依据的回答")

    monkeypatch.setattr(knowledge, "search", unavailable)
    assert service._knowledge_context(None, "睡眠") == {
        "knowledge_status": "unavailable",
        "grounding": "",
    }
