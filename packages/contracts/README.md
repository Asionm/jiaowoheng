# API 契约

openapi.json 从 FastAPI 导出，schema.d.ts 从 OpenAPI 自动生成。
根目录执行 `python scripts/export_openapi.py` 与 `npm run api:types`，两者一同提交。
接口变化先评审，生成物不可手工编辑。语义约束见 docs/06-api-contracts.md。
