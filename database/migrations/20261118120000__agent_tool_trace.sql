-- 每回合工具调用留痕：容器重启、日志滚掉之后，仍要能分清"模型根本没调用工具"
-- 和"调用了但参数被打回"——这两种成因的修法完全不同。
CREATE TABLE agent.tool_calls (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id uuid NOT NULL REFERENCES agent.messages(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES identity.users(id),
    tool text NOT NULL,
    arguments jsonb NOT NULL,
    status text NOT NULL,
    error text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tool_calls_message_idx ON agent.tool_calls(message_id, id);
