from fastapi import HTTPException

from app.modules.identity.domain.consents import CONSENT_SCOPES, ConsentState
from app.modules.identity.infrastructure import repository as repo


def consent_states(conn, user):
    rows = repo.consent_rows(conn, user)
    by_scope = {row["scope"]: row for row in rows}
    return [
        ConsentState(
            scope=scope,
            label=label,
            enabled=bool(by_scope.get(scope, {}).get("enabled", False)),
            version=by_scope.get(scope, {}).get("version", 0),
        )
        for scope, label in CONSENT_SCOPES.items()
    ]


def consent_map(conn, user):
    return {row.scope: row.enabled for row in consent_states(conn, user)}


def change_consent(conn, user, scope, data):
    if scope not in CONSENT_SCOPES:
        raise HTTPException(404, "授权范围不存在")
    repo.lock_consents(conn, user)
    current = next(row for row in consent_states(conn, user) if row.scope == scope)
    if current.version != data.version:
        raise HTTPException(409, "授权已变化，请刷新后重试")
    repo.save_consent(conn, user, scope, data.enabled)
    return consent_states(conn, user)
