from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg import Connection

from app.core.auth import current_user_id
from app.core.db import connection
from app.modules.agent.application import profiling, recommendations
from app.modules.agent.domain.personalization import (
    AdoptionResult,
    AdoptTemplate,
    PortraitFact,
    PortraitFactInput,
    Recommendation,
    RecommendationFeedback,
)

router = APIRouter(prefix="/agent", tags=["personalization"])
DB = Annotated[Connection, Depends(connection)]
User = Annotated[UUID, Depends(current_user_id)]


@router.get("/portrait", response_model=list[PortraitFact], operation_id="getPortrait")
def portrait(conn: DB, user: User):
    return profiling.portrait(conn, user)


@router.post("/portrait", response_model=PortraitFact, operation_id="addPortraitFact")
def add_fact(data: PortraitFactInput, conn: DB, user: User):
    return profiling.add_fact(conn, user, data)


@router.post("/portrait/rebuild", response_model=list[PortraitFact], operation_id="rebuildPortrait")
def rebuild(conn: DB, user: User):
    return profiling.rebuild_portrait(conn, user)


@router.patch(
    "/portrait/facts/{fact_id}", response_model=PortraitFact, operation_id="updatePortraitFact"
)
def update(fact_id: UUID, data: PortraitFactInput, conn: DB, user: User):
    return profiling.update_fact(conn, user, fact_id, data)


@router.delete("/portrait/facts/{fact_id}", operation_id="deletePortraitFact")
def delete(fact_id: UUID, conn: DB, user: User):
    profiling.delete_fact(conn, user, fact_id)
    return {"ok": True}


@router.get(
    "/recommendations", response_model=list[Recommendation], operation_id="getRecommendations"
)
def discover(conn: DB, user: User, topic: str | None = None, limit: int = Query(3, ge=1, le=30)):
    return recommendations.recommendations(conn, user, topic)[:limit]


@router.get(
    "/recommendations/{template_id}",
    response_model=Recommendation,
    operation_id="getRecommendation",
)
def detail(template_id: UUID, conn: DB, user: User):
    result = recommendations.get_recommendation(conn, user, template_id)
    if result is None:
        raise HTTPException(404, "推荐清单不存在")
    return result


@router.post("/recommendations/{template_id}/feedback", operation_id="feedbackRecommendation")
def feedback(template_id: UUID, data: RecommendationFeedback, conn: DB, user: User):
    recommendations.feedback(conn, user, template_id, data.decision)
    return {"ok": True}


@router.post(
    "/recommendations/{template_id}/adopt",
    response_model=AdoptionResult,
    operation_id="adoptRecommendation",
)
def adopt(template_id: UUID, data: AdoptTemplate, conn: DB, user: User):
    return recommendations.adopt(conn, user, template_id, data)
