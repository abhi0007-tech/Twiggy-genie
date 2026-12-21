from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.database import get_db
from backend.locations import get_city_default_coordinates
from backend.models import Address, User, UserProfile
from backend.schemas.profile import AddressRead, AddressWrite, ProfileRead, ProfileWrite


def no_query_parameters(request: Request) -> None:
    # These APIs have no query arguments, including no caller-selected user ID.
    if request.query_params:
        raise HTTPException(status_code=422, detail="These endpoints do not accept query parameters.")


router = APIRouter(prefix="/api", dependencies=[Depends(no_query_parameters)])


@router.get("/profile", response_model=ProfileRead, tags=["profile"])
def get_profile(user: User = Depends(get_current_user), session: Session = Depends(get_db)) -> ProfileRead:
    profile = session.get(UserProfile, user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found. Save it with PUT /api/profile.")
    return ProfileRead.model_validate(profile)


@router.put("/profile", response_model=ProfileRead, tags=["profile"])
def put_profile(
    data: ProfileWrite,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ProfileRead:
    values = data.model_dump()
    statement = insert(UserProfile).values(user_id=user.id, **values)
    statement = statement.on_conflict_do_update(
        index_elements=[UserProfile.user_id],
        set_={**{name: statement.excluded[name] for name in values}, "updated_at": func.now()},
    ).returning(UserProfile)
    profile = session.scalars(statement, execution_options={"populate_existing": True}).one()
    response = ProfileRead.model_validate(profile)
    session.commit()
    return response


def address_values(data: AddressWrite, session: Session) -> dict:
    values = data.model_dump()
    if data.lat is None or data.lng is None:
        defaults = get_city_default_coordinates(session).get(data.city)
        if defaults is None:
            raise HTTPException(status_code=503, detail="City coordinates unavailable. Import the catalogue or provide coordinates.")
        # Match the existing Numeric(9, 6) storage precision; preserve supplied zeroes.
        for name, value in zip(("lat", "lng"), defaults):
            if values[name] is None:
                values[name] = value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return values


def owned_address(address_id: UUID, user: User, session: Session) -> Address:
    address = session.scalar(select(Address).where(Address.id == address_id, Address.user_id == user.id))
    if address is None:
        raise HTTPException(status_code=404, detail="Address not found.")
    return address


@router.get("/addresses", response_model=list[AddressRead], tags=["addresses"])
def list_addresses(user: User = Depends(get_current_user), session: Session = Depends(get_db)) -> list[AddressRead]:
    addresses = session.scalars(select(Address).where(Address.user_id == user.id).order_by(Address.created_at, Address.id))
    return [AddressRead.model_validate(address) for address in addresses]


@router.post("/addresses", status_code=201, response_model=AddressRead, tags=["addresses"])
def add_address(
    data: AddressWrite,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AddressRead:
    address = Address(user_id=user.id, **address_values(data, session))
    session.add(address)
    session.flush()
    session.refresh(address)
    response = AddressRead.model_validate(address)
    session.commit()
    return response


@router.put("/addresses/{address_id}", response_model=AddressRead, tags=["addresses"])
def update_address(
    address_id: UUID,
    data: AddressWrite,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AddressRead:
    address = owned_address(address_id, user, session)
    for name, value in address_values(data, session).items():
        setattr(address, name, value)
    session.flush()
    session.refresh(address)
    response = AddressRead.model_validate(address)
    session.commit()
    return response


@router.delete("/addresses/{address_id}", status_code=204, tags=["addresses"])
def delete_address(
    address_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    address = owned_address(address_id, user, session)
    try:
        session.delete(address)
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Address is referenced and cannot be deleted.") from None
    return Response(status_code=204)
