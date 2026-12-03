"""知识公开接口。跨模块调用只能从这里导入。"""

from app.modules.knowledge.application.service import (
    AUDIENCE_HINT,
    capability_block,
    grounding_block,
    help_seeking,
    read,
    search,
    stats,
)
from app.modules.knowledge.domain.errors import KnowledgeError
from app.modules.knowledge.domain.models import Predicate

__all__ = [
    "AUDIENCE_HINT",
    "KnowledgeError",
    "Predicate",
    "capability_block",
    "grounding_block",
    "help_seeking",
    "read",
    "search",
    "stats",
]
