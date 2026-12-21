"""Register the 13 application tables; importing models never issues SQL."""

from backend.models.identity import Address, User, UserProfile
from backend.models.catalogue import Dish, Restaurant
from backend.models.cart import Cart, CartItem, OrderConfirmation
from backend.models.orders import Order, OrderItem, OrderStatusHistory
from backend.models.chat import Conversation, Message

__all__ = [
    "User", "UserProfile", "Address", "Restaurant", "Dish", "Cart", "CartItem",
    "OrderConfirmation", "Order", "OrderItem", "OrderStatusHistory", "Conversation", "Message",
]
