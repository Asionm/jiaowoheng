ALTER TABLE agent.messages ADD COLUMN sequence bigint GENERATED ALWAYS AS IDENTITY;
ALTER TABLE agent.messages ADD COLUMN request_id uuid;
ALTER TABLE agent.messages ADD COLUMN parent_message_id uuid REFERENCES agent.messages(id);
CREATE UNIQUE INDEX messages_request_idx ON agent.messages(user_id, request_id)
    WHERE request_id IS NOT NULL;
CREATE UNIQUE INDEX messages_reply_idx ON agent.messages(parent_message_id)
    WHERE parent_message_id IS NOT NULL;
