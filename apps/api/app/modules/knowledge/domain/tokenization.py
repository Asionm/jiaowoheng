"""中英混排分词：构建期与查询期共用同一实现。

PostgreSQL 的 simple 配置不对中文切分，因此这里把中文切成相邻二元组
（bigram），拉丁与数字串整体保留。构建与查询必须调用同一个函数，
否则两侧词表不一致会造成召回静默丢失。

规则
  1. 规范化：NFKC、小写、去控制字符，标点/空白作为分隔符。
  2. 连续 CJK：长度 >= 2 时产出全部相邻二元组；长度为 1 时保留单字，
     避免"痛""咳"这类单字查询彻底召不回。
  3. 连续拉丁/数字（允许内含 . % + - /）作为一个词元，并额外派生
     数字前缀、字母后缀、斜杠分段与纯字母段，使 "150min"、"pm2.5"、
     "kcal/d" 同时能被数值或单位命中。
  4. 词元按首次出现顺序去重；超过 MAX_TOKENS 时截断。
"""

from __future__ import annotations

import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_CJK_CLASS = "一-鿿㐀-䶿"
_RUN = re.compile(rf"[{_CJK_CLASS}]+|[^\s{_CJK_CLASS}]+")
_SYMBOL_NOISE = re.compile(r"[^\w" + _CJK_CLASS + r"]+")

MAX_TOKENS = 4000
MAX_TOKEN_LEN = 32


def normalize(text: str) -> str:
    """统一大小写、全角与不可见字符，把标点变成分隔符。

    "１５０min" 与 "150 min" 规范化后必须落在同一个词元上，否则构建期写入的
    词表和查询期生成的词表会系统性错配。
    """
    if not text:
        return ""
    out = _CONTROL.sub(" ", text)
    out = unicodedata.normalize("NFKC", out)
    out = out.lower()
    # 保留字母数字、CJK，以及少量参与数值/单位构成的符号；其余变为分隔符。
    out = "".join(
        ch if (ch.isalnum() or ch in ".%+-/" or _is_cjk(ch) or ch.isspace()) else " " for ch in out
    )
    out = re.sub(r"\s+", " ", out)
    return out.strip()


def _is_cjk(ch: str) -> bool:
    return bool(ch) and bool(re.match(rf"[{_CJK_CLASS}]", ch))


def _cjk_tokens(run: str) -> list[str]:
    if len(run) == 1:
        return [run]
    return [run[i : i + 2] for i in range(len(run) - 1)]


def _word_tokens(run: str) -> list[str]:
    """把拉丁/数字串拆成主词元加派生词元。"""
    compact = run.replace(" ", "")
    if not compact or len(compact) > MAX_TOKEN_LEN:
        return []
    tokens = [compact]
    # 数字前缀与字母后缀分开："150min" -> 150 / min
    split = re.match(r"^(\d+(?:[.,]\d+)?%?)([a-z][a-z0-9.+/]*)$", compact)
    if split:
        tokens += [split.group(1), split.group(2)]
    # 斜杠分段："kcal/d" -> kcal / d
    if "/" in compact:
        tokens += [part for part in compact.split("/") if part]
    # 字母穿插数字："pm2.5" -> pm
    letters = re.sub(r"[^a-z]", "", compact)
    if letters and letters != compact and len(letters) >= 2:
        tokens.append(letters)
    return tokens


def tokenize(text: str) -> list[str]:
    """有序去重的词元序列。空输入返回空列表。"""
    tokens: list[str] = []
    for run in _RUN.findall(normalize(text)):
        if _is_cjk(run[0]):
            tokens.extend(_cjk_tokens(run))
        else:
            tokens.extend(_word_tokens(run))
    seen = dict.fromkeys(tokens)
    if len(seen) > MAX_TOKENS:
        seen = dict(list(seen.items())[:MAX_TOKENS])
    return list(seen)


def token_frequencies(text: str) -> dict[str, int]:
    """按出现次数统计词元，供 BM25 的词频项使用。"""
    frequency: dict[str, int] = {}
    for run in _RUN.findall(normalize(text)):
        for token in _cjk_tokens(run) if _is_cjk(run[0]) else _word_tokens(run):
            frequency[token] = frequency.get(token, 0) + 1
    return frequency


# 问句框架本身不指向任何主题，但二元组切分会把它们和实词粘成库里罕见的词元：
# "在吃头孢，晚上有饭局喝了一点，要紧吗" 出 了一/紧吗/要紧，df 只有 2~3。
# BM25 与覆盖率都按 df 定权，这些噪声词元于是比"头孢"更像关键词，
# 让"一次读数说明不了诊断"这种通用条目压过真正的答案，也把覆盖率压进缺口闸门。
_FRAME_CHARS = frozenset("了吗呢吧啊呀哦嘛呗啦")
# 语气字之外只剩这一组：整词就是"求个判断"的说法，没有主题成分。
# "要不要"这三个二元组同样如此：它们在任何一条内容里都不是主题，但一旦进入 BM25，
# 长条目因为正文里反复出现"不要/要不/要一"而拿到比真正的主题词元更高的分数——实测
# "镁和锌要不要一起补" 被 268 词元的"咨询还是吃药"以 8.41 压过正确条目的 7.09，
# 差的全是框架词元的频率，不是相关性。
_FRAME_BIGRAMS = frozenset({"要紧", "要不", "不要", "要一"})


def query_tokens(text: str) -> list[str]:
    """查询侧词元：共用分词之后再剔掉问句框架，文档侧继续用 tokenize。

    只作用于查询是为了不动已入库的词表；框架词元留在文档词频里无害，
    因为查询不再拿它们去比对，重叠数自然降为零。
    """
    return [
        token
        for token in tokenize(text)
        if len(token) != 2 or (not (_FRAME_CHARS & set(token)) and token not in _FRAME_BIGRAMS)
    ]


def probe_text(text: str) -> str:
    """模糊匹配路使用的文本：去掉符号噪声，保留字母数字与 CJK。"""
    return _SYMBOL_NOISE.sub("", normalize(text))
