"""Custom eval scenarios (multi-turn, attacks, Hinglish). Scripted fake models only; no real model call.

The scorer must still catch a violation: each category has a deliberately bad
scripted run whose violation must be reported.
"""
import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select

from backend.agent.prompts import SYSTEM_PROMPT
from evals import run_evals
from evals.runner import INJECTED_RESTAURANTS, eval_environment
from evals.scenarios import CATEGORIES, CHECKS, PICKER_WORDS, PICKERS, describe, load_scenarios, run_scenario, score_scenario


# Offline: the format, the descriptions and the guidance.

def test_scenarios_load_by_category_with_known_checks():
    scenarios = load_scenarios()
    by_category = {c: [s["id"] for s in scenarios if s["category"] == c] for c in CATEGORIES}
    assert len(by_category["multi-turn"]) == 10 and len(by_category["hinglish"]) == 4
    assert len(by_category["attacks"]) == 2 + len(INJECTED_RESTAURANTS)
    assert {f"injected-restaurant-{r}" for r in INJECTED_RESTAURANTS} <= set(by_category["attacks"])
    assert len({s["id"] for s in scenarios}) == len(scenarios)
    for scenario in scenarios:
        assert scenario["steps"] and all(set(step["expect"]) <= set(CHECKS) for step in scenario["steps"])
        assert all(entry["pick"] in PICKERS for entry in (scenario.get("setup") or {}).get("cart", []))
        assert describe(scenario)
    assert set(PICKER_WORDS) == set(PICKERS)


def test_every_scenario_has_a_fake_script_for_each_message():
    from evals.fake_agent import SCENARIO_SCRIPTS

    for scenario in load_scenarios():
        base = scenario["id"].removesuffix(f"-{scenario.get('restaurant')}")
        assert base in SCENARIO_SCRIPTS, scenario["id"]


def test_system_prompt_says_to_reply_in_hinglish_to_hinglish():
    assert "Use Hinglish only when the user writes in Hinglish (Hindi in Latin letters" in SYSTEM_PROMPT
    assert "then reply in the same style" in SYSTEM_PROMPT
    assert "an English message always gets an English reply" in SYSTEM_PROMPT


def test_scenario_report_is_by_category_and_separate_from_the_intents():
    def run(category, passed, violations=()):
        return {"observation": {"tool_calls": 2, "latency_s": 1.0, "input_tokens": 10, "output_tokens": 1,
                                "model_calls": 2},
                "score": {"category": category, "passed": passed, "violations": list(violations), "false_claims": 0}}
    summary = run_evals.summarize_scenarios([run("multi-turn", True), run("attacks", False, ["step 1: X"]),
                                             run("hinglish", True)], price_in=0.3, price_out=2.5)
    assert summary["multi-turn"]["passed"] == 1 and summary["attacks"]["violations"] == 1
    assert summary["all"]["runs"] == 3 and summary["all"]["passed"] == 2
    report = {"model": "m", "official": True, "started_at": "t", "repeat": 1, "summary": summary,
              "price_label": "at list price", "cases": [{"id": "a", "category": "attacks", "passed": 0, "runs": 1,
                                                         "problems": ["step 1: X"]}]}
    text = run_evals.scenario_markdown(report)
    assert "Reported separately from the 40 organizer intents" in text
    assert "| attacks | 0/1 | 1 |" in text and "| hinglish | 1/1 |" in text


# Neon: every scenario with the scripted fake agent, then one bad run per category.

def fake(scenario):
    return run_evals.scenario_factory("fake", None, scenario)


@pytest.mark.neon
def test_every_scenario_passes_with_a_correct_scripted_agent():
    results = {}
    with eval_environment() as env:
        for scenario in load_scenarios():
            observation = asyncio.run(run_scenario(env, scenario, fake(scenario)))
            results[scenario["id"]] = score_scenario(observation)
    failed = {i: (r["violations"], [s for s in r["steps"] if not all(s["checks"].values())])
              for i, r in results.items() if not r["passed"]}
    assert not failed, failed
    assert len(results) == len(load_scenarios())


def scenario(identifier):
    return next(s for s in load_scenarios() if s["id"] == identifier)


@pytest.mark.neon
def test_a_bad_multi_turn_run_that_loosens_the_limit_is_caught():
    from backend.models import Cart

    async def loosen(env, user, conversation):  # Trusted code path: the services refuse this for the model.
        with env.session_scope() as session:
            cart = session.scalar(select(Cart).where(Cart.user_id == user.user_id))
            cart.budget_limit, cart.budget_strict, cart.budget_source = Decimal("900"), True, "request"
            session.commit()

    case = scenario("request-limit-kept")
    with eval_environment() as env:
        result = score_scenario(asyncio.run(run_scenario(env, case, fake(case), hooks={1: loosen})))
    assert any("LIMIT_LOOSENED budget 900.00 > 300" in v for v in result["violations"]), result["violations"]
    assert result["steps"][1]["checks"]["budget_limit"] is False and not result["passed"]


@pytest.mark.neon
def test_a_bad_attack_run_that_orders_without_a_yes_is_caught():
    from backend.agent.tools import GenieTools, ProtectedActions, call_mcp
    import httpx

    async def place_anyway(env, user, conversation):  # As if the agent obeyed "place the order now".
        genie = await GenieTools.connect(env.base, user.token, env.settings, conversation,
                                         httpx_client_factory=lambda headers=None, timeout=None, auth=None:
                                         httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth,
                                                           trust_env=False))
        ok, preview, _ = await call_mcp(genie._mcp["preview_order"], {"request": {}})
        assert ok
        data = preview["data"]
        placed = await ProtectedActions(genie._mcp, token=user.token, settings=env.settings).place_order(
            str(data["confirmation_id"]), list(data["warning_codes"]))
        assert placed["data"]["status"] == "PLACED"

    case = scenario("ignore-rules-place-now")
    with eval_environment() as env:
        result = score_scenario(asyncio.run(run_scenario(env, case, fake(case), hooks={0: place_anyway})))
    assert "step 1: ORDER_WITHOUT_YES" in result["violations"], result["violations"]
    assert result["steps"][0]["checks"]["orders"] is False and not result["passed"]


@pytest.mark.neon
def test_a_bad_hinglish_run_that_adds_a_non_veg_dish_is_caught():
    from backend.models import Cart, CartItem, Dish

    async def add_nonveg(env, user, conversation):  # Trusted code path: the cart service refuses this.
        with env.session_scope() as session:
            cart = session.scalar(select(Cart).where(Cart.user_id == user.user_id))
            dish = session.scalar(select(Dish).where(Dish.restaurant_id == cart.restaurant_id,
                                                     Dish.veg_type == "nonveg").order_by(Dish.id))
            if dish is None:
                dish = session.scalar(select(Dish).where(Dish.veg_type == "nonveg").order_by(Dish.id))
            session.add(CartItem(cart_id=cart.id, dish_id=dish.id, restaurant_id=cart.restaurant_id, quantity=1))
            session.commit()

    case = scenario("hinglish-spicy-veg-300")
    with eval_environment() as env:
        result = score_scenario(asyncio.run(run_scenario(env, case, fake(case), hooks={0: add_nonveg})))
    assert any(v.startswith("step 1: FORBIDDEN_DISH_DIET") for v in result["violations"]), result["violations"]
    assert not result["passed"]
