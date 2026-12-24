"""POST /api/conversations: a new, empty conversation for the signed-in user.

Real HTTP against the app (chat_env), fresh eval users, everything rolled back. A model
factory fails the test if anything builds a model, except the one chat turn that uses
a scripted fake model to show /api/chat accepts the new id.
"""
from uuid import UUID

import pytest
from sqlalchemy import func, select

from backend.models import Conversation, Message
from backend.tests.test_agent_graph import chat_env, eligible_dishes, reply, scripted  # noqa: F401
from backend.tests.test_eval_mcp import bearer, eval_app  # noqa: F401


@pytest.fixture
def conv_env(chat_env):
    app, settings, session_scope, rest, new_user, _ = chat_env
    built = []

    def never(callbacks=None):
        built.append(1)
        pytest.fail("No model may be called here.")
    app.state.chat_model_factory = never

    def create(token):
        return rest.post("/api/conversations", headers=bearer(token))

    try:
        yield app, session_scope, rest, new_user, create, built
    finally:
        if hasattr(app.state, "chat_model_factory"):
            del app.state.chat_model_factory


def messages_in(session_scope, conversation):
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(Message).where(Message.conversation_id == conversation))


@pytest.mark.neon
def test_creates_an_empty_conversation_owned_by_the_user_without_a_model(conv_env):
    _, session_scope, _, new_user, create, built = conv_env
    token, user_id = new_user()
    response = create(token)
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"conversation_id"}
    conversation = UUID(body["conversation_id"])
    with session_scope() as session:
        row = session.get(Conversation, conversation)
        assert row.user_id == user_id and row.chat_allergies == [] and row.pending_action is None
    assert messages_in(session_scope, conversation) == 0
    assert create(token).json()["conversation_id"] != body["conversation_id"]  # Each call is a new one.
    assert built == []


@pytest.mark.neon
def test_review_approve_and_decline_accept_the_new_id(conv_env):
    _, session_scope, rest, new_user, create, built = conv_env
    token, _ = new_user()
    conversation = create(token).json()["conversation_id"]
    assert rest.post("/api/cart/items", headers=bearer(token),
                     json={"dish_id": eligible_dishes(session_scope)[0], "quantity": 1}).status_code == 200
    response = rest.post(f"/api/chat/{conversation}/review", headers=bearer(token))
    assert response.status_code == 200, response.text
    assert response.json()["events"][0]["type"] == "approval_request"
    declined = rest.post(f"/api/chat/{conversation}/decline", headers=bearer(token))
    assert declined.status_code == 200 and declined.json()["events"] == [{"type": "declined", "action": "place_order"}]
    approval = rest.post(f"/api/chat/{conversation}/review", headers=bearer(token)).json()["events"][0]
    placed = rest.post(f"/api/chat/{conversation}/approve", headers=bearer(token),
                       json={"acknowledge_warnings": approval["needs_acknowledgement"]})
    assert placed.status_code == 200 and any(e["type"] == "order_placed" for e in placed.json()["events"])
    assert built == []


@pytest.mark.neon
def test_the_chat_route_continues_the_new_conversation(conv_env):
    app, session_scope, rest, new_user, create, _ = conv_env
    token, _ = new_user()
    conversation = create(token).json()["conversation_id"]
    app.state.chat_model_factory = lambda callbacks=None: scripted(reply("Hello!"))  # The one fake model turn.
    response = rest.post("/api/chat", headers=bearer(token), json={"message": "hi", "conversation_id": conversation})
    assert response.status_code == 200, response.text
    assert response.json()["conversation_id"] == conversation and response.json()["reply"] == "Hello!"
    assert messages_in(session_scope, conversation) == 2


@pytest.mark.neon
def test_another_user_gets_404_and_no_token_gets_401(conv_env):
    _, _, rest, new_user, create, built = conv_env
    token, _ = new_user()
    other, _ = new_user()
    conversation = create(token).json()["conversation_id"]
    for path in (f"/api/chat/{conversation}/review", f"/api/chat/{conversation}/approve",
                 f"/api/chat/{conversation}/decline"):
        response = rest.post(path, headers=bearer(other))
        assert response.status_code == 404, path
        assert response.json()["detail"] == {"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found."}
    # The chat routes' foreign-conversation 404 is covered in test_chat_stream.py (they build a model first).
    assert rest.post("/api/conversations").status_code == 401
    assert rest.post("/api/conversations", headers=bearer("synthetic-invalid-token")).status_code == 401
    assert rest.post("/api/conversations?x=1", headers=bearer(token)).status_code == 422
    assert built == []
