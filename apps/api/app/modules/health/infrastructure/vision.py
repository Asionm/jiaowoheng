"""多模态识图客户端：调用配置的多模态模型层，把餐食照片转成结构化候选。

模型未配置、端点失败或输出不可解析时抛 VisionUnavailable，由服务层如实降级，
绝不编造识别结果。
"""

import json
import re
from typing import Any

import httpx

from app.core.config import ModelTier

VISION_TIMEOUT_SECONDS = 60.0
_MAX_ITEMS = 20
_MAX_ITEM_CHARS = 100

_PROMPT = (
    "你是饮食记录助手。请识别这张照片里的食物，只输出一个 JSON 对象，"
    '格式为 {"items": ["食物名"], "energy_min_kcal": 数字, "energy_max_kcal": 数字}。'
    "items 最多 20 条、每条不超过 20 字；能量为整餐估算区间（千卡），不确定时给宽区间。"
    '看不清或不是食物时输出 {"items": []}。不要输出 JSON 以外的任何文字。'
)


class VisionUnavailable(RuntimeError):
    """多模态模型未配置、调用失败或输出不符合约定。"""


def _parse_items(payload: dict[str, Any]) -> tuple[list[str], float | None, float | None]:
    items: list[str] = []
    for raw in payload.get("items", []):
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if text:
            items.append(text[:_MAX_ITEM_CHARS])
    items = items[:_MAX_ITEMS]

    def _number(key: str) -> float | None:
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        value = float(value)
        return value if 0 <= value <= 10000 else None

    minimum = _number("energy_min_kcal")
    maximum = _number("energy_max_kcal")
    if minimum is not None and maximum is not None and maximum < minimum:
        minimum, maximum = maximum, minimum
    return items, minimum, maximum


def _extract_json(text: str) -> dict[str, Any]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match is None:
        raise VisionUnavailable("model did not return a JSON object")
    try:
        payload = json.loads(match.group(0))
    except ValueError as exc:
        raise VisionUnavailable(f"invalid JSON from model: {exc}") from exc
    if not isinstance(payload, dict):
        raise VisionUnavailable("model JSON is not an object")
    return payload


def analyze_meal_image(tier: ModelTier, mime_type: str, data_base64: str) -> dict[str, Any]:
    """调用多模态模型识别餐食照片；返回 items 与能量区间及所用模型。"""
    data_url = f"data:{mime_type};base64,{data_base64}"
    body = {
        "model": tier.model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
        "temperature": 0.2,
    }
    headers = {"Authorization": f"Bearer {tier.api_key}"}
    try:
        response = httpx.post(
            f"{tier.base_url.rstrip('/')}/chat/completions",
            json=body,
            headers=headers,
            timeout=VISION_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise VisionUnavailable(str(exc)) from exc
    items, minimum, maximum = _parse_items(_extract_json(content))
    if not items:
        raise VisionUnavailable("model could not identify any food in the photo")
    return {
        "items": items,
        "energy_min_kcal": minimum,
        "energy_max_kcal": maximum,
        "model": tier.model,
    }
