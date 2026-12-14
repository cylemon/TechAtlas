from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import ValidationError as PydanticValidationError

from app.api.deps import (
    GraphCompletionServiceDep,
    GraphEditServiceDep,
    GraphSearchServiceDep,
    GraphServiceDep,
)
from app.capabilities.graph_edits import (
    GraphEntityEditInput,
    GraphRelationEditInput,
)
from app.errors import ValidationError
from app.schemas.common import ApiEnvelope
from app.schemas.graph import (
    EntityDetailOut,
    GraphEditOut,
    GraphEntityPatch,
    GraphOut,
    GraphPositionsInput,
    GraphPositionsOut,
    GraphRelationPatch,
    GraphRelinkInput,
    GraphRelinkOut,
    GraphSearchOut,
    GraphStatus,
    RelationDetailOut,
)

router = APIRouter(tags=["graph"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


def _invalid_edit_message(error: PydanticValidationError) -> str:
    first = error.errors()[0] if error.errors() else {}
    message = str(first.get("msg") or "属性格式不正确。")
    if message.startswith("Value error, "):
        message = message.removeprefix("Value error, ")
    return message


@router.get("/graph", response_model=ApiEnvelope[GraphOut])
async def get_graph(
    service: GraphServiceDep,
    domain_id: str | None = None,
    include_inferred: bool = True,
    include_superseded: bool = False,
    status: GraphStatus = "VERIFIED",
    entity_type: str | None = None,
    relation_type: str | None = None,
    evidence_source_id: str | None = None,
):
    return _ok(
        await service.get_graph(
            domain_id=domain_id,
            include_inferred=include_inferred,
            include_superseded=include_superseded,
            status=status,
            entity_type=entity_type,
            relation_type=relation_type,
            evidence_source_id=evidence_source_id,
        )
    )


@router.get(
    "/graph/positions",
    response_model=ApiEnvelope[GraphPositionsOut],
)
async def get_graph_positions(
    service: GraphServiceDep,
    domain_id: str = Query(..., min_length=1),
):
    return _ok(await service.get_positions(domain_id))


@router.put(
    "/graph/positions",
    response_model=ApiEnvelope[GraphPositionsOut],
)
async def save_graph_positions(
    payload: GraphPositionsInput,
    service: GraphServiceDep,
):
    return _ok(
        await service.save_positions(
            payload.domain_id,
            {
                entity_id: position.model_dump()
                for entity_id, position in payload.positions.items()
            },
        )
    )


@router.post(
    "/graph/relink",
    response_model=ApiEnvelope[GraphRelinkOut],
)
async def relink_graph(
    payload: GraphRelinkInput,
    service: GraphCompletionServiceDep,
):
    return _ok(
        await service.enqueue_relink(
            payload.domain_id,
            entity_ids=payload.entity_ids,
        )
    )


@router.get(
    "/graph/search",
    response_model=ApiEnvelope[GraphSearchOut],
)
async def search_graph(
    service: GraphSearchServiceDep,
    q: str = Query(..., min_length=1, max_length=500),
    domain_id: str | None = None,
    top_k: int = Query(8, ge=1, le=20),
):
    return _ok(
        await service.search(
            query=q,
            domain_id=domain_id or None,
            top_k=top_k,
        )
    )


@router.patch(
    "/entities/{entity_id}",
    response_model=ApiEnvelope[GraphEditOut],
)
async def patch_entity(
    entity_id: str,
    payload: GraphEntityPatch,
    service: GraphEditServiceDep,
):
    try:
        edit = GraphEntityEditInput(
            entity_id=entity_id,
            **payload.model_dump(
                exclude={"expected_updated_at"},
                exclude_unset=True,
            ),
        )
    except PydanticValidationError as exc:
        raise ValidationError(
            _invalid_edit_message(exc)
        ) from exc
    return _ok(
        await service.update_entity(
            entity_id,
            edit,
            expected_updated_at=payload.expected_updated_at,
        )
    )


@router.patch(
    "/relations/{relation_id}",
    response_model=ApiEnvelope[GraphEditOut],
)
async def patch_relation(
    relation_id: str,
    payload: GraphRelationPatch,
    service: GraphEditServiceDep,
):
    try:
        edit = GraphRelationEditInput(
            relation_id=relation_id,
            **payload.model_dump(
                exclude={"expected_updated_at"},
                exclude_unset=True,
            ),
        )
    except PydanticValidationError as exc:
        raise ValidationError(
            _invalid_edit_message(exc)
        ) from exc
    return _ok(
        await service.update_relation(
            relation_id,
            edit,
            expected_updated_at=payload.expected_updated_at,
        )
    )


@router.get(
    "/entities/{entity_id}/detail",
    response_model=ApiEnvelope[EntityDetailOut],
)
async def get_entity_detail(
    entity_id: str,
    service: GraphServiceDep,
):
    return _ok(await service.get_entity_detail(entity_id))


@router.get(
    "/relations/{relation_id}/detail",
    response_model=ApiEnvelope[RelationDetailOut],
)
async def get_relation_detail(
    relation_id: str,
    service: GraphServiceDep,
):
    return _ok(await service.get_relation_detail(relation_id))
