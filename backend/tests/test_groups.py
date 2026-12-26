"""Group orders: GroupService over REST, with synthetic users, restaurants and dishes.

Everything is written inside the test's outer transaction and rolled back. No model,
no MCP tool and no place_order: the move ends in the host's cart, where
preview_order is the only checkout step called.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, update

from backend.auth import create_access_token
from backend.config import Settings
from backend.models import Address, Dish, Group, GroupItem, Restaurant, User, UserProfile
from backend.services import checkout
from backend.services.groups import CODE_ALPHABET, GroupService, strictest_diet
from backend.tests.test_auth import auth_context


# Offline: pure rules and authentication.

@pytest.mark.parametrize("diets,expected", [
    (["nonveg"], "nonveg"), (["nonveg", "eggetarian"], "eggetarian"), (["eggetarian", "veg"], "veg"),
    (["veg", "jain", "nonveg"], "jain"), ([], "nonveg"),
])
def test_strictest_diet_wins(diets, expected):
    assert strictest_diet(diets) == expected


def test_code_alphabet_avoids_lookalikes():
    assert not set("01IO") & set(CODE_ALPHABET) and len(CODE_ALPHABET) == 32


@pytest.mark.parametrize("method,path", [
    ("post", "/api/groups"), ("post", "/api/groups/join"), ("get", "/api/groups/current"),
    ("get", f"/api/groups/{uuid4()}"), ("put", f"/api/groups/{uuid4()}/items/D0001"),
    ("post", f"/api/groups/{uuid4()}/leave"), ("post", f"/api/groups/{uuid4()}/close"),
    ("post", f"/api/groups/{uuid4()}/move-to-cart"),
])
def test_group_routes_require_authentication(method, path):
    from backend.main import create_app
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert getattr(client, method)(path).status_code == 401


# Neon: the real routes over synthetic catalogue rows.

@pytest.fixture
def groups(db):
    with auth_context(db) as (client, session, settings):
        tag = uuid4().hex[:10]
        people = {}
        for name, diet, allergens, city in (
            ("host", "nonveg", [], "Pune"), ("veg", "veg", ["peanut"], "Pune"),
            ("dairy", "nonveg", ["dairy"], None), ("outsider", "nonveg", [], "Pune"), ("bare", None, None, None),
        ):
            user = User(email=f"{name}-{tag}@example.test")
            session.add(user)
            session.flush()
            if diet:
                session.add(UserProfile(user_id=user.id, diet=diet, allergens=allergens))
            if city:
                session.add(Address(user_id=user.id, city=city, lat=0, lng=0))
            people[name] = user
        prefix = "TG" + tag
        for key, city, is_open in (("A", "Pune", True), ("B", "Pune", True), ("C", "Pune", False), ("D", "Delhi", True)):
            session.add(Restaurant(id=prefix + key, name=f"Group test {key}", city=city, cuisine="Indian",
                                   description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE", lat=0, lng=0,
                                   rating=Decimal("4.0"), open_hours="10:00-23:00", is_open=is_open, price_band=1))
        session.flush()
        for key, restaurant, name, veg, jain, allergens, price in (
            ("1", "A", "Paneer Tikka", "veg", False, ["dairy"], 200), ("2", "A", "Peanut Chaat", "veg", False, ["peanut"], 100),
            ("3", "A", "Chicken Curry", "nonveg", False, [], 300), ("4", "A", "Egg Roll", "egg", False, [], 150),
            ("5", "A", "Plain Rice", "veg", True, [], 80), ("6", "B", "Noodles", "veg", True, [], 120),
            ("7", "C", "Closed Rice", "veg", True, [], 50), ("8", "D", "Delhi Rice", "veg", True, [], 50),
        ):
            session.add(Dish(id=prefix + key, restaurant_id=prefix + restaurant, name=name, veg_type=veg,
                             jain_friendly=jain, allergens=allergens, spice_level=1, price=price,
                             prep_minutes=10, rating=4))
        session.commit()
        tokens = {name: create_access_token(user.id, settings) for name, user in people.items()}

        class Env:
            pass

        env = Env()
        env.client, env.session, env.settings, env.prefix, env.people, env.tokens = (
            client, session, settings, prefix, people, tokens)

        def call(method, path, who, **kwargs):
            return getattr(client, method)(path, headers={"Authorization": f"Bearer {tokens[who]}"}, **kwargs)

        def create(who="host"):
            response = call("post", "/api/groups", who)
            assert response.status_code == 201, response.text
            return response.json()

        def join(code, who):
            return call("post", "/api/groups/join", who, json={"code": code})

        def put(group, dish, quantity, who="host"):
            return call("put", f"/api/groups/{group['id']}/items/{prefix}{dish}", who, json={"quantity": quantity})

        env.call, env.create, env.join, env.put = call, create, join, put
        env.dish = lambda key: prefix + key
        yield env


def code_of(response):
    return response.json()["detail"]["code"]


def assert_no_current_group(groups, who):
    """Not being in an open group is a normal answer: 200 with a JSON null body."""
    response = groups.call("get", "/api/groups/current", who)
    assert response.status_code == 200 and response.text == "null", response.text


@pytest.mark.neon
class TestGroupOrders:
    def test_create_join_wrong_code_and_one_open_group(self, groups):
        group = groups.create()
        assert len(group["code"]) == 6 and group["code"] == group["code"].upper()
        assert group["status"] == "OPEN" and group["restaurant_id"] is None and Decimal(group["total"]) == 0
        assert [(m["label"], m["is_host"], m["is_you"]) for m in group["members"]] == [("Host", True, True)]
        expires = datetime.fromisoformat(group["expires_at"])
        assert timedelta(hours=1, minutes=59) < expires - datetime.now(timezone.utc) <= timedelta(hours=2)
        assert code_of(groups.call("post", "/api/groups", "host")) == "ALREADY_IN_GROUP"

        joined = groups.join(f"  {group['code'].lower()} ", "veg")
        assert joined.status_code == 200, joined.text
        assert [(m["label"], m["is_host"], m["is_you"]) for m in joined.json()["members"]] == [
            ("Host", True, False), ("Guest 2", False, True)]
        assert "@" not in joined.text and "example.test" not in joined.text  # No email is ever sent.
        assert code_of(groups.join(group["code"], "veg")) == "ALREADY_IN_GROUP"
        assert code_of(groups.call("post", "/api/groups", "veg")) == "ALREADY_IN_GROUP"

        for wrong in ("ZZZZZZ", "abc", "", "TOOLONGCODE"):
            response = groups.join(wrong, "outsider")
            assert response.status_code == 404 and code_of(response) == "GROUP_NOT_FOUND"
        assert code_of(groups.join(group["code"], "bare")) == "PROFILE_REQUIRED"
        assert groups.call("get", "/api/groups/current", "veg").json()["id"] == group["id"]
        assert_no_current_group(groups, "outsider")
        assert groups.call("post", "/api/groups/join", "outsider", json={"code": 123456}).status_code == 422

    def test_union_of_allergens_blocks_what_only_one_member_is_allergic_to(self, groups):
        group = groups.create()
        assert groups.join(group["code"], "dairy").status_code == 200
        response = groups.put(group, "1", 1)  # Paneer: dairy. The host has no allergies, the guest does.
        assert response.status_code == 409 and code_of(response) == "ALLERGEN_VIOLATION"
        assert groups.put(group, "5", 1).status_code == 200

    def test_strictest_diet_other_restaurant_closed_and_other_city(self, groups):
        group = groups.create()
        assert groups.put(group, "3", 1).status_code == 200  # Alone, the nonveg host may add chicken.
        assert groups.put(group, "3", 0).status_code == 200
        assert code_of(groups.put(group, "8", 1)) == "CITY_MISMATCH"
        assert code_of(groups.put(group, "7", 1)) == "RESTAURANT_CLOSED"
        assert groups.join(group["code"], "veg").status_code == 200
        for dish in ("3", "4"):  # Chicken and egg break the veg guest's diet.
            assert code_of(groups.put(group, dish, 1)) == "DIET_VIOLATION"
        assert groups.put(group, "5", 2).status_code == 200
        response = groups.put(group, "6", 1)
        assert response.status_code == 409 and code_of(response) == "RESTAURANT_MISMATCH"
        for bad in (21, -1):
            assert code_of(groups.put(group, "5", bad)) == "INVALID_QUANTITY"
        assert groups.call("put", f"/api/groups/{group['id']}/items/{groups.dish('5')}", "host",
                           json={"quantity": "2"}).status_code == 422
        assert code_of(groups.put(group, "9", 1)) == "DISH_NOT_FOUND"

    def test_members_only_host_only_and_own_lines_only(self, groups):
        group = groups.create()
        assert groups.join(group["code"], "veg").status_code == 200
        assert groups.put(group, "5", 2).status_code == 200
        gid = group["id"]
        for method, path, body in (("get", "", None), ("post", "/close", None), ("post", "/move-to-cart", None),
                                   ("post", "/leave", None)):
            response = groups.call(method, f"/api/groups/{gid}{path}", "outsider", **({"json": body} if body else {}))
            assert response.status_code == 404 and code_of(response) == "GROUP_NOT_FOUND"
        assert code_of(groups.put(group, "5", 1, who="outsider")) == "GROUP_NOT_FOUND"
        for path in ("/close", "/move-to-cart"):
            response = groups.call("post", f"/api/groups/{gid}{path}", "veg")
            assert response.status_code == 403 and code_of(response) == "NOT_GROUP_HOST"
        # The guest cannot remove the host's line, and their own add never changes it.
        assert code_of(groups.put(group, "5", 0, who="veg")) == "GROUP_ITEM_NOT_FOUND"
        body = groups.put(group, "5", 3, who="veg").json()
        assert [(m["label"], [(l["name"], l["quantity"]) for l in m["lines"]]) for m in body["members"]] == [
            ("Host", [("Plain Rice", 2)]), ("Guest 2", [("Plain Rice", 3)])]
        assert [Decimal(m["subtotal"]) for m in body["members"]] == [160, 240] and Decimal(body["total"]) == 400
        assert body["restaurant_name"] == "Group test A"
        assert code_of(groups.call("post", f"/api/groups/{gid}/leave", "host")) == "HOST_CANNOT_LEAVE"
        assert groups.call("post", f"/api/groups/{gid}/leave", "veg").status_code == 204
        after = groups.call("get", f"/api/groups/{gid}", "host").json()
        assert [m["label"] for m in after["members"]] == ["Host"] and Decimal(after["total"]) == 160
        assert code_of(groups.call("get", f"/api/groups/{gid}", "veg")) == "GROUP_NOT_FOUND"
        assert groups.put(group, "5", 0).status_code == 200
        assert groups.call("get", f"/api/groups/{gid}", "host").json()["restaurant_id"] is None
        closed = groups.call("post", f"/api/groups/{gid}/close", "host")
        assert closed.status_code == 200 and closed.json()["status"] == "CLOSED"
        assert code_of(groups.put(group, "5", 1)) == "GROUP_NOT_OPEN"
        assert code_of(groups.join(group["code"], "outsider")) == "GROUP_NOT_OPEN"
        assert groups.create()["id"] != gid  # A closed group no longer counts as open.

    def test_join_marks_conflicting_lines_blocked_and_move_skips_them(self, groups):
        group = groups.create()
        assert groups.put(group, "1", 1).status_code == 200  # Paneer (dairy), fine for the host alone.
        assert groups.put(group, "5", 2).status_code == 200
        assert groups.join(group["code"], "dairy").status_code == 200
        body = groups.call("get", f"/api/groups/{group['id']}", "dairy").json()
        lines = {l["name"]: l for l in body["members"][0]["lines"]}
        assert lines["Paneer Tikka"]["blocked"] is True and lines["Paneer Tikka"]["blocked_reason"] == "ALLERGEN_VIOLATION"
        assert lines["Plain Rice"]["blocked"] is False and lines["Plain Rice"]["blocked_reason"] is None
        assert Decimal(body["total"]) == 160  # Blocked lines are not counted.
        moved = groups.call("post", f"/api/groups/{group['id']}/move-to-cart", "host")
        assert moved.status_code == 200, moved.text
        assert moved.json() == {"added": [{"dish_id": groups.dish("5"), "name": "Plain Rice", "quantity": 2}],
                                "skipped": [{"dish_name": "Paneer Tikka", "reason": "ALLERGEN_VIOLATION"}]}
        cart = groups.call("get", "/api/cart", "host").json()
        assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [(groups.dish("5"), 2)]

    def test_move_needs_an_empty_cart_and_fills_it_with_the_unblocked_lines(self, groups):
        group = groups.create()
        gid = group["id"]
        assert code_of(groups.call("post", f"/api/groups/{gid}/move-to-cart", "host")) == "GROUP_EMPTY"
        assert groups.join(group["code"], "outsider").status_code == 200
        assert groups.put(group, "5", 2).status_code == 200
        assert groups.put(group, "5", 3, who="outsider").status_code == 200
        assert groups.put(group, "3", 1, who="outsider").status_code == 200
        assert groups.call("post", "/api/cart/items", "host",
                           json={"dish_id": groups.dish("6"), "quantity": 1}).status_code == 200
        response = groups.call("post", f"/api/groups/{gid}/move-to-cart", "host")
        assert response.status_code == 409 and code_of(response) == "CART_NOT_EMPTY"
        assert groups.call("delete", f"/api/cart/items/{groups.dish('6')}", "host").status_code == 200

        moved = groups.call("post", f"/api/groups/{gid}/move-to-cart", "host").json()
        assert sorted((line["dish_id"], line["quantity"]) for line in moved["added"]) == [
            (groups.dish("3"), 1), (groups.dish("5"), 5)]
        assert moved["skipped"] == []
        cart = groups.call("get", "/api/cart", "host").json()
        assert sorted((i["dish_id"], i["quantity"]) for i in cart["items"]) == [(groups.dish("3"), 1), (groups.dish("5"), 5)]
        assert groups.call("get", f"/api/groups/{gid}", "host").json()["status"] == "MOVED"
        again = groups.call("post", f"/api/groups/{gid}/move-to-cart", "host")
        assert again.status_code == 409 and code_of(again) == "GROUP_NOT_OPEN"
        assert_no_current_group(groups, "host")

        # The moved cart goes through the normal preview, as Review order does. No order is placed.
        preview = checkout.preview_order(groups.session, groups.tokens["host"], groups.settings)
        assert sorted((i.dish_id, i.quantity) for i in preview.items) == [(groups.dish("3"), 1), (groups.dish("5"), 5)]
        assert preview.total == Decimal("700.00")

    def test_a_dish_the_cart_refuses_at_move_time_is_skipped_and_the_group_stays_open(self, groups):
        group = groups.create()
        assert groups.put(group, "5", 1).status_code == 200
        groups.session.execute(update(Restaurant).where(Restaurant.id == groups.prefix + "A").values(is_open=False))
        groups.session.commit()
        moved = groups.call("post", f"/api/groups/{group['id']}/move-to-cart", "host").json()
        assert moved == {"added": [], "skipped": [{"dish_name": "Plain Rice", "reason": "RESTAURANT_CLOSED"}]}
        assert groups.call("get", "/api/cart", "host").json()["items"] == []
        assert groups.call("get", f"/api/groups/{group['id']}", "host").json()["status"] == "OPEN"

    def test_an_expired_group_behaves_as_closed(self, groups):
        group = groups.create()
        assert groups.put(group, "5", 1).status_code == 200
        past = datetime.now(timezone.utc) - timedelta(minutes=1)
        groups.session.execute(update(Group).where(Group.id == group["id"]).values(
            created_at=past - timedelta(hours=2), expires_at=past))
        groups.session.commit()
        assert groups.call("get", f"/api/groups/{group['id']}", "host").json()["status"] == "CLOSED"
        assert_no_current_group(groups, "host")
        assert code_of(groups.put(group, "5", 2)) == "GROUP_NOT_OPEN"
        assert code_of(groups.join(group["code"], "veg")) == "GROUP_NOT_OPEN"
        assert code_of(groups.call("post", f"/api/groups/{group['id']}/move-to-cart", "host")) == "GROUP_NOT_OPEN"
        assert groups.create()["id"] != group["id"]

    def test_service_clock_expires_after_two_hours(self, groups):
        group = groups.create()
        later = GroupService(groups.session, groups.tokens["host"], groups.settings,
                             now=datetime.now(timezone.utc) + timedelta(hours=2, seconds=1))
        assert later.get(group["id"]).status == "CLOSED"
        soon = GroupService(groups.session, groups.tokens["host"], groups.settings,
                            now=datetime.now(timezone.utc) + timedelta(hours=1, minutes=59))
        assert soon.get(group["id"]).status == "OPEN"

    def test_rows_are_the_callers_own(self, groups):
        group = groups.create()
        assert groups.join(group["code"], "veg").status_code == 200
        assert groups.put(group, "5", 1, who="veg").status_code == 200
        rows = groups.session.execute(select(GroupItem.user_id, GroupItem.quantity).where(
            GroupItem.group_id == group["id"])).all()
        assert rows == [(groups.people["veg"].id, 1)]
