# 健康模块

功能归属：健康功能线；范围：饮食、运动、睡眠与压力自评。

- `domain/`：实体、值对象、纯业务规则；不引用 FastAPI 或数据库。
- `application/`：用例、事务边界、端口；不直接写 SQL。
- `infrastructure/`：本模块 SQL 仓储和外部适配器。
- `presentation/`：路由、请求与响应模型；不包含业务规则。
- `public.py`：其他模块唯一导入入口；优先复用 core 中的契约。

已实现第一阶段手工记录：饮食（条目 + 可选能量区间）、运动（内容 + 时长）、身心打卡
（睡眠/压力/精力至少一项），每条写入 journal 时间线（`health.*.recorded.v1`）。
列表接口支持 `day=YYYY-MM-DD`（按用户时区过滤）；`GET /daily` 返回区间内每日记录数
（供健康日历打点，区间 ≤ 62 天）。

拍照识图：`POST /meals/analyze-image` 保存照片到 `media.assets`（经 `media/public.py`，
JPG/PNG/WebP、≤4MB）并调用配置的多模态模型层生成候选；模型未接通或识别失败时
`status=unavailable` 并如实说明，不编造结果。`POST /meals/confirm-image` 在用户确认后
以 `source='ai'` 落库（image_id/model_version/estimation_source/confirmed_at 一并写入）。
识图客户端在 `infrastructure/vision.py`（OpenAI 兼容 chat/completions + 图片消息）。
碳足迹估算与 Agent 写入确认待接入。表结构见
`database/migrations/20261112000004__health_records.sql`。
认领、接口、验收见 `docs/03-work-breakdown.md`。

设备记录按用户、供应商及外部记录标识幂等导入，设备睡眠与身心自报分别展示。
回顾按设备来源及日期区间汇总，每个来源每天采用一份快照，设备指标独立于自报指标。
清除导入记录时同步移除对应时间线，并失效受影响日期的报告快照。当前 OPPO 来源为模拟数据。
