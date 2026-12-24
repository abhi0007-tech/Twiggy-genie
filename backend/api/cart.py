"""REST cart routes: thin wrappers over CartService, the same service the MCP cart tools use.

Every rule (quantities, one open restaurant in the address city, diet, allergies,
limits) lives in CartService. Its fixed-code rejections reach the client through
the app's CatalogueError handler as {"detail": {"code", "message"}}. Bodies carry
no limit fields: limits change only through the existing tighten-only paths.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StrictInt
from sqlalchemy.orm import Session

from backend.api.profile import no_query_parameters
from backend.auth import get_auth_settings, require_bearer_token
from backend.config import Settings
from backend.database import get_db
from backend.schemas.cart import CartRead
from backend.services.cart import CartService


router = APIRouter(prefix="/api/cart", tags=["cart"], dependencies=[Depends(no_query_parameters)])


class AddItemBody(BaseModel):
    # Types only; CartService validates the values (for example INVALID_QUANTITY).
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    dish_id: str
    quantity: StrictInt


class QuantityBody(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    quantity: StrictInt


def cart_service(token: str = Depends(require_bearer_token), settings: Settings = Depends(get_auth_settings),
                 session: Session = Depends(get_db)) -> CartService:
    # The token is the only identity; CartService resolves the user from it.
    return CartService(session, token, settings)


def changed(service: CartService, result: CartRead) -> CartRead:
    service.session.commit()
    return result


@router.get("", response_model=CartRead)
def view_cart(service: CartService = Depends(cart_service)) -> CartRead:
    return service.view_cart()


@router.post("/items", response_model=CartRead)
def add_item(body: AddItemBody, service: CartService = Depends(cart_service)) -> CartRead:
    return changed(service, service.add_item(body.model_dump()))


@router.put("/items/{dish_id}", response_model=CartRead)
def update_item(dish_id: str, body: QuantityBody, service: CartService = Depends(cart_service)) -> CartRead:
    return changed(service, service.update_item({"dish_id": dish_id, "quantity": body.quantity}))


@router.delete("/items/{dish_id}", response_model=CartRead)
def remove_item(dish_id: str, service: CartService = Depends(cart_service)) -> CartRead:
    return changed(service, service.remove_item({"dish_id": dish_id}))
