-- Explicit opt-in only; never applied by migrations or production startup.
INSERT INTO identity.users(id, display_name)
VALUES ('00000000-0000-4000-8000-000000000001', '交我衡同学')
ON CONFLICT (id) DO NOTHING;

-- Local initial account: jiaowoheng / jiaowoheng. Salted scrypt hash, never plaintext.
-- ON CONFLICT preserves an existing account and never resets its password.
INSERT INTO identity.credentials(user_id, username, password_hash)
VALUES (
    '00000000-0000-4000-8000-000000000001',
    'jiaowoheng',
    'scrypt:131072:8:1:ec057556f867b37918fe43b8739de97c:32d5845d0fa625408643066f2b6e25e3b5a540fc115da03ccdcc258a043b98898247157b5be5a086934af3f2a2203a8d09cfc7efca38bf209ca3e09d4885d1ad'
)
ON CONFLICT DO NOTHING;

-- Repair the known placeholder created by an older PowerShell pipe encoding.
-- Preserve all other existing display names.
UPDATE identity.users SET display_name='交我衡同学'
WHERE id='00000000-0000-4000-8000-000000000001' AND display_name='??????';
