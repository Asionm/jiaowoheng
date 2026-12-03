# PostgreSQL 与 SQL 版本管理

PostgreSQL 16，命名卷保存数据。Git 保存建表/变更 SQL、公共静态因子和无隐私种子，
不保存数据库目录、备份、真实用户记录或上传的图片。

## 迁移约定

唯一 DDL 来源是 `database/migrations/YYYYMMDDHHMMSS__module_description.sql`，时间戳使用 UTC。
创建：`python scripts/new_migration.py planning add_task_priority`，写完随业务 PR 提交。
已经被任意协作者执行的迁移不可修改或删除；补一个新迁移修正。
并行任务产生相同迁移时间戳时，在合并前重命名未发布文件；单人串行开发无需按人员分库。
如果本地私有试验改过旧迁移，在独立测试库重新验证，不能要求大家清空数据来适配。

执行：`docker compose run --rm migrate`；查看：`docker compose run --rm migrate python -m app.migrate status`。
Compose 启动顺序是 DB 健康 → migrate 成功 → API 健康 → Web。
启动依赖遵循 [Docker Compose 官方规则](https://docs.docker.com/compose/how-tos/startup-order/)。

迁移器采用 PostgreSQL advisory lock 防止同库并发执行，每文件一个事务，成功后登记 SHA-256。
已执行文件内容变化、文件丢失、时间戳重复都会拒绝执行。换行由 .gitattributes 统一成 LF。
迁移按文件名排序，允许并行分支产生较早的待执行文件，因此不能只靠时间戳表达依赖：
合并前必须在最新 main 迁移完成的数据库上执行新文件，同时在空库回放全量迁移。
跨模块迁移文件按 FK 前置顺序合入，不能仅在作者旧数据库上验证。

每份 SQL 不得包含 BEGIN/COMMIT，不做连接或角色切换；当前执行器不支持
`CREATE INDEX CONCURRENTLY` 等事务外操作。大表变更需单独 ADR 和运维步骤。
失败迁移回滚当前文件，后续文件不执行；此前成功文件保留。修复未成功文件后可重试。

## 兼容演进

先新增可空字段/新表 → 兼容代码 → 分批回填 → 再加约束 → 确认旧版本退役后另 PR 删旧字段。
禁止同 PR 直接重命名/删列导致旧 API 启动失败。生产采用向前修复 SQL，应用回滚须与现有 schema 兼容。
无自动 down；破坏性变更前备份并验证恢复。数据库内容修正也要区分 schema、公共种子和个人数据。

## 数据类型与访问

- UUID 主键；时间点用 timestamptz，API 传带 offset 的 ISO 8601；入库按 UTC 解释，展示用用户 IANA 时区。
- 日/周查询先把用户本地边界换为 UTC，使用 `[start, end)`，禁止按服务器 date 截断。
- numeric 存储能量/碳排估值，字段或契约显式标明 kcal、kg CO2e、分钟等单位；未知为 NULL。
- 外部模型元数据允许 JSONB；核心关系用列/外键，不能把整个用户状态存 JSON。
- 每张用户表有 user_id；所有读写从服务端会话取 user_id 并过滤，更新同时校验 version。
- schema 划分见 [PostgreSQL schema 文档](https://www.postgresql.org/docs/16/ddl-schemas.html)。当前仅代码约束跨域访问。
- 连接/事务采用 [Psycopg 3 的上下文管理](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)。

上线前由数据库任务负责人拆分迁移所有者 / 运行最小权限账号；开发 Compose 的单账号不代表生产权限方案已落地。
暂不启用 RLS，避免给开发演示造成已具备 DB 级租户隔离的误解；权限验收以双用户测试为准。

## 种子与备份

`database/seeds/development.sql` 包含本地用户与带盐密码哈希，幂等且不重置现有账号；development + BOOTSTRAP_LOCAL_ACCOUNT=true 时由 bootstrap 自动执行，其余环境不执行。
正式排放因子需要来源、版本、边界和评审，可新增独立版本化 SQL；不放伪造数值充当正式参考。
卷在 `docker compose down` 后保留；禁止把 `down -v` 放入日常启动脚本。
备份恢复见 [运行手册](runbooks/database-backup.md)。
