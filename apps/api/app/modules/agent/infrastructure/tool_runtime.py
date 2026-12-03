import asyncio
import json
import logging

from fastapi import HTTPException
from psycopg import Error, connect
from psycopg.rows import dict_row

from app.modules.agent.application.tools import TOOLS, invoke
from app.modules.agent.infrastructure import actions as repo


def _record(conn, message_id, user, name, arguments, result):
    """把一次工具调用记在该回合的事务里：状态、参数和被打回的原因。

    记录失败不能连累业务写入，所以用 savepoint 包住；写坏了只留日志。
    """
    status = result.get("status")
    error = None
    if status == "error":
        error = f"{result.get('code')} {result.get('message')}"[:500]
    logging.info(
        "agent_tool_call %s",
        json.dumps(
            {
                "message_id": str(message_id),
                "tool": name,
                "arguments": sorted(arguments),
                "status": status,
                "error": error,
            },
            ensure_ascii=False,
            default=str,
        ),
    )
    try:
        with conn.transaction():
            conn.execute(
                """INSERT INTO agent.tool_calls(message_id,user_id,tool,arguments,status,error)
                VALUES (%s,%s,%s,%s::jsonb,%s,%s)""",
                (
                    message_id,
                    user,
                    name,
                    json.dumps(arguments, ensure_ascii=False, default=str),
                    status,
                    error,
                ),
            )
    except Error:
        logging.exception("agent tool call trace was not persisted")


class ToolRuntime:
    def __init__(self, dsn, user, message_id, cancel=None):
        self.dsn, self.user, self.message_id = dsn, user, message_id
        self.cancel = cancel
        self.proposed = False

    def call(self, name, arguments):
        if self.cancel is not None and self.cancel.is_set():
            return {"status": "cancelled"}
        try:
            with connect(self.dsn, row_factory=dict_row) as conn:
                result = self._invoke(conn, name, arguments)
                if self.cancel is not None and self.cancel.is_set():
                    repo.dismiss_source(conn, self.user, self.message_id)
                    result = {"status": "cancelled"}
                _record(conn, self.message_id, self.user, name, arguments, result)
                return result
        except Error:
            return {
                "status": "error",
                "code": 503,
                "message": "工具数据服务暂时不可用，请重试；未执行业务写入",
            }

    def _invoke(self, conn, name, arguments):
        """工具本体；业务校验失败转成结果，好让调用留痕和提案落在同一个事务里。"""
        try:
            result = invoke(conn, self.user, name, arguments, self.message_id)
            if result.get("status") == "awaiting_confirmation":
                self.proposed = True
            return result
        except HTTPException as exc:
            return {"status": "error", "code": exc.status_code, "message": exc.detail}

    def tools(self, allowed=None):
        from openjiuwen.core.foundation.tool import LocalFunction, ToolCard

        result = []
        for spec in TOOLS.values():
            if allowed is not None and spec.name not in allowed:
                continue

            def wrap(name):
                async def call(**arguments):
                    return await asyncio.to_thread(self.call, name, arguments)

                return call

            result.append(
                LocalFunction(
                    card=ToolCard(
                        id=f"{self.message_id}_{spec.name}",
                        name=spec.name,
                        description=spec.description,
                        input_params=spec.model.model_json_schema(),
                        parallel_safe=False,
                        idempotent=True,
                    ),
                    func=wrap(spec.name),
                )
            )
        return result
