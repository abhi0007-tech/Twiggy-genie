"""REST group-order routes: thin wrappers over GroupService.

Every rule (one open group per user, effective diet and allergens, one restaurant,
quantities, host-only actions, expiry) lives in GroupService. Its fixed-code
rejections reach the client through the app's CatalogueError handler as
{"detail": {"code", "message"}}. There is no MCP tool for groups, and the chat
agent never uses them.
"""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy.orm import Session

from backend.api.profile import no_query_parameters
from backend.auth import get_auth_settings, require_bearer_token
from backend.config import Settings
from backend.database import get_db
from backend.schemas.groups import GroupQuantityBody, GroupRead, JoinGroupBody, MoveToCartRead
from backend.services.groups import GroupError, GroupService


router = APIRouter(prefix="/api/groups", tags=["groups"], dependencies=[Depends(no_query_parameters)])
DishId = Annotated[str, Path(min_length=1, max_length=32)]


def group_service(token: str = Depends(require_bearer_token), settings: Settings = Depends(get_auth_settings),
                  session: Session = Depends(get_db)) -> GroupService:
    # The token is the only identity; GroupService resolves the user from it.
    return GroupService(session, token, settings)


def committed(service: GroupService, result):
    service.session.commit()
    return result


@router.post("", response_model=GroupRead, status_code=201)
def create_group(service: GroupService = Depends(group_service)) -> GroupRead:
    return committed(service, service.create())


@router.post("/join", response_model=GroupRead)
def join_group(body: JoinGroupBody, service: GroupService = Depends(group_service)) -> GroupRead:
    return committed(service, service.join(body.code))


@router.get("/current", response_model=GroupRead | None)
def current_group(service: GroupService = Depends(group_service)) -> GroupRead | None:
    """The caller's open group, or JSON null when there is none (not an error)."""
    try:
        return service.current()
    except GroupError as error:
        if error.code == "GROUP_NOT_FOUND":
            return None
        raise


@router.get("/{group_id}", response_model=GroupRead)
def get_group(group_id: UUID, service: GroupService = Depends(group_service)) -> GroupRead:
    return service.get(group_id)


@router.put("/{group_id}/items/{dish_id}", response_model=GroupRead)
def set_group_item(group_id: UUID, dish_id: DishId, body: GroupQuantityBody,
                   service: GroupService = Depends(group_service)) -> GroupRead:
    return committed(service, service.set_item(group_id, dish_id, body.quantity))


@router.post("/{group_id}/leave", status_code=204)
def leave_group(group_id: UUID, service: GroupService = Depends(group_service)) -> Response:
    committed(service, service.leave(group_id))
    return Response(status_code=204)


@router.post("/{group_id}/close", response_model=GroupRead)
def close_group(group_id: UUID, service: GroupService = Depends(group_service)) -> GroupRead:
    return committed(service, service.close(group_id))


@router.post("/{group_id}/move-to-cart", response_model=MoveToCartRead)
def move_group_to_cart(group_id: UUID, service: GroupService = Depends(group_service)) -> MoveToCartRead:
    return committed(service, service.move_to_cart(group_id))
