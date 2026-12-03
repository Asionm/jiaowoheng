"""Deterministic hybrid ranking. Inputs are derived from authorized records."""

from math import sqrt


def cosine_similarity(left: dict[str, float], right: dict[str, float]) -> float:
    norm = sqrt(sum(v * v for v in left.values()) * sum(v * v for v in right.values()))
    return sum(value * right.get(key, 0) for key, value in left.items()) / norm if norm else 0.0


def rank_score(
    content: float, neighbors: float, helpful: int, ratings: int, duration: int, available: int
) -> tuple[float, dict[str, float]]:
    quality = (helpful + 1) / (ratings + 2)
    fit = min(duration, available) / max(duration, available)
    scores = {"content": content, "neighbors": neighbors, "quality": quality, "time": fit}
    total = 0.35 * content + 0.25 * neighbors + 0.25 * quality + 0.15 * fit
    return round(total, 6), scores
