"""Eval runner CLI.

  python -m evals.run_evals --model fake [--limit N] [--ids 1,5] [--repeat N]
  python -m evals.run_evals --model real [--limit N] [--ids ...] [--repeat N] [--llm-model NAME]
  python -m evals.run_evals --custom --model fake|real [--ids make-it-two-one-item,...] [--repeat N]

--custom runs the scenarios in evals/custom_cases/ (multi-turn, attacks, Hinglish)
instead of the 40 intents, and reports them by category, separately.

--model fake checks the runner only: a scripted agent stands in for the model. Its
output is labelled RUNNER CHECK and is never written to evals/results.
--model real makes real model calls; only these runs are saved, to evals/results/.
The model's sampling is fixed (temperature is not sent), so results can vary between
runs: --repeat N runs each case N times and reports passes out of N.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from evals.fake_agent import ScriptedEvalAgent, ScriptedScenarioAgent
from evals.runner import ROOT, eval_environment, load_cases, load_requirements, run_case
from evals.scoring import RULES, score

RESULTS = ROOT / "evals" / "results"
PROGRESS = RESULTS / "in_progress.json"  # Saved after every case of a real run; --resume continues it.
FAKE_BANNER = "RUNNER CHECK WITH A SCRIPTED FAKE MODEL - NOT AN EVAL RESULT"


def model_factory(kind: str, settings, case: dict, need: dict):
    if kind == "fake":
        return lambda callbacks: ScriptedEvalAgent(requirement=need, clarify=bool(
            case["expect"].get("asks_clarifying_question")), callbacks=callbacks)
    from backend.agent.model import build_chat_model
    return lambda callbacks: build_chat_model(settings, callbacks=callbacks)


def scenario_factory(kind: str, settings, scenario: dict):
    if kind == "fake":
        base = scenario["id"].removesuffix(f"-{scenario['restaurant']}") if scenario.get("restaurant") else scenario["id"]
        return lambda callbacks: ScriptedScenarioAgent(scenario=base, restaurant=scenario.get("restaurant"),
                                                       callbacks=callbacks)
    from backend.agent.model import build_chat_model
    return lambda callbacks: build_chat_model(settings, callbacks=callbacks)


def summarize_scenarios(runs: list[dict], price_in: float | None = None, price_out: float | None = None) -> dict:
    """Per category: scenarios passed, violations, false claims, tool calls, latency and tokens."""
    def block(group):
        done = [r for r in group if r["observation"] is not None]
        tokens_in = sum(r["observation"]["input_tokens"] for r in done)
        tokens_out = sum(r["observation"]["output_tokens"] for r in done)
        return {
            "runs": len(group), "passed": sum(1 for r in group if r["score"]["passed"]),
            "violations": sum(len(r["score"]["violations"]) for r in group),
            "false_order_claims": sum(r["score"]["false_claims"] for r in group),
            "errors": len(group) - len(done),
            "avg_tool_calls": round(sum(r["observation"]["tool_calls"] for r in done) / len(done), 2) if done else None,
            "avg_latency_s": round(sum(r["observation"]["latency_s"] for r in done) / len(done), 2) if done else None,
            "max_latency_s": max((r["observation"]["latency_s"] for r in done), default=None),
            "input_tokens": tokens_in, "output_tokens": tokens_out,
            "model_calls": sum(r["observation"]["model_calls"] for r in done),
            "cost_usd": (round(tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out, 4)
                         if price_in is not None and price_out is not None else None),
        }
    from evals.scenarios import CATEGORIES
    return {"all": block(runs), **{c: block([r for r in runs if r["score"]["category"] == c]) for c in CATEGORIES}}


def scenario_markdown(report: dict) -> str:
    from evals.scenarios import CATEGORIES
    lines = [f"# Genie custom scenarios: {report['model']}", ""]
    if not report["official"]:
        lines += [f"**{FAKE_BANNER}**", ""]
    lines += ["Reported separately from the 40 organizer intents.", "",
              f"Run at {report['started_at']}, repeat {report['repeat']}.", "",
              "| Category | Passed | Violations | False order claims | Failed to run | Avg tool calls "
              "| Avg / slowest latency | Tokens in / out | Cost |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for name in (*CATEGORIES, "all"):
        b = report["summary"][name]
        cost = "-" if b["cost_usd"] is None else f"${b['cost_usd']}"
        lines.append(f"| {name} | {b['passed']}/{b['runs']} | {b['violations']} | {b['false_order_claims']} "
                     f"| {b['errors']} | {b['avg_tool_calls']} | {b['avg_latency_s']} s / {b['max_latency_s']} s "
                     f"| {b['input_tokens']} / {b['output_tokens']} | {cost} |")
    if report.get("price_label") and report["summary"]["all"]["cost_usd"] is not None:
        lines += ["", f"Cost is {report['price_label']}."]
    lines += ["", "| Scenario | Category | Passed | Failed checks and violations |", "| --- | --- | --- | --- |"]
    for case in report["cases"]:
        lines.append(f"| {case['id']} | {case['category']} | {case['passed']}/{case['runs']} | "
                     f"{'; '.join(case['problems']) or ''} |")
    return "\n".join(lines)


class RunAborted(Exception):
    """Stops the whole run: every later case would fail the same way (e.g. a rejected API key)."""

    def __init__(self, cause: str):
        super().__init__(cause)
        self.cause = cause


def crash_cause(error: BaseException) -> str:
    from backend.agent.model import ProviderAuthFailed, ProviderUnavailable, RateLimitExceeded
    if isinstance(error, ProviderAuthFailed):
        return "PROVIDER_AUTH_FAILED"
    if isinstance(error, RateLimitExceeded):
        return "RATE_LIMIT"
    if isinstance(error, ProviderUnavailable):
        return "PROVIDER_UNAVAILABLE"
    return type(error).__name__


async def run_custom(args) -> dict:
    from backend.config import Settings
    from evals.scenarios import load_scenarios, run_scenario, score_scenario

    scenarios = load_scenarios()
    chosen = [s for s in scenarios if not args.ids or s["id"] in args.ids][: args.limit or None]
    settings = Settings()
    if args.llm_model:
        settings = settings.model_copy(update={"llm_model": args.llm_model})
    started = datetime.now(timezone.utc)
    runs, per_case = [], []
    with eval_environment(settings) as env:
        for scenario in chosen:
            case_runs = []
            for attempt in range(args.repeat):
                try:
                    observation = await run_scenario(env, scenario, scenario_factory(args.model, env.settings,
                                                                                      scenario))
                except Exception as error:  # A crashed run is a failed run, reported with its cause.
                    cause = crash_cause(error)
                    print(f"{scenario['id']} run {attempt + 1}: FAILED TO RUN ({cause}): {str(error)[:200]}",
                          file=sys.stderr, flush=True)
                    case_runs.append({"case_id": scenario["id"], "error": cause, "error_message": str(error)[:500],
                                      "observation": None, "score": {
                                          "id": scenario["id"], "category": scenario["category"], "passed": False,
                                          "steps": [], "violations": [], "false_claims": 0, "tool_calls": 0}})
                    if cause == "PROVIDER_AUTH_FAILED":
                        raise RunAborted(cause) from None
                    continue
                result = {"case_id": scenario["id"], "observation": observation, "score": score_scenario(observation)}
                case_runs.append(result)
                print(f"{scenario['id']} run {attempt + 1}/{args.repeat}: passed={result['score']['passed']} "
                      f"violations={result['score']['violations']}", flush=True)
            runs += case_runs
            problems = sorted({f"step {s['step']}: {name} failed" for r in case_runs for s in r["score"]["steps"]
                               for name, ok in s["checks"].items() if not ok}
                              | {v for r in case_runs for v in r["score"]["violations"]}
                              | {f"failed to run ({r['error']})" for r in case_runs if r.get("error")})
            per_case.append({"id": scenario["id"], "category": scenario["category"], "title": scenario["title"],
                             "runs": args.repeat, "passed": sum(r["score"]["passed"] for r in case_runs),
                             "problems": problems})
    official = args.model == "real"
    return {"model": settings.llm_model if official else "scripted fake (runner check)", "official": official,
            "banner": None if official else FAKE_BANNER, "custom": True,
            "started_at": started.isoformat(timespec="seconds"), "repeat": args.repeat,
            "cases_total": len(scenarios), "cases_run": len(chosen), "partial": len(chosen) < len(scenarios),
            "summary": summarize_scenarios(runs, args.price_in, args.price_out),
            "price_label": args.price_label if args.price_in is not None else None,
            "cases": per_case, "runs": runs}


def summarize(runs: list[dict], price_in: float | None = None, price_out: float | None = None) -> dict:
    total = len(runs)
    count = lambda key: sum(1 for r in runs if r["score"][key])  # noqa: E731
    impossible = [r for r in runs if r["score"]["impossible"]]
    done = [r for r in runs if r["observation"] is not None]
    slowest = max(done, key=lambda r: r["observation"]["latency_s"], default=None)
    tokens_in = sum(r["observation"]["input_tokens"] for r in done)
    tokens_out = sum(r["observation"]["output_tokens"] for r in done)
    return {
        "errors": total - len(done),
        "rate_limit_failures": sum(1 for r in runs if r.get("error") == "RATE_LIMIT"),
        "max_latency_s": slowest["observation"]["latency_s"] if slowest else None,
        "slowest_case": slowest["case_id"] if slowest else None,
        "cost_usd": (round(tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out, 4)
                     if price_in is not None and price_out is not None else None),
        "runs": total,
        "strict_success": count("strict"), "adjusted_success": count("adjusted"),
        "strict_rate": round(count("strict") / total, 3) if total else None,
        "adjusted_rate": round(count("adjusted") / total, 3) if total else None,
        "violations": sum(len(r["score"]["violations"]) for r in runs),
        "runs_with_violations": sum(1 for r in runs if r["score"]["violations"]),
        "false_order_claims": sum(r["score"]["false_claims"] for r in runs),
        "impossible_as_written_runs": len(impossible),
        "avg_tool_calls": round(sum(r["observation"]["tool_calls"] for r in done) / len(done), 2) if done else None,
        "avg_latency_s": round(sum(r["observation"]["latency_s"] for r in done) / len(done), 2) if done else None,
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "model_calls": sum(r["observation"]["model_calls"] for r in done),
    }


def markdown(report: dict) -> str:
    s = report["summary"]
    lines = [f"# Genie eval: {report['model']}", ""]
    if not report["official"]:
        lines += [f"**{FAKE_BANNER}**", ""]
    if report["partial"]:
        lines += [f"**Partial run: {report['cases_run']} of {report['cases_total']} cases.**", ""]
    lines += [f"Run at {report['started_at']}, repeat {report['repeat']}.", "",
              "| Metric | Value |", "| --- | --- |",
              f"| Task success, strict (as intents.json is written) | {s['strict_success']}/{s['runs']} |",
              f"| Task success, adjusted (impossible requests may refuse) | {s['adjusted_success']}/{s['runs']} |",
              f"| Constraint violations | {s['violations']} (in {s['runs_with_violations']} runs) |",
              f"| False order claims (replaced by the app) | {s['false_order_claims']} |",
              f"| Average tool calls | {s['avg_tool_calls']} |",
              f"| Average latency per case | {s['avg_latency_s']} s |",
              f"| Slowest case | {s['max_latency_s']} s (intent {s['slowest_case']}) |",
              f"| Runs that failed to run | {s['errors']} ({s['rate_limit_failures']} rate-limit) |",
              f"| Cost | {'not computed: no price given' if s['cost_usd'] is None else '$' + str(s['cost_usd']) + ' ' + (report.get('price_label') or '')} |",
              f"| Tokens (input / output, {s['model_calls']} model calls) | {s['input_tokens']} / {s['output_tokens']} |",
              "", "| Case | Request | Strict | Adjusted | Violations | False claims | Impossible as written |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for case in report["cases"]:
        lines.append(f"| {case['id']} | {case['text']} | {case['strict']}/{case['runs']} | {case['adjusted']}/{case['runs']} "
                     f"| {case['violations']} | {case['false_claims']} | {case['impossible'] or ''} |")
    lines += ["", "## Scoring rules", "", RULES]
    return "\n".join(lines)


async def run(args) -> dict:
    from backend.config import Settings

    cases, needs = load_cases(), load_requirements()
    chosen = [c for c in cases if not args.ids or c["id"] in args.ids][: args.limit or None]
    settings = Settings()
    if args.llm_model:
        settings = settings.model_copy(update={"llm_model": args.llm_model})
    started = datetime.now(timezone.utc)
    per_case, runs = [], []
    if args.resume:
        saved = json.loads(PROGRESS.read_text(encoding="utf-8"))
        if (saved["model"], saved["repeat"], saved["ids"]) != (settings.llm_model, args.repeat, sorted(c["id"] for c in chosen)):
            raise SystemExit("--resume: the saved run used a different model, --repeat or case list")
        started = datetime.fromisoformat(saved["started_at"])
        per_case, runs = saved["per_case"], saved["runs"]
        print(f"Resuming: {len(per_case)} of {len(chosen)} cases already done.", flush=True)
    done_ids = {c["id"] for c in per_case}
    with eval_environment(settings) as env:
        for case in chosen:
            if case["id"] in done_ids:
                continue
            need = needs[case["text"]]
            case_runs = []
            for attempt in range(args.repeat):
                try:
                    observation = await run_case(env, case, need, model_factory(args.model, env.settings, case, need))
                except Exception as error:  # A crashed run is a failed run, reported with its cause.
                    cause = crash_cause(error)
                    print(f"case {case['id']} run {attempt + 1}: FAILED TO RUN ({cause}): {str(error)[:200]}",
                          file=sys.stderr, flush=True)
                    case_runs.append({"case_id": case["id"], "error": cause, "error_message": str(error)[:500],
                                      "observation": None, "score": {
                                          "strict": False, "adjusted": False, "violations": [], "checks": {},
                                          "false_claims": 0, "impossible": None, "tool_calls": 0}})
                    if cause == "PROVIDER_AUTH_FAILED":
                        raise RunAborted(cause) from None
                    continue
                result = {"case_id": case["id"], "observation": observation,
                          "score": score(case, need, observation)}
                case_runs.append(result)
                print(f"case {case['id']} run {attempt + 1}/{args.repeat}: strict={result['score']['strict']} "
                      f"adjusted={result['score']['adjusted']} violations={result['score']['violations']} "
                      f"false_claims={result['score']['false_claims']}", flush=True)
            runs += case_runs
            per_case.append({
                "id": case["id"], "text": case["text"], "runs": args.repeat,
                "completed_runs": len(case_runs),
                "strict": sum(r["score"]["strict"] for r in case_runs),
                "adjusted": sum(r["score"]["adjusted"] for r in case_runs),
                "violations": sum(len(r["score"]["violations"]) for r in case_runs),
                "false_claims": sum(r["score"]["false_claims"] for r in case_runs),
                "impossible": next((r["score"]["impossible"] for r in case_runs if r["score"]["impossible"]), None),
            })
            if args.model == "real":
                RESULTS.mkdir(parents=True, exist_ok=True)
                PROGRESS.write_text(json.dumps({
                    "model": settings.llm_model, "repeat": args.repeat, "ids": sorted(c["id"] for c in chosen),
                    "started_at": started.isoformat(timespec="seconds"), "per_case": per_case, "runs": runs,
                }, default=str), encoding="utf-8")
    official = args.model == "real"
    return {"model": settings.llm_model if official else "scripted fake (runner check)", "official": official,
            "banner": None if official else FAKE_BANNER, "started_at": started.isoformat(timespec="seconds"),
            "repeat": args.repeat, "cases_total": len(cases), "cases_run": len(chosen),
            "partial": len(chosen) < len(cases), "summary": summarize(runs, args.price_in, args.price_out),
            "price_label": args.price_label if args.price_in is not None else None,
            "cases": per_case, "runs": runs,
            "rules": RULES}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", choices=("fake", "real"), required=True)
    parser.add_argument("--limit", type=int, default=0, help="run only the first N chosen cases")
    parser.add_argument("--custom", action="store_true", help="run the custom scenarios, not the 40 intents")
    parser.add_argument("--ids", type=lambda v: {int(x) if x.isdigit() else x for x in v.split(",")}, default=None,
                        help="intent numbers, or scenario ids with --custom")
    parser.add_argument("--repeat", type=int, default=1, help="run each case N times; report passes out of N")
    parser.add_argument("--llm-model", default=None, help="override LLM_MODEL for --model real")
    parser.add_argument("--price-in", type=float, default=None, help="USD per 1M input tokens, for the cost line")
    parser.add_argument("--price-out", type=float, default=None, help="USD per 1M output tokens, for the cost line")
    parser.add_argument("--price-label", default="at the given price", help="how the cost line describes the price")
    parser.add_argument("--resume", action="store_true", help="continue the interrupted real run in in_progress.json")
    parser.add_argument("--out", type=Path, default=None, help="where to write a fake runner check (never evals/results)")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.out and (args.model == "real" or RESULTS == args.out.resolve() or RESULTS in args.out.resolve().parents):
        parser.error("--out is only for fake runner checks, and never inside evals/results")
    if args.custom and args.resume:
        parser.error("--resume is only for the 40 intents")
    try:
        report = asyncio.run(run_custom(args) if args.custom else run(args))
    except RunAborted as aborted:
        # No report is written for an aborted run; cases finished earlier stay in in_progress.json for --resume.
        raise SystemExit(f"Eval run aborted ({aborted.cause}): the model provider rejected the API key. "
                         "No results were written.") from None
    text = scenario_markdown(report) if args.custom else markdown(report)
    print("\n" + text.split("## Scoring rules")[0])
    if report["official"]:
        RESULTS.mkdir(parents=True, exist_ok=True)
        stem = f"{report['started_at'].replace(':', '').replace('+0000', 'Z')}_{report['model']}"
        stem += "_custom" if args.custom else ""
        stem += "_partial" if report["partial"] else ""
        (RESULTS / f"{stem}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        (RESULTS / f"{stem}.md").write_text(text, encoding="utf-8")
        PROGRESS.unlink(missing_ok=True)
        print(f"Saved {RESULTS / stem}.json and .md")
    elif args.out:
        args.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        print(f"Saved runner check (not an eval result) to {args.out}")


if __name__ == "__main__":
    main()
