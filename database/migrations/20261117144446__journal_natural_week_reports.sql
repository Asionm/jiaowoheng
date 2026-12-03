-- journal: natural_week_reports; append-only migration
-- 自然周回顾（docs/09 §8.1：用户时区周一至周日）。既有 'weekly' 语义是
-- 以所选日结束的近七天滚动回顾，保持不变，另行新增报告类型。
ALTER TABLE journal.reports DROP CONSTRAINT reports_report_type_check;
ALTER TABLE journal.reports ADD CONSTRAINT reports_report_type_check
    CHECK (report_type IN ('daily', 'weekly', 'natural_week'));
