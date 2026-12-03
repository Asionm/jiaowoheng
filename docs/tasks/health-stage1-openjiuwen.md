# 健康第一阶段手工记录 + openJiuwen 智能体框架

日期：2026-11-17。分支：`feat/flutter-android-web`（随后续任务一起验收）。状态：待验收。

## 目标与范围

按 `docs/03-work-breakdown.md` 推进两项：

1. 健康第一阶段：手工记录饮食、运动、睡眠与压力，写入时间线。
2. 智能体框架统一：按用户决定，Agent 统一使用 openJiuwen agent-core 实现；
   大模型 API 配置写入环境变量。

## 实现

### 智能体框架（openJiuwen）

- 依赖：`apps/api/requirements.in` 增加 `openjiuwen>=0.1.20,<0.2`（Apache-2.0，
  `github.com/openJiuwen-ai/agent-core`），`scripts/lock_backend.py` 重新锁定。
- `agent/infrastructure/provider.py`：`OpenJiuwenProvider` 用 openJiuwen
  `ReActAgent`（`ReActAgentConfig` + `ModelClientConfig` + `ModelRequestConfig`），
  经 `Runner.run_agent` 运行；系统提示词注入诚实规则、授权数据汇总与最近对话。
- 配置（env，`.env.example` 与 compose 已透传）：
  `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` 三项全部配置才启用；
  `LLM_PROVIDER`（默认 OpenAI，兼容 DeepSeek/Qwen/GLM/Ollama 等 OpenAI 兼容端点）、
  `LLM_MAX_ITERATIONS`（默认 3）、`LLM_TIMEOUT_SECONDS`（默认 25）。
- 行为：用户消息先提交，模型在事务外调用，回复短事务保存（幂等恢复安全）；
  模型失败回退规则模式并追加"（大模型暂时不可用，本次由规则模式回复。）"；
  `/agent/status` 如实返回 local_rules / llm。
- 未配置任何 Key 时不引入 openjiuwen 导入（惰性 import），规则模式启动保持轻量。

### 健康手工记录

- 表结构使用既有迁移 `20261112000004__health_records.sql`，无新增迁移。
- 新增 `/health/meals`、`/health/exercises`、`/health/checkins`（POST/GET），
  每条记录同步写 journal 事件（`health.*.recorded.v1`，status=recorded）。
- 服务端校验：食物条目非空且各 ≤100 字符；能量区间成对填写且上限 ≥ 下限；
  运动时长 1-1440；打卡至少一项（睡眠 0-24 小时，压力/精力 1-5）。
- OpenAPI 与 Dart 契约已重新生成（`scripts/export_openapi.py` / `export_dart_contracts.py`）。

### Flutter 客户端

- 健康页改为真实录入：饮食（条目 + 可选 kcal 区间）、运动、身心打卡（下拉 1-5），
  保存后提示并刷新"最近记录"列表；错误本地预校验 + 服务端错误提示。
- Agent 消息请求超时放宽到 120 秒（大模型回合可能较慢）。

## 实际验证

- 后端：ruff 通过；`pytest` 29 通过 —— 16 单测（provider/状态/诚实回退/提示词规则）
  + 13 集成（专用迁移库 `jiawoheng_test`，含新增的健康记录写时间线、
  Agent 大模型路径与回退、幂等重放等用例）。
- openjiuwen 0.1.20.post3 在项目 venv 安装成功；ReActAgent 构建冒烟通过
  （配置映射、max_iterations、on_max_iterations 已由单测锁死）。
- 大模型真实端点未验证：本机没有可用的 API Key；集成测试用注入的假 runner
  覆盖了框架调用路径，填入真实 Key 后需按"验收步骤"补测。
- **Flutter 已在本机验证**（SDK 位于 `D:\tmp\jwh-tools\flutter`，Flutter 3.50.0）：
  首次 `flutter analyze` 抓出健康页 3 处问题（const 列表内使用 `for` 元素、
  `DropdownButtonFormField.value` 弃用），已修复为 `initialValue`；复跑 analyze 零问题；
  `flutter test` 4 项全部通过；`flutter build web` 构建成功。

## 验收步骤

1. 复制 `.env.example`，填入 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`，
   `docker compose up -d --build`（API 镜像会安装 openjiuwen，体积明显增大）。
2. 登录后 `GET /api/v1/agent/status` 应返回 `mode: "llm"`；发消息得到模型回复。
   故意填错 `LLM_BASE_URL` 再发消息：回复应为规则文案并以"大模型暂时不可用"结尾。
3. 清空三项变量重启：status 回到 `local_rules`，回复为规则模式。
4. 健康页记录一餐、一次运动、一次打卡；「我的」时间线出现对应"记录饮食/运动/睡眠"条目，
   近七天统计的健康计数增加；刷新后记录仍在。
5. 不填任何打卡项或只填能量上限，前端拦截；绕过前端直接 POST 应返回 422。

## 未完成与兼容性

- openJiuwen 未注册业务工具：Agent 尚不能代查/代写健康与计划数据（写业务本就需用户确认，
  属于各功能线第二阶段）。
- 流式回复、会话内多轮框架记忆（当前每轮新建 ReAct 会话，历史由数据库注入提示词）、
  拍照识别与碳足迹估算未做。
- Docker API 镜像因 openjiuwen 依赖链（含 pymilvus/transformers 等）显著增大；
  未配置大模型时运行时不加载这些模块。
- React `apps/web`（迁移参考）未同步健康录入页。
