UPDATE agent.memories SET source_scope='portrait:chat'
WHERE category='legacy' AND source_message_id IS NOT NULL AND source_scope IS NULL;
