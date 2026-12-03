-- agent: delegation inquiry slot; append-only migration
-- 待办 → 桌面委派建议复用 inquiries（docs/tasks/agent-supervisor.md §4）：
-- slot=4 为委派建议位，一天至多一条（UNIQUE(user, local_date, slot) 幂等），不与每日三问抢位。
ALTER TABLE agent.inquiries DROP CONSTRAINT inquiries_slot_check;
ALTER TABLE agent.inquiries
    ADD CONSTRAINT inquiries_slot_check CHECK (slot BETWEEN 0 AND 4);
