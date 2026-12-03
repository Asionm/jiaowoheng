-- 断言级 note 是语料契约里给复核者的说明（这条为什么这样定级、引文有什么坑）。
-- 编译产物把它写进库里，读路径 assertion_from_row 已经在取 a.note；
-- 之前没有这一列，复核信息走一轮入库就丢了。
ALTER TABLE knowledge.assertions ADD COLUMN note text;
