"""分词器契约测试。

这套测试钉的是"构建期与查询期必须落在同一个词元上"这件事：全角、大小写、标点、
数字与单位粘连，任何一侧悄悄改了就等于整个索引静默失效，所以宁可写死。
"""

from app.modules.knowledge.domain import tokenization as tok


def test_normalize_folds_fullwidth_case_and_punctuation():
    assert tok.normalize("１５０Min") == "150min"
    assert tok.normalize("咖啡，影响睡眠！") == "咖啡 影响睡眠"
    assert tok.normalize("  多   空格\t\n") == "多 空格"
    assert tok.normalize("") == ""


def test_cjk_uses_bigrams_and_keeps_single_char_runs():
    assert tok.tokenize("失眠怎么办") == ["失眠", "眠怎", "怎么", "么办"]
    assert tok.tokenize("我 睡") == ["我", "睡"]
    assert tok.tokenize("") == []


def test_latin_number_unit_runs_expand_to_recall_friendly_tokens():
    assert tok.tokenize("150min") == ["150min", "150", "min"]
    assert tok.tokenize("kcal/d") == ["kcal/d", "kcal", "d", "kcald"]
    assert tok.tokenize("PM2.5") == ["pm2.5", "pm"]


def test_mixed_run_does_not_glue_cjk_into_latin_token():
    # "每天300mg咖啡" 里的咖啡因要能被"咖啡"命中，不能只在整串相等时才命中。
    tokens = tok.tokenize("每天300mg咖啡")
    assert "咖啡" in tokens
    assert "300mg" in tokens
    assert "300" in tokens


def test_token_frequencies_counts_repeats_while_tokenize_dedupes():
    assert tok.token_frequencies("睡睡睡") == {"睡睡": 2}
    assert tok.tokenize("睡睡睡") == ["睡睡"]


def test_probe_text_strips_symbol_noise_for_fuzzy_route():
    assert tok.probe_text("PM2.5（细颗粒物）") == "pm25细颗粒物"


def test_query_tokens_drop_the_question_frame_but_keep_the_topic():
    # 二元组会把语气字和实词粘成库里罕见的词元（了一/紧吗），高 IDF 让它们比"头孢"更像关键词。
    assert tok.tokenize("喝了一点，要紧吗") == ["喝了", "了一", "一点", "要紧", "紧吗"]
    assert tok.query_tokens("喝了一点，要紧吗") == ["一点"]
    assert tok.query_tokens("失眠怎么办") == ["失眠", "眠怎", "怎么", "么办"]


def test_question_frame_does_not_outvote_the_topic():
    # "要不要"整族都是求判断的说法：留在词元里时，正文反复出现"不要"的长条目
    # 会在 BM25 上压过唯一真正指向主题的短条目，把跨域无关内容顶到第一位。
    assert tok.query_tokens("镁和锌要不要一起补") == ["镁和", "和锌", "锌要", "一起", "起补"]
    # 主题侧的"不要"不受影响：过滤只作用于查询，文档词表与索引仍然同源。
    assert "不要" in tok.token_frequencies("不要拿通用值套到自己身上")


def test_query_tokens_only_filter_the_query_side():
    # 文档侧必须继续用 tokenize：改成同一套过滤就等于词表和索引不再同源。
    text = "喝酒后要紧吗"
    assert "要紧" in tok.token_frequencies(text)
    assert "要紧" not in tok.query_tokens(text)
    assert tok.query_tokens("") == []


def test_tokenize_caps_token_count():
    tokens = tok.tokenize(" ".join(f"word{i}词{i}" for i in range(tok.MAX_TOKENS)))
    assert len(tokens) <= tok.MAX_TOKENS
