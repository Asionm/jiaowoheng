ALTER TABLE health.checkins ADD COLUMN mood_note varchar(500);
ALTER TABLE agent.suggestions
  ADD COLUMN source_message_id uuid REFERENCES agent.messages(id) ON DELETE SET NULL,
  ADD COLUMN result jsonb,
  ADD COLUMN available_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN shown_at timestamptz;
CREATE INDEX suggestions_user_created_idx ON agent.suggestions(user_id, created_at DESC);
CREATE UNIQUE INDEX suggestions_turn_action_idx ON agent.suggestions(user_id, trigger_key)
  WHERE source_message_id IS NOT NULL;
