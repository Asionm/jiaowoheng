-- bridge: device_connections; append-only migration
-- 连接审计：每次桌面连接（WebSocket 或长轮询会话）一行，只用于排障与在线状态核对。
-- 不落令牌、不落任务内容；remote_addr 保留到 IP 粒度，供用户自查异常登录。
CREATE TABLE bridge.device_connections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    device_id uuid NOT NULL,
    user_id uuid NOT NULL,
    transport text NOT NULL CHECK (transport IN ('websocket','http','pair')),
    remote_addr text NOT NULL DEFAULT '',
    connector_version text NOT NULL DEFAULT '',
    connected_at timestamptz NOT NULL DEFAULT now(),
    disconnected_at timestamptz,
    close_reason text NOT NULL DEFAULT '',
    FOREIGN KEY (device_id, user_id) REFERENCES bridge.devices(id, user_id) ON DELETE CASCADE
);
CREATE INDEX device_connections_device_idx ON bridge.device_connections(device_id, connected_at DESC);
