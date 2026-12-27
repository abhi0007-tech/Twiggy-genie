from collections.abc import Callable
from datetime import datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.models import Order, OrderItem, OrderStatusHistory
from backend.schemas.orders import (OrderAddressRead, OrderDetailRead, OrderHistoryRead, OrderLineRead, OrderRead,
                                    OrderRequest, OrdersRead, OrderStatusRead)
from backend.services.catalogue import CatalogueError
from backend.simulator.orders import (TERMINAL_STATUSES, TIMELINE, due_transitions, estimated_delivery_at,
                                     next_status_at, utc_now)


# Cancel is allowed until the order leaves the restaurant (PREPARING ends at 90 s).
CANCELLABLE = frozenset({"PLACED", "ACCEPTED", "PREPARING"})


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
            if order.status not in CANCELLABLE:
                # The savepoint also undoes catch-up writes on rejection.
                raise OrderError("ORDER_NOT_CANCELLABLE", "Only PLACED, ACCEPTED or PREPARING orders can be cancelled.", 409)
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

    # The signed-in user's own views (REST). Same ownership, catch-up and cancel rules.

    def _detail(self, order: Order) -> OrderDetailRead:
        lines = self.session.scalars(select(OrderItem).where(OrderItem.order_id == order.id)
                                     .order_by(OrderItem.dish_id_snapshot, OrderItem.id)).all()
        address = order.address_snapshot or {}
        return OrderDetailRead(
            id=order.id, status=order.status, restaurant_name=order.restaurant_name,
            items=[OrderLineRead(dish_id=line.dish_id_snapshot, name=line.dish_name, quantity=line.quantity,
                                 line_total=line.unit_price * line.quantity) for line in lines],
            total=order.total_amount,
            address=OrderAddressRead(**{key: address.get(key) for key in ("label", "address_line", "city")}),
            placed_at=order.created_at, estimated_delivery_at=estimated_delivery_at(order.created_at),
            next_status_at=next_status_at(order.created_at, order.status),
            status_history=[OrderStatusRead(status=row.status, created_at=row.created_at)
                            for row in self._history(order)])

    def order_detail(self, request: OrderRequest | dict) -> OrderDetailRead:
        with self.session.begin_nested():
            order = self._owned_order(request)
            self._advance(order, self.clock())
            return self._detail(order)

    def order_details(self, *, active: bool = False, limit: int = 20) -> list[OrderDetailRead]:
        """Newest first. `active` keeps orders that are neither delivered nor cancelled."""
        with self.session.begin_nested():
            orders = self.session.scalars(select(Order).where(Order.user_id == self.user.id)
                .order_by(Order.created_at.desc(), Order.id.desc()).with_for_update()
                .execution_options(populate_existing=True)).all()
            now = self.clock()
            for order in orders:
                self._advance(order, now)
            if active:
                orders = [order for order in orders if order.status not in TERMINAL_STATUSES]
            return [self._detail(order) for order in orders[:limit]]

    def recent_order_names(self, limit: int = 3) -> list[tuple[str, list[str]]]:
        """This user's newest orders as (restaurant name, dish names), newest first.

        Read only: no row locks and no status catch-up, so reading it changes nothing.
        Names come from the order's own snapshots, never from catalogue free text.
        """
        orders = self.session.execute(select(Order.id, Order.restaurant_name).where(Order.user_id == self.user.id)
                                      .order_by(Order.created_at.desc(), Order.id.desc()).limit(limit)).all()
        if not orders:
            return []
        names: dict = {order_id: [] for order_id, _ in orders}
        for order_id, dish_name in self.session.execute(
                select(OrderItem.order_id, OrderItem.dish_name).where(OrderItem.order_id.in_(names))
                .order_by(OrderItem.dish_id_snapshot, OrderItem.id)):
            names[order_id].append(dish_name)
        return [(restaurant_name, names[order_id]) for order_id, restaurant_name in orders]

    def cancel_order_detail(self, request: OrderRequest | dict) -> OrderDetailRead:
        """The user's own Cancel button: the existing cancel rules, then the full view."""
        self.cancel_order(request)
        return self.order_detail(request)
