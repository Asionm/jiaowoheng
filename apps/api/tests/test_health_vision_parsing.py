import pytest

from app.modules.health.infrastructure.vision import (
    VisionUnavailable,
    _extract_json,
    _parse_items,
)


def test_parses_json_embedded_in_prose():
    payload = _extract_json(
        '好的，识别结果如下：\n{"items": ["米饭", " 炒青菜 "], '
        '"energy_min_kcal": 600, "energy_max_kcal": 400}'
    )
    items, minimum, maximum = _parse_items(payload)
    assert items == ["米饭", "炒青菜"]
    assert (minimum, maximum) == (400.0, 600.0)


def test_cleans_and_caps_items_without_energy():
    cleaned, no_min, no_max = _parse_items({"items": [123, "", "x" * 300]})
    assert cleaned == ["x" * 100]
    assert no_min is None and no_max is None


def test_rejects_responses_without_a_json_object():
    with pytest.raises(VisionUnavailable):
        _extract_json("模型没有输出 JSON")
    with pytest.raises(VisionUnavailable):
        _extract_json('[1, 2, 3]{"trailing"')
