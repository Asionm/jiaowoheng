ALTER TABLE agent.messages ADD COLUMN revision_of uuid REFERENCES agent.messages(id) ON DELETE SET NULL;
CREATE INDEX messages_revision_idx ON agent.messages(revision_of) WHERE revision_of IS NOT NULL;
