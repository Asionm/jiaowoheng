-- 一条断言可以在同一来源的同一小节里引用两段不同的原文（例如把推荐量和适用范围
-- 分开取证）。原来的主键 (assertion_id, source_id, locator) 会把它们压成一行，
-- 后写的那条直接撞唯一约束。主键改为把引文哈希算进去：不同的原文各自留痕，
-- 完全重复的引文在编译期就被拦下（corpus._citations），不会走到这里。
ALTER TABLE knowledge.assertion_sources DROP CONSTRAINT assertion_sources_pkey;
ALTER TABLE knowledge.assertion_sources
    ADD PRIMARY KEY (assertion_id, source_id, locator, quote_sha256);
