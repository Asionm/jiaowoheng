"""Composition root for shared ports; contains no business rules."""

from app.modules.agent.public import render_reflection
from app.modules.health import public as health
from app.modules.journal.public import configure_renderer, configure_sources
from app.modules.planning.public import focus_minutes


def configure_services():
    configure_renderer(render_reflection)
    configure_sources(
        health_digest=health.health_digest,
        health_by_day=health.health_by_day,
        focus_minutes=focus_minutes,
    )
