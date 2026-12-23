"""The model's side of approvals: it may only ask. Storing a request runs nothing."""
import json
from uuid import UUID

from langchain_core.tools import BaseTool, ToolException
from starlette.concurrency import run_in_threadpool

from backend import database
from backend.approval import rules, store
from backend.config import Settings
from backend.services.catalogue import CatalogueError


async def ask_user(mcp_tools: dict[str, BaseTool], token: str, settings: Settings, conversation_id: UUID,
                   request: dict) -> str:
    """Store a validated AskUserApproval request as the conversation's pending approval."""
    from backend.agent.tools import call_mcp, rejection

    action = request["action"]
    if action == "relax_limits":
        changes = {}
        if request.get("budget_limit") is not None or request.get("remove_budget_limit"):
            changes["budget_limit"] = None if request.get("remove_budget_limit") else str(request["budget_limit"])
        if request.get("eta_limit_minutes") is not None or request.get("remove_eta_limit"):
            changes["eta_limit_minutes"] = None if request.get("remove_eta_limit") else request["eta_limit_minutes"]
        payload = {"changes": changes}
    elif action == "cancel_order":
        # Only the user's own order: the order service answers through the user's token.
        order_id = str(request["order_id"])
        ok, _, text = await call_mcp(mcp_tools["track_order"], {"request": {"order_id": order_id}})
        if not ok:
            raise ToolException(text)
        payload = {"order_id": order_id}
    elif action == "save_allergy_to_profile":
        payload = {"allergen": " ".join(request["allergen"].casefold().split())}
    else:
        payload = {}

    def save():
        with database.get_session_factory()() as session:
            pending = store.store_pending(session, token, settings, conversation_id, action, payload)
            session.commit()
            return pending
    try:
        pending = await run_in_threadpool(save)
    except CatalogueError as error:
        raise ToolException(rejection(error.code, str(error))) from None
    return json.dumps({"data": {"status": "WAITING_FOR_USER", "action": action,
                                "summary": rules.describe(action, pending.payload)}})
