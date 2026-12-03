"""Authorized cohort aggregation, live hybrid ranking and atomic adoption."""

import hashlib
import json
from collections import defaultdict
from statistics import median

from fastapi import HTTPException

from app.modules.agent.application import profiling
from app.modules.agent.domain.personalization import AdoptionResult, Recommendation
from app.modules.agent.domain.ranking import cosine_similarity, rank_score
from app.modules.agent.domain.topics import (
    TOPICS,
    generalize_structure,
    generic_tasks,
    match_topics,
)
from app.modules.agent.infrastructure import personalization as repo
from app.modules.identity import public as identity
from app.modules.planning import public as planning

MIN_CONTRIBUTORS = 10


def ensure_templates(conn):
    return [
        repo.ensure_template(conn, key, value[0], value[1], generic_tasks(key))
        for key, value in TOPICS.items()
    ]


def rebuild_contributions(conn, user, force=True):
    identity.lock_consents(conn, user)
    grants = {row.scope: row for row in identity.consent_states(conn, user)}
    rows = []
    structures = planning.list_structures(conn, user) if grants["portrait:planning"].enabled else []
    fingerprint = hashlib.sha256(
        json.dumps(
            [structures, {k: v.model_dump() for k, v in grants.items()}],
            default=str,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    if not force and repo.refresh_matches(conn, user, "contributions", fingerprint):
        return
    if grants["recommendations:contribute"].enabled and grants["portrait:planning"].enabled:
        templates = {row["topic"]: row for row in ensure_templates(conn)}
        for group in structures:
            active = [t for t in group["tasks"] if t["status"] != "cancelled"]
            text = " ".join([group["title"], *(t["title"] for t in active)])
            for topic in match_topics(text):
                structure = generalize_structure(topic, active)
                if structure:
                    rows.append(
                        {
                            "template_id": templates[topic]["id"],
                            "source_list_id": group["id"],
                            "completed": all(t["status"] == "completed" for t in active),
                            "version": grants["recommendations:contribute"].version,
                            "structure": structure,
                        }
                    )
    repo.replace_contributions(conn, user, rows)
    repo.save_refresh(conn, user, "contributions", fingerprint)


def _authorized_cohort(conn):
    allowed = {}
    for user in identity.service_user_ids(conn):
        grants = {row.scope: row for row in identity.consent_states(conn, user)}
        if grants["recommendations:contribute"].enabled and grants["portrait:planning"].enabled:
            allowed[user] = grants["recommendations:contribute"].version
    groups = {}
    result = []
    for row in repo.contributions(conn):
        user = row["user_id"]
        if allowed.get(user) != row["consent_version"]:
            continue
        if user not in groups:
            groups[user] = {g["id"] for g in planning.list_structures(conn, user)}
        if row["source_list_id"] in groups[user]:
            result.append(row)
    return result, allowed


def recommendations(conn, user, topic=None, include_handled=False):
    templates = ensure_templates(conn)
    grants = identity.consent_map(conn, user)
    personalized = grants["recommendations:personalize"]
    vector = profiling.feature_vector(conn, user) if personalized else {}
    facts = profiling.visible_facts(conn, user) if personalized else []
    available = next(
        (
            int(f["attributes"]["minutes"])
            for f in facts
            if f["category"] == "time" and f["attributes"].get("minutes")
        ),
        30,
    )
    cohort, allowed = _authorized_cohort(conn)
    by_template = defaultdict(list)
    for item in cohort:
        if item["user_id"] != user:
            by_template[item["template_id"]].append(item)
    similarities = (
        sorted(
            [
                (
                    other,
                    cosine_similarity(
                        vector, profiling.feature_vector(conn, other, public_only=True)
                    ),
                )
                for other in allowed
                if other != user
            ],
            key=lambda item: (-item[1], str(item[0])),
        )[:20]
        if vector
        else []
    )
    neighbors = dict(similarities)
    total_similarity = sum(neighbors.values())
    feedback = repo.feedback_rows(conn)
    adoption_signals = {
        (r["user_id"], r["template_id"])
        for r in repo.adoption_rows(conn)
        if r["user_id"] in allowed
    }
    own_feedback = {r["template_id"]: r["decision"] for r in feedback if r["user_id"] == user}
    adopted = {r["template_id"] for r in repo.adoption_rows(conn, user)}
    results = []
    for template in templates:
        tid = template["id"]
        if topic and template["topic"] != topic:
            continue
        if not include_handled and (
            tid in adopted or own_feedback.get(tid) in ("dismissed", "less")
        ):
            continue
        contributors = by_template[tid]
        common = len(contributors) >= MIN_CONTRIBUTORS
        template_tasks = generic_tasks(template["topic"])
        generalized = []
        for index, task in enumerate(template_tasks):
            observations = [
                next((s for s in row["structure"] if s["index"] == index), None)
                for row in contributors
            ]
            observations = [s for s in observations if s is not None]
            if len(observations) >= MIN_CONTRIBUTORS:
                step_count = int(median(s["step_count"] for s in observations))
                generalized.append(
                    {
                        **task,
                        "steps": task["steps"][:step_count],
                        "estimated_minutes": int(median(s["minutes"] for s in observations)),
                    }
                )
        common = common and bool(generalized)
        if common:
            template_tasks = generalized
        ratings = [r for r in feedback if r["template_id"] == tid and r["user_id"] in allowed]
        helpful = sum(r["decision"] == "helpful" for r in ratings)
        neighbor_signal = (
            sum(
                similarity
                for other, similarity in neighbors.items()
                if (other, tid) in adoption_signals
            )
            / total_similarity
            if total_similarity
            else 0
        )
        duration = sum(t["estimated_minutes"] for t in template_tasks)
        score, scores = rank_score(
            cosine_similarity(vector, {template["topic"]: 1}),
            neighbor_signal if common else 0,
            helpful if common else 0,
            len(ratings) if common else 0,
            duration,
            available,
        )
        matched = vector.get(template["topic"], 0) > 0
        reason = (
            f"与你的{TOPICS[template['topic']][0]}兴趣或目标匹配，"
            if matched
            else "可从一个通用的小目标开始，"
        ) + f"预计投入 {duration} 分钟。"
        origins = [identity.data_origin(conn, r["user_id"]) for r in contributors] if common else []
        results.append(
            Recommendation(
                adoption_title=planning.available_list_title(conn, user, template["title"]),
                **{key: template[key] for key in ("id", "topic", "title", "goal")},
                tasks=template_tasks,
                version=1
                + int(
                    hashlib.sha256(
                        json.dumps([template_tasks, common], sort_keys=True).encode()
                    ).hexdigest()[:7],
                    16,
                ),
                estimated_minutes=duration,
                reason=reason,
                score=score,
                scores=scores,
                contributor_count=len(contributors) if common else 0,
                source="community" if common else "builtin",
                data_origin="simulated"
                if origins and all(o == "simulated" for o in origins)
                else "generic",
            )
        )
    return sorted(results, key=lambda item: (-item.score, item.topic))


def get_recommendation(conn, user, template_id):
    return next(
        (r for r in recommendations(conn, user, include_handled=True) if r.id == template_id), None
    )


def feedback(conn, user, template_id, decision):
    if get_recommendation(conn, user, template_id) is None:
        raise HTTPException(404, "推荐清单不存在")
    repo.save_feedback(conn, user, template_id, decision)


def adopt(conn, user, template_id, data):
    identity.lock_consents(conn, user)
    repo.lock_adoption(conn, user)
    payload_hash = hashlib.sha256(
        json.dumps(data.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()
    for previous in repo.adoption_rows(conn, user):
        if previous["request_id"] == data.request_id:
            if previous["template_id"] != template_id or previous["payload_hash"] != payload_hash:
                raise HTTPException(409, "重复请求标识对应了不同清单")
            return AdoptionResult.model_validate(previous["result"])
        if previous["template_id"] == template_id:
            return AdoptionResult.model_validate(previous["result"])
    template = get_recommendation(conn, user, template_id)
    if template is None:
        raise HTTPException(404, "推荐清单不存在")
    if template.version != data.version:
        raise HTTPException(409, "清单已更新，请重新查看")
    result = AdoptionResult(
        **planning.import_list(conn, user, data.title, [t.model_dump() for t in data.tasks]),
        template_id=template_id,
    )
    repo.save_adoption(
        conn, user, template_id, data.request_id, payload_hash, result.model_dump(mode="json")
    )
    return result


def scheduled_personalization(conn, user):
    profiling.rebuild_portrait(conn, user, force=False)
    rebuild_contributions(conn, user, force=False)
