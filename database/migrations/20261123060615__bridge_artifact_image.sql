-- bridge: 产物允许内联回显的图片；字节进 media.assets，本表只留引用。
ALTER TABLE bridge.task_artifacts DROP CONSTRAINT task_artifacts_kind_check;
ALTER TABLE bridge.task_artifacts
    ADD CONSTRAINT task_artifacts_kind_check
    CHECK (kind IN ('diff','file','log','report','patch','image'));
