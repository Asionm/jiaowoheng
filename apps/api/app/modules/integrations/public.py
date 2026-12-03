"""外部集成公开接口。跨模块调用只能从这里导入。"""

from app.modules.integrations.application.service import context_signals, portrait_signals

__all__ = ["context_signals", "portrait_signals"]
