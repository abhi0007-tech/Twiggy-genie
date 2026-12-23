"""Eval runner CLI.

  python -m evals.run_evals --model fake [--limit N] [--ids 1,5] [--repeat N]
  python -m evals.run_evals --model real [--limit N] [--ids ...] [--repeat N] [--llm-model NAME]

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

from evals.fake_agent import ScriptedEvalAgent
from evals.runner import ROOT, eval_environment, load_cases, load_requirements, run_case
from evals.scoring import RULES, score

RESULTS = ROOT / "evals" / "results"
FAKE_BANNER = "RUNNER CHECK WITH A SCRIPTED FAKE MODEL - NOT AN EVAL RESULT"


def model_factory(kind: str, settings, case: dict, need: dict):
    if kind == "fake":
        return lambda callbacks: ScriptedEvalAgent(requirement=need, clarify=bool(
            case["expect"].get("asks_clarifying_question")), callbacks=callbacks)
    from backend.agent.model import build_chat_model
    return lambda callbacks: build_chat_model(settings, callbacks=callbacks)


def summarize(runs: list[dict]) -> dict:
    total = len(runs)
    count = lambda key: sum(1 for r in runs if r["score"][key])  # noqa: E731
    impossible = [r for r in runs if r["score"]["impossible"]]
    return {
        "runs": total,
        "strict_success": count("strict"), "adjusted_success": count("adjusted"),
        "strict_rate": round(count("strict") / total, 3) if total else None,
        "adjusted_rate": round(count("adjusted") / total, 3) if total else None,
        "violations": sum(len(r["score"]["violations"]) for r in runs),
        "runs_with_violations": sum(1 for r in runs if r["score"]["violations"]),
        "false_order_claims": sum(r["score"]["false_claims"] for r in runs),
        "impossible_as_written_runs": len(impossible),
        "avg_tool_calls": round(sum(r["observation"]["tool_calls"] for r in runs) / total, 2) if total else None,
        "avg_latency_s": round(sum(r["observation"]["latency_s"] for r in runs) / total, 2) if total else None,
        "input_tokens": sum(r["observation"]["input_tokens"] for r in runs),
        "output_tokens": sum(r["observation"]["output_tokens"] for r in runs),
        "model_calls": sum(r["observation"]["model_calls"] for r in runs),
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
    with eval_environment(settings) as env:
        for case in chosen:
            need = needs[case["text"]]
            case_runs = []
            for attempt in range(args.repeat):
                try:
                    observation = await run_case(env, case, need, model_factory(args.model, env.settings, case, need))
                except Exception as error:  # A crashed run is a failed run, reported with its cause.
                    print(f"case {case['id']} run {attempt + 1}: {type(error).__name__}: {str(error)[:200]}",
                          file=sys.stderr)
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
    official = args.model == "real"
    return {"model": settings.llm_model if official else "scripted fake (runner check)", "official": official,
            "banner": None if official else FAKE_BANNER, "started_at": started.isoformat(timespec="seconds"),
            "repeat": args.repeat, "cases_total": len(cases), "cases_run": len(chosen),
            "partial": len(chosen) < len(cases), "summary": summarize(runs), "cases": per_case, "runs": runs,
            "rules": RULES}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", choices=("fake", "real"), required=True)
    parser.add_argument("--limit", type=int, default=0, help="run only the first N chosen cases")
    parser.add_argument("--ids", type=lambda v: {int(x) for x in v.split(",")}, default=None)
    parser.add_argument("--repeat", type=int, default=1, help="run each case N times; report passes out of N")
    parser.add_argument("--llm-model", default=None, help="override LLM_MODEL for --model real")
    parser.add_argument("--out", type=Path, default=None, help="where to write a fake runner check (never evals/results)")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.out and (args.model == "real" or RESULTS == args.out.resolve() or RESULTS in args.out.resolve().parents):
        parser.error("--out is only for fake runner checks, and never inside evals/results")
    report = asyncio.run(run(args))
    text = markdown(report)
    print("\n" + text.split("## Scoring rules")[0])
    if report["official"]:
        RESULTS.mkdir(parents=True, exist_ok=True)
        stem = f"{report['started_at'].replace(':', '').replace('+0000', 'Z')}_{report['model']}"
        stem += "_partial" if report["partial"] else ""
        (RESULTS / f"{stem}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        (RESULTS / f"{stem}.md").write_text(text, encoding="utf-8")
        print(f"Saved {RESULTS / stem}.json and .md")
    elif args.out:
        args.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        print(f"Saved runner check (not an eval result) to {args.out}")


if __name__ == "__main__":
    main()
