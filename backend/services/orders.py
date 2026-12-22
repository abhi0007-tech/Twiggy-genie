from collections.abc import Callable
from datetime import datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.models import Order, OrderStatusHistory
from backend.schemas.orders import OrderHistoryRead, OrderRead, OrderRequest, OrdersRead
from backend.services.catalogue import CatalogueError
from backend.simulator.orders import TIMELINE, due_transitions, estimated_delivery_at, utc_now


class OrderError(CatalogueError):
    pass


class OrderService:
    """Caller owns commit/rollback. Identity comes exclusively from the bearer token."""

    def __init__(self, session: Session, token: str, settings: Settings,
                 *, clock: Callable[[], datetime] | None = None):
        self.session = session
        self.user = resolve_current_user(token, session, settings)
        self.clock = clock or utc_now

    def _owned_order(self, request: OrderRequest | dict) -> Order:
        try:
            request = OrderRequest.model_validate(request)
        except ValidationError:
            raise OrderError("INVALID_ARGUMENTS", "Supply a valid order ID only.", 422) from None
        order = self.session.scalar(select(Order).where(
            Order.id == request.order_id, Order.user_id == self.user.id,
        ).with_for_update().execution_options(populate_existing=True))
        if order is None:
            raise OrderError("ORDER_NOT_FOUND", "Order not found.", 404)
        return order

    def _history(self, order: Order) -> list[OrderStatusHistory]:
        rows = self.session.scalars(select(OrderStatusHistory).where(
            OrderStatusHistory.order_id == order.id,
        )).all()
        rank = {status: index for index, (_, status) in enumerate(TIMELINE)}
        rank["CANCELLED"] = len(rank)
        return sorted(rows, key=lambda row: (row.created_at, rank[row.status], row.id))

    def _advance(self, order: Order, now: datetime) -> None:
        # Every writer holds this order's row lock until the caller commits.
        # Catch up all missed steps, timestamped by placement, not read time.
        if order.status == "CANCELLED":
            return
        history = self._history(order)
        recorded = {entry.status for entry in history}
        due = due_transitions(order.created_at, now)
        # Never move backwards, including if the wall clock is corrected.
        rank = {status: index for index, (_, status) in enumerate(TIMELINE)}
        target = max([order.status, *(status for status, _ in due)], key=rank.__getitem__)
        for seconds, status in TIMELINE:
            if rank[status] > rank[target]:
                break
            if status not in recorded:
                self.session.add(OrderStatusHistory(order_id=order.id, status=status,
                    created_at=order.created_at + timedelta(seconds=seconds)))
        if order.status != target:
            order.status = target
        self.session.flush()

    def _read(self, order: Order) -> OrderRead:
        return OrderRead(order_id=order.id, restaurant_id=order.restaurant_id,
            restaurant_name=order.restaurant_name, placed_at=order.created_at,
            total=order.total_amount, status=order.status,
            estimated_delivery_at=estimated_delivery_at(order.created_at),
            history=[OrderHistoryRead(id=row.id, status=row.status, created_at=row.created_at)
                     for row in self._history(order)])

    def track_order(self, request: OrderRequest | dict) -> OrderRead:
        with self.session.begin_nested():
            order = self._owned_order(request)
            self._advance(order, self.clock())
            return self._read(order)

    def cancel_order(self, request: OrderRequest | dict) -> OrderRead:
        """Application callers must obtain trusted user approval before invoking."""
        with self.session.begin_nested():
            order = self._owned_order(request)
            if order.status == "CANCELLED":
                return self._read(order)
            now = self.clock()
            self._advance(order, now)
            if order.status not in {"PLACED", "ACCEPTED"}:
                # The savepoint also undoes catch-up writes on rejection.
                raise OrderError("ORDER_NOT_CANCELLABLE", "Only PLACED or ACCEPTED orders can be cancelled.", 409)
            order.status = "CANCELLED"
            self.session.add(OrderStatusHistory(order_id=order.id, status="CANCELLED",
                created_at=max(now, *(entry.created_at for entry in self._history(order)))))
            self.session.flush()
            return self._read(order)

    def list_orders(self) -> OrdersRead:
        with self.session.begin_nested():
            orders = self.session.scalars(select(Order).where(Order.user_id == self.user.id)
                .order_by(Order.created_at.desc(), Order.id.desc()).with_for_update()
                .execution_options(populate_existing=True)).all()
            now = self.clock()
            for order in orders:
                self._advance(order, now)
            return OrdersRead(orders=[self._read(order) for order in orders])
