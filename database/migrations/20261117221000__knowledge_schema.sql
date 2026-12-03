-- knowledge: knowledge system schema
-- 设计依据 docs/11-knowledge-system.md。概念层 / 来源层 / 断言层 / 检索层各自独立。
-- 只追加，不修改已发布迁移。

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE SCHEMA knowledge;

-- ---------------------------------------------------------------- 概念层
-- slug 是完整路径（域/分支/落点），因此子树遍历只需前缀匹配，不需要 ltree：
-- ltree 的标签字符集不允许连字符，与 slug 命名冲突。
CREATE TABLE knowledge.concepts (
    slug        text PRIMARY KEY CHECK (slug ~ '^[a-z0-9][a-z0-9._/-]{1,199}$'),
    parent_slug text,
    level       smallint NOT NULL CHECK (level BETWEEN 1 AND 4),
    path        text NOT NULL UNIQUE,
    title_zh    text NOT NULL,
    title_en    text,
    sort        integer NOT NULL DEFAULT 0,
    CONSTRAINT concepts_parent_fkey
        FOREIGN KEY (parent_slug) REFERENCES knowledge.concepts(slug) ON DELETE CASCADE
);
CREATE INDEX concepts_parent_idx ON knowledge.concepts(parent_slug);
CREATE INDEX concepts_path_prefix_idx ON knowledge.concepts(path text_pattern_ops);

CREATE TABLE knowledge.concept_relations (
    from_slug  text NOT NULL REFERENCES knowledge.concepts(slug) ON DELETE CASCADE,
    to_slug    text NOT NULL REFERENCES knowledge.concepts(slug) ON DELETE CASCADE,
    kind       text NOT NULL CHECK (kind IN
                 ('related_to','reduces_risk','worsens','contradicts',
                  'requires_referral','assessed_by','interacts_with')),
    note       text,
    PRIMARY KEY (from_slug, to_slug, kind),
    CONSTRAINT concept_relations_no_self CHECK (from_slug <> to_slug)
);

CREATE TABLE knowledge.concept_aliases (
    slug  text NOT NULL REFERENCES knowledge.concepts(slug) ON DELETE CASCADE,
    term  text NOT NULL,
    lang  text NOT NULL DEFAULT 'zh' CHECK (lang IN ('zh','en','mixed','num')),
    PRIMARY KEY (slug, term)
);
CREATE INDEX concept_aliases_term_idx ON knowledge.concept_aliases(term);

-- ---------------------------------------------------------------- 来源层
CREATE TABLE knowledge.sources (
    source_id       text PRIMARY KEY CHECK (source_id ~ '^[a-z0-9][a-z0-9_]{2,79}$'),
    publisher       text NOT NULL,
    publisher_slug  text NOT NULL,
    title           text NOT NULL,
    url             text NOT NULL,
    language        text NOT NULL DEFAULT 'en' CHECK (language IN ('en','zh','other')),
    accessed_at     timestamptz NOT NULL,
    http_status     integer,
    content_type    text,
    raw_path        text,
    extracted_path  text,
    sha256          text CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'),
    bytes           integer CHECK (bytes IS NULL OR bytes >= 0),
    license         text NOT NULL,
    license_class   text NOT NULL CHECK (license_class IN
                      ('public-domain','open-license','reference-only','restricted')),
    evidence_class  text NOT NULL CHECK (evidence_class IN
                      ('guideline','systematic-review','rct','cohort-study',
                       'consensus-statement','reference-database','authoritative-website',
                       'registry-surveillance','single-study','traditional-medical-text')),
    credibility_tier smallint NOT NULL CHECK (credibility_tier BETWEEN 1 AND 5),
    topics          text[] NOT NULL DEFAULT '{}',
    status          text NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','failed','stale-source')),
    status_note     text,
    recheck_after   date,
    anchor_count    integer CHECK (anchor_count IS NULL OR anchor_count >= 0),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX sources_evidence_class_idx ON knowledge.sources(evidence_class);
CREATE INDEX sources_status_idx ON knowledge.sources(status);

-- 抽取文本的锚点段落；citation.locator 指向这里，使引用可被机器验证。
CREATE TABLE knowledge.excerpt_sections (
    source_id   text NOT NULL REFERENCES knowledge.sources(source_id) ON DELETE CASCADE,
    locator     text NOT NULL,
    heading     text NOT NULL,
    body        text NOT NULL,
    body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{64}$'),
    ordinality  integer NOT NULL,
    PRIMARY KEY (source_id, locator)
);

-- ---------------------------------------------------------------- 断言层
CREATE TABLE knowledge.assertions (
    id                        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    assertion_id              text NOT NULL UNIQUE CHECK (assertion_id ~ '^[a-z0-9][a-z0-9_.:/-]{2,159}$'),
    title                     text NOT NULL CHECK (char_length(title) BETWEEN 4 AND 300),
    predicate                 text NOT NULL CHECK (predicate IN
        ('definition','mechanism','recommend','limit','reference_range','risk_factor',
         'protective_factor','myth_buster','procedure','self_check','red_flag','referral',
         'expectation','comparison','precaution','contraindication')),
    primary_concept           text NOT NULL REFERENCES knowledge.concepts(slug),
    related_concepts          text[] NOT NULL DEFAULT '{}',
    body                      text NOT NULL CHECK (char_length(body) BETWEEN 8 AND 4000),
    payload                   jsonb NOT NULL DEFAULT '{}'::jsonb,
    audience                  jsonb NOT NULL DEFAULT '{}'::jsonb,
    scenes                    text[] NOT NULL DEFAULT '{}',
    uncertainty               jsonb,
    applicability             text NOT NULL CHECK (applicability IN
        ('actionable','professional','background','emergency')),
    safety_class              text NOT NULL CHECK (safety_class IN
        ('informational','self-care','caution','clinical','crisis')),
    requires_referral         boolean NOT NULL DEFAULT false,
    referral_concepts         text[] NOT NULL DEFAULT '{}',
    contraindications         text[] NOT NULL DEFAULT '{}',
    evidence_quality          text NOT NULL CHECK (evidence_quality IN
        ('high','moderate','low','very-low')),
    evidence_direction        text NOT NULL CHECK (evidence_direction IN
        ('consistent','mixed','limited','contradictory')),
    recommendation_strength   text NOT NULL CHECK (recommendation_strength IN
        ('strong','conditional','not-a-recommendation')),
    language                  text NOT NULL DEFAULT 'zh' CHECK (language IN ('zh','en')),
    status                    text NOT NULL DEFAULT 'draft' CHECK (status IN
        ('draft','reviewed','published','deprecated')),
    corpus_version            text,
    source_count              smallint NOT NULL DEFAULT 0 CHECK (source_count BETWEEN 0 AND 20),
    quote_verified            boolean NOT NULL DEFAULT false,
    reviewed_by               text,
    reviewed_at               timestamptz,
    stale_after               date,
    supersedes                text,
    created_at                timestamptz NOT NULL DEFAULT now(),
    updated_at                timestamptz NOT NULL DEFAULT now(),
    -- 安全等级是下限：临床与危机类条目不得伪装成可直接照做的自助建议。
    CONSTRAINT assertions_safety_applicability CHECK (
        (safety_class IN ('crisis') AND applicability = 'emergency')
        OR (safety_class = 'clinical' AND applicability <> 'actionable')
        OR (safety_class IN ('informational','self-care','caution'))
    ),
    CONSTRAINT assertions_crisis_referral CHECK (
        safety_class <> 'crisis' OR requires_referral
    )
);
CREATE INDEX assertions_concept_idx ON knowledge.assertions(primary_concept);
CREATE INDEX assertions_related_concepts_idx ON knowledge.assertions USING gin(related_concepts);
CREATE INDEX assertions_status_safety_idx ON knowledge.assertions(status, safety_class);
CREATE INDEX assertions_predicate_idx ON knowledge.assertions(predicate);
CREATE INDEX assertions_scenes_idx ON knowledge.assertions USING gin(scenes);

CREATE TABLE knowledge.assertion_sources (
    assertion_id text NOT NULL REFERENCES knowledge.assertions(assertion_id) ON DELETE CASCADE,
    source_id    text NOT NULL REFERENCES knowledge.sources(source_id),
    locator      text NOT NULL,
    quote        text NOT NULL CHECK (char_length(quote) BETWEEN 8 AND 1200),
    quote_sha256 text NOT NULL CHECK (quote_sha256 ~ '^[0-9a-f]{64}$'),
    note         text,
    ordinality   smallint NOT NULL DEFAULT 1,
    PRIMARY KEY (assertion_id, source_id, locator),
    CONSTRAINT assertion_sources_locator_exists FOREIGN KEY (source_id, locator)
        REFERENCES knowledge.excerpt_sections(source_id, locator) ON DELETE CASCADE
)
;

CREATE TABLE knowledge.assertion_aliases (
    assertion_id text NOT NULL REFERENCES knowledge.assertions(assertion_id) ON DELETE CASCADE,
    term         text NOT NULL,
    weight       real NOT NULL DEFAULT 1 CHECK (weight > 0 AND weight <= 4),
    PRIMARY KEY (assertion_id, term)
);
CREATE INDEX assertion_aliases_term_idx ON knowledge.assertion_aliases(term);

-- ---------------------------------------------------------------- 检索层
-- 分词由构建与查询共用同一实现（中文 bigram + 拉丁/数字整词），因此候选入口
-- 使用词元数组的 GIN 重叠索引，而不是 PG 自带 text search：PG 的 simple 配置
-- 不做中文切分，且生成列需要 immutable 表达式，两者都会让构建侧与查询侧不一致。
CREATE TABLE knowledge.search_index (
    assertion_id  text PRIMARY KEY REFERENCES knowledge.assertions(assertion_id) ON DELETE CASCADE,
    tokens        text[] NOT NULL,
    token_tf      jsonb NOT NULL,
    token_count   integer NOT NULL CHECK (token_count > 0),
    unique_tokens integer NOT NULL CHECK (unique_tokens > 0),
    trigram_text  text NOT NULL DEFAULT '',
    embedding     double precision[],
    embedding_model text,
    CONSTRAINT search_index_embedding_shape CHECK (
        embedding IS NULL OR (embedding_model IS NOT NULL AND array_length(embedding, 1) > 0)
    )
);
CREATE INDEX search_index_tokens_idx ON knowledge.search_index USING gin(tokens);
CREATE INDEX search_index_trigram_idx ON knowledge.search_index USING gin(trigram_text gin_trgm_ops);

CREATE TABLE knowledge.token_stats (
    token text PRIMARY KEY,
    df    integer NOT NULL CHECK (df > 0),
    idf   double precision NOT NULL CHECK (idf >= 0)
);

CREATE TABLE knowledge.corpus_stats (
    key   text PRIMARY KEY,
    value double precision NOT NULL
);

-- ---------------------------------------------------------------- 构建与治理
CREATE TABLE knowledge.build_runs (
    corpus_version text PRIMARY KEY,
    stage          text NOT NULL CHECK (stage IN ('validate','compile','load','activate')),
    started_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    counts         jsonb NOT NULL DEFAULT '{}'::jsonb,
    findings       jsonb NOT NULL DEFAULT '[]'::jsonb,
    active         boolean NOT NULL DEFAULT false
);

-- 当前生效的语料版本；检索只读取该版本的 published 条目。
CREATE TABLE knowledge.activation (
    id             smallint PRIMARY KEY CHECK (id = 1),
    corpus_version text NOT NULL REFERENCES knowledge.build_runs(corpus_version),
    activated_at   timestamptz NOT NULL DEFAULT now(),
    note           text
);

CREATE TABLE knowledge.retrieval_events (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    corpus_version text,
    query_sha256   text NOT NULL CHECK (query_sha256 ~ '^[0-9a-f]{64}$'),
    intent         text,
    strategies     text[] NOT NULL DEFAULT '{}',
    hit_ids        text[] NOT NULL DEFAULT '{}',
    scores         double precision[] NOT NULL DEFAULT '{}',
    hit_count      smallint NOT NULL DEFAULT 0,
    gap            boolean NOT NULL DEFAULT false,
    latency_ms     integer CHECK (latency_ms IS NULL OR latency_ms >= 0)
);
CREATE INDEX retrieval_events_time_idx ON knowledge.retrieval_events(created_at DESC);

CREATE TABLE knowledge.eval_cases (
    case_id        text PRIMARY KEY,
    query          text NOT NULL,
    expect_any     text[] NOT NULL DEFAULT '{}',
    expect_none    text[] NOT NULL DEFAULT '{}',
    forbidden_any  text[] NOT NULL DEFAULT '{}',
    must_be_empty  boolean NOT NULL DEFAULT false,
    min_hits       smallint NOT NULL DEFAULT 1,
    audience       jsonb NOT NULL DEFAULT '{}'::jsonb,
    tags           text[] NOT NULL DEFAULT '{}',
    note           text
);

CREATE TABLE knowledge.eval_runs (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_at         timestamptz NOT NULL DEFAULT now(),
    corpus_version text,
    strategy_set   text NOT NULL,
    case_count     integer NOT NULL,
    metrics        jsonb NOT NULL,
    failures       jsonb NOT NULL DEFAULT '[]'::jsonb,
    passed         boolean NOT NULL
);

CREATE TABLE knowledge.gaps (
    concept_slug text NOT NULL REFERENCES knowledge.concepts(slug) ON DELETE CASCADE,
    corpus_version text NOT NULL,
    reason       text NOT NULL CHECK (reason IN
                   ('no-source','source-unreachable','pending-review','out-of-scope')),
    note         text,
    PRIMARY KEY (concept_slug, corpus_version)
);

-- ---------------------------------------------------------------- 触发器
CREATE OR REPLACE FUNCTION knowledge.touch_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER assertions_touch BEFORE UPDATE ON knowledge.assertions
    FOR EACH ROW EXECUTE FUNCTION knowledge.touch_updated_at();
CREATE TRIGGER sources_touch BEFORE UPDATE ON knowledge.sources
    FOR EACH ROW EXECUTE FUNCTION knowledge.touch_updated_at();

-- published 条目必须至少有一个已验证引用：这是防"知识编造"的数据库侧兜底。
CREATE OR REPLACE FUNCTION knowledge.assert_publication_integrity() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'published' THEN
        IF NEW.corpus_version IS NULL THEN
            RAISE EXCEPTION 'published assertion % has no corpus_version', NEW.assertion_id;
        END IF;
        IF NOT NEW.quote_verified THEN
            RAISE EXCEPTION 'published assertion % is not quote-verified', NEW.assertion_id;
        END IF;
        IF NEW.source_count < 1 THEN
            RAISE EXCEPTION 'published assertion % has no citation', NEW.assertion_id;
        END IF;
        IF NEW.safety_class IN ('crisis','clinical') AND NEW.applicability = 'actionable' THEN
            RAISE EXCEPTION 'published assertion % must not be actionable', NEW.assertion_id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER assertions_publication_guard BEFORE INSERT OR UPDATE ON knowledge.assertions
    FOR EACH ROW EXECUTE FUNCTION knowledge.assert_publication_integrity();
