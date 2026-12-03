"""复核期限：每条已发布知识都带一个"到这天为止还可以当成现行结论"的日子。

语料里只有 10 条手写过 `stale_after`，其余留空。留空在检索侧等于永不过期（时效降权
拿满分），在治理侧等于"这条永远不必再回头看"——过期治理如果依赖人记得给某几条写日期，
它就只会覆盖想到过的那几条。所以期限由政策推导：条目自己声明的优先，没声明的按安全
等级从 `reviewed_at` 往后推。安全等级决定"这条错过期有多糟"，因此决定多久回来核一次。

推导放在编译期而不是运行期：库里存的必须是本次语料的确定产物，否则同一个语料版本会随
构建日期得到不同的期限，"哪条过期了"就不可复现了。
"""

from __future__ import annotations

import calendar
from datetime import date

from app.modules.knowledge.domain.models import ReviewStatus, SafetyClass

# 危机渠道与号码变得最快，也最贵（报错一位数就可能让人打不通）；临床阈值跟着指南修订
# 周期走；其余是行为与背景知识，共识变化以年计。
REVIEW_HORIZON_MONTHS: dict[SafetyClass, int] = {
    SafetyClass.CRISIS: 12,
    SafetyClass.CLINICAL: 18,
    SafetyClass.CAUTION: 24,
    SafetyClass.SELF_CARE: 24,
    SafetyClass.INFORMATIONAL: 36,
}

# 这两档过期之后拦得住构建：它们给的是"现在就去做 / 必须找医生"的结论。
# 其余档位过期只报告不拦，理由见 docs/11-knowledge-system.md §12.5。
HARD_EXPIRY_CLASSES: frozenset[SafetyClass] = frozenset({SafetyClass.CRISIS, SafetyClass.CLINICAL})
# 库里读到的是文本列，按取值比按枚举成员查更直白，也省下每处都要转一次枚举。
HARD_EXPIRY_VALUES: frozenset[str] = frozenset(item.value for item in HARD_EXPIRY_CLASSES)


def add_months(day: date, months: int) -> date:
    """按日历月推进，月末溢出截到当月最后一天（2027-01-31 加一个月是 2027-02-28）。"""
    total = day.month - 1 + months
    year = day.year + total // 12
    month = total % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def parse_date(value: object) -> date | None:
    """语料与库里的日期都按 ISO 文本存；非法值不猜，返回 None 交给调用方报错。"""
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def horizon_for(safety_class: SafetyClass) -> int:
    return REVIEW_HORIZON_MONTHS[safety_class]


def resolve_stale_after(
    *,
    status: ReviewStatus,
    safety_class: SafetyClass,
    reviewed_at: object,
    declared: object,
) -> str | None:
    """已发布条目的复核期限：声明的优先，否则从审阅日按政策推导。

    推导基准是条目自己的 `reviewed_at`（这句话哪天核对过），不是构建日期：后者会让同一
    份语料每次构建推出不同期限。审阅日太久远导致推导结果已经过期时照原样返回——那正是
    这门要报的事，不改成"缺期限"把这个信号藏起来。
    """
    if status is not ReviewStatus.PUBLISHED:
        return _text(declared)
    deadline = parse_date(declared)
    if deadline is not None:
        return deadline.isoformat()
    anchor = parse_date(reviewed_at)
    if anchor is None:
        return None
    return add_months(anchor, horizon_for(safety_class)).isoformat()


def _text(value: object) -> str | None:
    if value in (None, ""):
        return None
    return str(value).strip()[:10]
