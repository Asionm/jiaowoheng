-- bridge: desktop_task_flow; append-only migration
-- 桌面连通器：设备档案、配对码、任务状态机、append-only 事件流、产物与业务关联。
-- 设计见 docs/12-desktop-bridge.md 与 docs/adr/0003-desktop-bridge.md。
CREATE SCHEMA bridge;

-- 已配对的桌面设备。令牌只存摘要；agents/policy 是设备自报的能力与本地策略快照。
CREATE TABLE bridge.devices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    name text NOT NULL,
    platform text NOT NULL DEFAULT '',
    connector_version text NOT NULL DEFAULT '',
    token_hash text NOT NULL UNIQUE,
    agents jsonb NOT NULL DEFAULT '[]'::jsonb,
    policy jsonb NOT NULL DEFAULT '{}'::jsonb,
    state text NOT NULL DEFAULT 'paired'
      CHECK (state IN ('paired','online','offline','revoked')),
    last_seen_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    UNIQUE (id, user_id)
);
CREATE INDEX devices_user_idx ON bridge.devices(user_id, created_at DESC);

-- 一次性配对码：手机生成，桌面兑换。只存摘要，超时或已用即失效，连续错误次数超限后作废。
CREATE TABLE bridge.pair_codes (
    code_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.users(id),
    device_name text NOT NULL DEFAULT '',
    attempts integer NOT NULL DEFAULT 0,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX pair_codes_user_idx ON bridge.pair_codes(user_id, expires_at);

-- 一次桌面执行。状态机：queued → assigned →（awaiting_approval）→ running
-- →（awaiting_input）→ succeeded | failed | cancelled | expired，终态不可回退。
CREATE TABLE bridge.task_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    device_id uuid NOT NULL REFERENCES bridge.devices(id),
    agent text NOT NULL,
    title text NOT NULL,
    prompt text NOT NULL,
    origin text NOT NULL DEFAULT 'manual'
      CHECK (origin IN ('manual','todo','agent')),
    origin_ref uuid,
    workdir text NOT NULL DEFAULT '',
    permission_mode text NOT NULL DEFAULT 'auto'
      CHECK (permission_mode IN ('auto','ask')),
    model_role text,
    state text NOT NULL DEFAULT 'queued'
      CHECK (state IN ('queued','assigned','awaiting_approval','running',
                       'awaiting_input','succeeded','failed','cancelled','expired')),
    seq bigint NOT NULL DEFAULT 0,
    attempt integer NOT NULL DEFAULT 1,
    lease_expires_at timestamptz,
    cancel_requested_at timestamptz,
    idempotency_key text,
    session_ref text NOT NULL DEFAULT '',
    result_summary text NOT NULL DEFAULT '',
    exit_code integer,
    error_code text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    assigned_at timestamptz,
    started_at timestamptz,
    finished_at timestamptz,
    UNIQUE (id, user_id),
    UNIQUE (user_id, idempotency_key)
);
-- 设备接单：只扫自己的 queued；手机端按用户倒序分页。
CREATE INDEX task_runs_claim_idx ON bridge.task_runs(device_id, created_at) WHERE state = 'queued';
CREATE INDEX task_runs_user_idx ON bridge.task_runs(user_id, created_at DESC);
-- 租约与取消收敛由服务端扫描，需要快速找到未终态任务。
CREATE INDEX task_runs_active_idx ON bridge.task_runs(device_id, lease_expires_at)
  WHERE state IN ('queued','assigned','awaiting_approval','running','awaiting_input');

-- 事件流是手机端进度与跨设备回放的唯一来源：(task_id, seq) 唯一保证重传幂等。
-- id 作为手机端游标，不依赖设备本机时钟。
-- seq 由桌面分配；服务端自己写的事件（如 answer 回显）没有设备序号，留空。
CREATE TABLE bridge.task_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id uuid NOT NULL,
    user_id uuid NOT NULL,
    seq bigint,
    kind text NOT NULL
      CHECK (kind IN ('state','message','reasoning_summary','tool_call','tool_output',
                      'file_change','usage','artifact','question','answer','error','log')),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (task_id, user_id) REFERENCES bridge.task_runs(id, user_id) ON DELETE CASCADE,
    UNIQUE (task_id, seq)
);
CREATE INDEX task_events_cursor_idx ON bridge.task_events(task_id, id);

-- 产物索引：小文本内联（diff、结论、清单），大文件后续走 media.assets，只放引用与摘要。
CREATE TABLE bridge.task_artifacts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid NOT NULL,
    user_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('diff','file','log','report','patch')),
    name text NOT NULL DEFAULT '',
    path text NOT NULL DEFAULT '',
    mime text NOT NULL DEFAULT 'text/plain',
    size bigint NOT NULL DEFAULT 0,
    sha256 text NOT NULL DEFAULT '',
    text text NOT NULL DEFAULT '',
    truncated boolean NOT NULL DEFAULT false,
    asset_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (task_id, user_id) REFERENCES bridge.task_runs(id, user_id) ON DELETE CASCADE
);
CREATE INDEX task_artifacts_task_idx ON bridge.task_artifacts(task_id, created_at);

-- 与业务模块的关联只存 id，不建跨模块外键；是否写回应由用户确认。
CREATE TABLE bridge.task_links (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid NOT NULL,
    user_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('todo','event','suggestion')),
    ref_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (task_id, user_id) REFERENCES bridge.task_runs(id, user_id) ON DELETE CASCADE,
    UNIQUE (task_id, kind, ref_id)
);
CREATE INDEX task_links_ref_idx ON bridge.task_links(user_id, kind, ref_id);
