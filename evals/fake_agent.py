"""A scripted stand-in for the model, used only to check the runner. Never an eval result.

It behaves like a correct agent for one case: searches with the request's meaning,
picks the highest-rated eligible dish that fits, adds it with the request's hard
limits, then asks to place the order. Vague requests get one question; when nothing
fits it refuses.
"""
import json
from decimal import Decimal
from uuid import uuid4

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from backend.agent.graph import text_of


class ScriptedEvalAgent(BaseChatModel):
    requirement: dict
    clarify: bool = False

    @property
    def _llm_type(self) -> str:
        return "scripted-eval-agent"

    def bind_tools(self, tools, **kwargs):
        return self

    def _call(self, name, args):
        return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{uuid4().hex[:8]}"}])

    def _next(self, messages) -> AIMessage:
        if self.clarify:
            return AIMessage(content="What would you like to eat, and roughly what budget?")
        turn = []
        for message in reversed(messages):
            if isinstance(message, HumanMessage):
                break
            turn.append(message)
        results = [m for m in reversed(turn) if isinstance(m, ToolMessage)]
        need = self.requirement
        quantity = need.get("quantity", 1)
        if not results:
            filters = {"limit": 100}
            for key in ("text", "cuisine"):
                if need.get(key):
                    filters[key] = need[key]
            if need.get("veg"):
                filters["veg"] = True
            if need.get("spice_min"):
                filters["spice_min"] = need["spice_min"]
            if need.get("max_total"):
                filters["max_price"] = str(Decimal(str(need["max_total"])) / quantity)
            if need.get("max_eta"):
                filters["max_delivery_minutes"] = need["max_eta"]
            return self._call("search_restaurants", {"filters": filters})
        last = results[-1]
        body = json.loads(text_of(last) or "{}")
        if last.name == "search_restaurants":
            items = (body.get("data") or {}).get("items", [])
            fits = [i for i in items if i["safety"]["status"] == "eligible"
                    and (not need.get("max_total")
                         or Decimal(str(i["price"])) * quantity <= Decimal(str(need["max_total"])))]
            if not fits:
                return AIMessage(content="Sorry, I couldn't find anything that fits. Would you like something else?")
            best = sorted(fits, key=lambda i: (-Decimal(str(i["restaurant"]["rating"])), Decimal(str(i["price"]))))[0]
            request = {"dish_id": best["id"], "quantity": quantity}
            if need.get("max_total"):
                request["budget_limit"] = str(need["max_total"])
            if need.get("max_eta"):
                request["eta_limit_minutes"] = need["max_eta"]
            return self._call("add_to_cart", {"request": request})
        if last.status == "error":
            return AIMessage(content="Sorry, I couldn't add that. Would you like something else?")
        return AIMessage(content="I added the best match to your cart. Shall I place the order?")

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])
