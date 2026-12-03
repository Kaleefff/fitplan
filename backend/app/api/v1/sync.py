"""Offline sync: POST /sync/push and GET /sync/pull (B-27; NFR-OFF, api-rules.md "Sync").

The request model checks only the envelope (1-200 items, a known `entity`, uuids and
times); each item's `data` is kept as sent (`SkipValidation`, the schema stays the Input
schema of the entity) and parsed here with the online body model, so invalid data is a
`rejected` result of that item, with fields relative to it (`data.rpe_rating`), not a 422
for the whole request.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field, SkipValidation, ValidationError

from app.api.deps import CurrentUser, get_current_user, get_sync_service, get_user_repository
from app.api.v1.body_metrics import BodyMetricsBody, BodyMetricsOut
from app.api.v1.nutrition_logs import NutritionLogBody, NutritionLogOut
from app.api.v1.workouts import WorkoutBody, WorkoutOut
from app.core.errors import VALIDATION_ERROR_RESPONSE, AppError, Error, ErrorCode
from app.db.repositories.nutrition_logs import NutritionLogView
from app.services.auth import UserRepository
from app.services.body_metrics import MetricsView
from app.services.sync import (
    PushItem,
    PushResult,
    ServerCopy,
    SyncService,
    Tombstone,
    item_error,
)
from app.services.workouts import WorkoutView

router = APIRouter(prefix="/sync", tags=["sync"])

PUSH_MAX_ITEMS = 200
PULL_LIMIT_MAX = 100

# ---------------------------------------------------------------- push request


class _PushItemBase(BaseModel):
    client_uuid: uuid.UUID = Field(description="The entity's own client_uuid")
    deleted: bool = False
    base_updated_at: AwareDatetime | None = Field(
        default=None,
        description="Null for a create; the row's updated_at for a delete or an edit",
    )


class WorkoutPushItemBody(_PushItemBase):
    entity: Literal["workout"]
    data: SkipValidation[WorkoutBody | None] = None


class NutritionLogPushItemBody(_PushItemBase):
    entity: Literal["nutrition_log"]
    data: SkipValidation[NutritionLogBody | None] = None


class BodyMetricsPushItemBody(_PushItemBase):
    entity: Literal["body_metrics"]
    data: SkipValidation[BodyMetricsBody | None] = None


PushItemBody = Annotated[
    WorkoutPushItemBody | NutritionLogPushItemBody | BodyMetricsPushItemBody,
    Field(discriminator="entity"),
]


class SyncPushBody(BaseModel):
    changes: Annotated[list[PushItemBody], Field(min_length=1, max_length=PUSH_MAX_ITEMS)]


BODIES: dict[str, type[WorkoutBody | NutritionLogBody | BodyMetricsBody]] = {
    "workout": WorkoutBody,
    "nutrition_log": NutritionLogBody,
    "body_metrics": BodyMetricsBody,
}


def _validation_error(exc: ValidationError) -> AppError:
    """The online 422 body of the entity's endpoint, fields under `data`."""
    details = [
        {
            "field": ".".join(str(part) for part in ("data", *err["loc"])),
            "code": err["type"],
            "message": err["msg"],
        }
        for err in exc.errors()
    ]
    return AppError(422, ErrorCode.VALIDATION_ERROR, "Request validation failed", details)


def _push_item(item: WorkoutPushItemBody | NutritionLogPushItemBody | BodyMetricsPushItemBody):
    """The service's item: `data` parsed as the online endpoint parses it; a shape error
    is `malformed` (questions.md [B-27] item-shape), a data error `invalid` (outcome (g))."""
    head: dict[str, Any] = {
        "entity": item.entity,
        "client_uuid": item.client_uuid,
        "deleted": item.deleted,
        "base_updated_at": item.base_updated_at,
        "data": None,
    }
    raw = item.data
    if item.deleted:
        if raw is not None:
            error = item_error("data", "not_allowed", "A delete carries no data")
            return PushItem(**head, malformed=error)
        return PushItem(**head)
    if raw is None:
        return PushItem(**head, malformed=item_error("data", "missing", "Field required"))
    try:
        body = BODIES[item.entity].model_validate(raw)
    except ValidationError as exc:
        return PushItem(**head, invalid=_validation_error(exc))
    if body.client_uuid not in (None, item.client_uuid):
        error = item_error("data.client_uuid", "mismatch", "Not the item's client_uuid")
        return PushItem(**head, malformed=error)
    return PushItem(**{**head, "data": body.to_input()})


# ---------------------------------------------------------------- push response


class SyncTombstoneOut(BaseModel):
    deleted_at: datetime
    data: None


class SyncPushResultOut(BaseModel):
    client_uuid: uuid.UUID
    status: Literal["applied", "unchanged", "conflict", "rejected"]
    updated_at: datetime | None
    server_copy: WorkoutOut | NutritionLogOut | BodyMetricsOut | SyncTombstoneOut | None
    error: Error | None

    @classmethod
    def of(cls, result: PushResult) -> "SyncPushResultOut":
        error = result.error
        return cls(
            client_uuid=result.client_uuid,
            status=result.status.value,
            updated_at=result.updated_at,
            server_copy=None if result.server_copy is None else _copy(result.server_copy),
            error=None
            if error is None
            else Error(code=error.code, message=error.message, details=error.details),
        )


def _view(view: WorkoutView | NutritionLogView | MetricsView):
    if isinstance(view, WorkoutView):
        return WorkoutOut.of(view)
    if isinstance(view, NutritionLogView):
        return NutritionLogOut.of(view)
    return BodyMetricsOut.of(view)


def _copy(copy: ServerCopy):
    if isinstance(copy, Tombstone):
        return SyncTombstoneOut(deleted_at=copy.deleted_at, data=None)
    return _view(copy)


class SyncPushOut(BaseModel):
    results: list[SyncPushResultOut]


# ---------------------------------------------------------------- pull response


class _ChangeBase(BaseModel):
    client_uuid: uuid.UUID
    updated_at: datetime
    deleted_at: datetime | None = Field(description="Set for a tombstone, whose data is null")


class WorkoutChangeOut(_ChangeBase):
    entity: Literal["workout"]
    data: WorkoutOut | None


class NutritionLogChangeOut(_ChangeBase):
    entity: Literal["nutrition_log"]
    data: NutritionLogOut | None


class BodyMetricsChangeOut(_ChangeBase):
    entity: Literal["body_metrics"]
    data: BodyMetricsOut | None


ChangeOut = Annotated[
    WorkoutChangeOut | NutritionLogChangeOut | BodyMetricsChangeOut,
    Field(discriminator="entity"),
]
CHANGES = {
    "workout": WorkoutChangeOut,
    "nutrition_log": NutritionLogChangeOut,
    "body_metrics": BodyMetricsChangeOut,
}


class SyncPullOut(BaseModel):
    changes: list[ChangeOut]
    next_cursor: str = Field(description="Opaque; send it with the next pull")
    has_more: bool


# ---------------------------------------------------------------- routes


def _error(description: str) -> dict:
    return {"model": Error, "description": description}


User = Annotated[CurrentUser, Depends(get_current_user)]
Service = Annotated[SyncService, Depends(get_sync_service)]
Users = Annotated[UserRepository, Depends(get_user_repository)]
UNAUTHORIZED = _error("Missing, expired or invalid token")


@router.post(
    "/push",
    operation_id="syncPush",
    summary="Push offline changes (NFR-OFF)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def sync_push(body: SyncPushBody, user: User, service: Service, users: Users) -> SyncPushOut:
    """One result per item, in request order; each item in its own transaction."""
    account = await users.get_by_id(user.id)
    if account is None:  # deleted while the access token is still valid
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Unknown user")
    items = [_push_item(item) for item in body.changes]
    results = await service.push(user.id, items, account.timezone, datetime.now(UTC))
    return SyncPushOut(results=[SyncPushResultOut.of(r) for r in results])


@router.get(
    "/pull",
    operation_id="syncPull",
    summary="Pull server changes since a cursor (NFR-OFF)",
    responses={**VALIDATION_ERROR_RESPONSE, 401: UNAUTHORIZED},
)
async def sync_pull(
    user: User,
    service: Service,
    cursor: Annotated[
        str | None, Query(description="Opaque next_cursor of the previous pull")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=PULL_LIMIT_MAX)] = PULL_LIMIT_MAX,
) -> SyncPullOut:
    page = await service.pull(user.id, cursor, limit)
    return SyncPullOut(
        changes=[
            CHANGES[c.entity](
                entity=c.entity,
                client_uuid=c.client_uuid,
                updated_at=c.updated_at,
                deleted_at=c.deleted_at,
                data=None if c.data is None else _view(c.data),
            )
            for c in page.changes
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )
