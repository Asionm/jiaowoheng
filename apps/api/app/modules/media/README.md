# 附件模块

功能归属：公共能力，随健康与计划功能共同完善；范围：上传、元数据、签名访问、清理。

- `domain/`：实体、值对象、纯业务规则；不引用 FastAPI 或数据库。
- `application/`：用例、事务边界、端口；不直接写 SQL。
- `infrastructure/`：本模块 SQL 仓储和外部适配器。
- `presentation/`：路由、请求与响应模型；不包含业务规则。
- `public.py`：其他模块唯一导入入口；优先复用 core 中的契约。

除 planning/journal 示例外，当前目录是开发边界预留，未实现业务。
认领、接口、验收见 `docs/03-work-breakdown.md`。
