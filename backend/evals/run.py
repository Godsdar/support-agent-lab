"""Eval harness and CI release gate.

    uv run python -m evals.run                         # offline: mock agent + heuristic judge (CI)
    uv run python -m evals.run --agent anthropic --judge anthropic --profile live

Stages:
1. retrieval: recall@k, MRR, hit rate and nDCG@k for vector, keyword and hybrid search;
2. agent: every case runs through the full tool-calling agent (hybrid retrieval);
   checks schema validity, citation validity, key facts, tool selection, abstention;
3. judge: LLM-as-judge verdict per case, plus judge agreement with human labels;
4. gate: thresholds for the chosen profile and regression checks against the
   committed baseline. Exit code 1 when the gate fails.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Link

from app.agent.graph import AgentRun, collect
from app.agent.service import answer_question
from app.config import get_settings
from app.db import get_sessionmaker, init_db
from app.ingest.pipeline import ingest_corpus
from app.llm.factory import build_provider
from app.retrieval.embeddings import get_embedder
from app.retrieval.qdrant_store import get_qdrant_index
from app.retrieval.search import Retriever
from app.schemas import RetrievalMode, VectorStore
from app.tracing import configure_tracing, flush_tracing, get_langfuse, tracer
from evals import metrics
from evals.judge import build_judge_input, judge
from evals.report import render_markdown

EVALS_DIR = Path(__file__).resolve().parent
MODES: tuple[RetrievalMode, ...] = ("vector", "keyword", "hybrid")


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    answerable: bool
    relevant: list[str]
    must_include: list[str]
    reference_answer: str
    expected_tools: list[str]
    tags: list[str]
    difficulty: str


def load_cases(path: Path) -> tuple[list[Case], str]:
    raw = path.read_bytes()
    cases = [Case(**json.loads(line)) for line in raw.decode().splitlines() if line.strip()]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate case ids in {path}")
    return cases, hashlib.sha256(raw).hexdigest()


# ------------------------------------------------------------------ stages
async def eval_retrieval(
    cases: list[Case], k: int, store: VectorStore = "pgvector"
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, Any]]]:
    per_case: dict[str, dict[str, Any]] = {}
    by_mode: dict[str, dict[str, list[float]]] = {m: {"recall": [], "rr": [], "hit": [], "ndcg": []} for m in MODES}
    async with get_sessionmaker()() as session:
        search = get_qdrant_index().search if store == "qdrant" else Retriever(session, get_embedder()).search
        for case in (c for c in cases if c.answerable):
            relevant = set(case.relevant)
            per_case[case.id] = {}
            for mode in MODES:
                hits = await search(case.question, mode=mode, top_k=k)
                units = metrics.to_units(h.chunk_id for h in hits)
                row = {
                    "recall": metrics.recall_at_k(units, relevant, k),
                    "rr": metrics.reciprocal_rank(units, relevant, k),
                    "hit": metrics.hit_at_k(units, relevant, k),
                    "ndcg": metrics.ndcg_at_k(units, relevant, k),
                }
                for name, value in row.items():
                    by_mode[mode][name].append(value)
                per_case[case.id][mode] = {
                    "recall": round(row["recall"], 4),
                    "rr": round(row["rr"], 4),
                    "top": units[:k],
                }
    summary = {
        mode: {
            "recall_at_k": metrics.mean(v["recall"]),
            "mrr": metrics.mean(v["rr"]),
            "hit_rate": metrics.mean(v["hit"]),
            "ndcg_at_k": metrics.mean(v["ndcg"]),
        }
        for mode, v in by_mode.items()
    }
    return summary, per_case


async def run_case(case: Case, provider: Any, k: int, store: VectorStore) -> AgentRun:
    async with get_sessionmaker()() as session:
        return await collect(
            answer_question(case.question, session=session, provider=provider, mode="hybrid", top_k=k, store=store)
        )


def score_case(case: Case, run: AgentRun) -> dict[str, Any]:
    answer = run.answer
    tools_called = sorted({t.name for t in run.tool_calls})
    row: dict[str, Any] = {
        "structured_output_valid": answer is not None and run.error is None,
        "tools_called": tools_called,
        "tool_selection_ok": set(case.expected_tools) <= set(tools_called),
        "latency_ms": run.latency_ms,
        "input_tokens": run.usage.input_tokens,
        "output_tokens": run.usage.output_tokens,
        "turns": run.turns,
        "error": run.error,
        "answer": answer.answer if answer else "",
        "answerable_pred": answer.answerable if answer else None,
        "invalid_citations": run.invalid_citations,
    }
    raw_citations = len(answer.citations) + len(run.invalid_citations) if answer else 0
    row["citation_validity"] = (
        None if raw_citations == 0 else (raw_citations - len(run.invalid_citations)) / raw_citations
    )
    row["abstention_ok"] = answer is not None and answer.answerable == case.answerable
    if case.answerable and answer is not None:
        text = answer.answer.lower()
        row["must_include_hit"] = all(s.lower() in text for s in case.must_include)
        cited_units = {f"{c.doc_id}#{c.section}" for c in answer.citations}
        row["citation_relevance"] = (len(cited_units & set(case.relevant)) / len(cited_units)) if cited_units else 0.0
    else:
        row["must_include_hit"] = None
        row["citation_relevance"] = None
    return row


async def eval_agent(
    cases: list[Case], agent: Any, judge_provider: Any, k: int, concurrency: int, store: VectorStore = "pgvector"
) -> dict[str, dict[str, Any]]:
    semaphore = asyncio.Semaphore(concurrency)
    results: dict[str, dict[str, Any]] = {}
    # Each case is its own trace (one Langfuse trace per question), linked to the eval.run span.
    run_link = [Link(trace.get_current_span().get_span_context())]

    async def one(case: Case) -> None:
        async with semaphore:
            with tracer.start_as_current_span("eval.case", context=Context(), links=run_link) as span:
                span.set_attribute("eval.case_id", case.id)
                span.set_attribute("langfuse.trace.name", f"eval {case.id}")
                span.set_attribute("langfuse.trace.tags", ["eval", *case.tags])
                span.set_attribute("langfuse.observation.input", case.question)
                run = await run_case(case, agent, k, store)
                row = score_case(case, run)
                row["trace_id"] = run.trace_id
                span.set_attribute("langfuse.observation.output", row["answer"] or (run.error or ""))
                cited = []
                if run.answer is not None:
                    cited = [
                        {"chunk_id": c.chunk_id, "text": run.retrieved[c.chunk_id].text}
                        for c in run.answer.citations
                        if c.chunk_id in run.retrieved
                    ]
                payload = build_judge_input(
                    question=case.question,
                    reference_answer=case.reference_answer,
                    candidate_answer=row["answer"],
                    must_include=case.must_include,
                    answerable=case.answerable,
                    candidate_answerable=row["answerable_pred"],
                    cited_sources=cited,
                )
                verdict, usage = await judge(judge_provider, payload)
                row["judge"] = {
                    "verdict": verdict.verdict,
                    "score": verdict.score,
                    "reason": verdict.reasoning,
                    "unsupported_claims": verdict.unsupported_claims,
                }
                row["judge_tokens"] = usage.input_tokens + usage.output_tokens
                span.set_attribute("eval.judge_verdict", verdict.verdict)
                results[case.id] = row

    await asyncio.gather(*(one(c) for c in cases))
    return results


async def eval_judge_calibration(path: Path, judge_provider: Any) -> dict[str, Any]:
    text = await asyncio.to_thread(path.read_text)
    items = [json.loads(line) for line in text.splitlines() if line.strip()]
    human, predicted, disagreements = [], [], []
    for item in items:
        payload = build_judge_input(
            question=item["question"],
            reference_answer=item["reference_answer"],
            candidate_answer=item["candidate_answer"],
        )
        verdict, _ = await judge(judge_provider, payload)
        human.append(item["human_label"])
        predicted.append(verdict.verdict)
        if verdict.verdict != item["human_label"]:
            disagreements.append(
                {"id": item["id"], "human": item["human_label"], "judge": verdict.verdict, "note": item.get("note", "")}
            )
    agreement = sum(h == p for h, p in zip(human, predicted, strict=True)) / len(items) if items else 0.0
    return {
        "n": len(items),
        "agreement": round(agreement, 4),
        "cohen_kappa": metrics.cohen_kappa(human, predicted),
        "disagreements": disagreements,
    }


# -------------------------------------------------------------------- gate
def lookup(report: dict[str, Any], dotted: str) -> float | None:
    node: Any = report
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return float(node) if isinstance(node, int | float) else None


def apply_gate(
    report: dict[str, Any], thresholds: dict[str, Any], profile: str, baseline: dict[str, Any] | None
) -> dict[str, Any]:
    checks = []
    ops = {">=": lambda v, t: v >= t, "<=": lambda v, t: v <= t, "==": lambda v, t: v == t}
    for rule in thresholds["profiles"][profile]:
        value = lookup(report, rule["metric"])
        passed = value is not None and ops[rule["op"]](value, rule["threshold"])
        checks.append(
            {"name": rule["metric"], "value": value, "op": rule["op"], "threshold": rule["threshold"], "passed": passed}
        )
    regressions, note = [], None
    tolerance = thresholds.get("regression_tolerance", 0.03)
    if baseline is None:
        note = "no baseline for this profile; regression check skipped"
    elif baseline.get("dataset_sha256") != report["dataset"]["sha256"]:
        note = "dataset changed since the baseline; run with --update-baseline after review"
    else:
        for metric in thresholds.get("regression_metrics", []):
            value, base = lookup(report, metric), lookup(baseline["metrics"], metric)
            if value is None or base is None:
                continue
            passed = value >= base - tolerance
            regressions.append(
                {"name": metric, "value": value, "baseline": base, "tolerance": tolerance, "passed": passed}
            )
    passed = all(c["passed"] for c in checks) and all(r["passed"] for r in regressions)
    return {"profile": profile, "passed": passed, "checks": checks, "regressions": regressions, "note": note}


def baseline_snapshot(report: dict[str, Any], metric_names: list[str]) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    for name in metric_names:
        value = lookup(report, name)
        if value is None:
            continue
        node = snapshot
        *parents, leaf = name.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[leaf] = value
    return {"dataset_sha256": report["dataset"]["sha256"], "run_id": report["run_id"], "metrics": snapshot}


# --------------------------------------------------------------------- main
async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=EVALS_DIR / "datasets" / "kb-qa" / "v1.jsonl")
    parser.add_argument("--calibration", type=Path, default=EVALS_DIR / "datasets" / "judge-calibration" / "v1.jsonl")
    parser.add_argument("--agent", choices=["mock", "anthropic"], default=None, help="default: LLM_PROVIDER")
    parser.add_argument("--judge", choices=["mock", "anthropic"], default=None, help="default: JUDGE_PROVIDER")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument(
        "--stores",
        default="pgvector,qdrant",
        help="vector stores to evaluate retrieval on (comma-separated; qdrant needs a running Qdrant)",
    )
    parser.add_argument("--agent-store", choices=["pgvector", "qdrant"], default=None, help="default: VECTOR_STORE")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--profile", default=None, help="threshold profile; default: ci for mock agents, live otherwise"
    )
    parser.add_argument("--thresholds", type=Path, default=EVALS_DIR / "thresholds.yaml")
    parser.add_argument("--baseline", type=Path, default=EVALS_DIR / "baseline.json")
    parser.add_argument("--update-baseline", action="store_true", help="write this run's metrics as the new baseline")
    parser.add_argument("--out", type=Path, default=None, help="report directory (default: EVAL_REPORTS_DIR)")
    parser.add_argument(
        "--no-langfuse", action="store_true", help="do not record the run in Langfuse even when keys are set"
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_tracing(settings)
    agent = build_provider(args.agent or settings.llm_provider)
    judge_provider = build_provider(args.judge or settings.judge_provider, model=settings.judge_model)
    profile = args.profile or ("ci" if agent.name == "mock" else "live")
    out_dir = args.out or settings.eval_reports_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    thresholds = yaml.safe_load(args.thresholds.read_text())
    cases, sha = load_cases(args.dataset)
    stores = [x.strip() for x in args.stores.split(",") if x.strip()]
    if unknown := set(stores) - {"pgvector", "qdrant"}:
        parser.error(f"unknown stores: {', '.join(sorted(unknown))}")
    agent_store: VectorStore = args.agent_store or settings.vector_store

    started = time.perf_counter()
    with tracer.start_as_current_span("eval.run") as span:
        await init_db()
        async with get_sessionmaker()() as session:
            await ingest_corpus(session, settings.kb_dir, get_embedder())
            if "qdrant" in stores or agent_store == "qdrant":
                await get_qdrant_index().sync_from_db(session)
        retrieval: dict[str, Any] = {}
        retrieval_cases: dict[str, dict[str, Any]] = {}
        if "pgvector" in stores:
            retrieval, retrieval_cases = await eval_retrieval(cases, args.k, "pgvector")
        qdrant_retrieval: dict[str, Any] | None = None
        if "qdrant" in stores:
            qdrant_retrieval, qdrant_cases = await eval_retrieval(cases, args.k, "qdrant")
            for case_id, row in qdrant_cases.items():
                retrieval_cases.setdefault(case_id, {})["qdrant"] = row
        rows = await eval_agent(cases, agent, judge_provider, args.k, args.concurrency, agent_store)
        calibration = await eval_judge_calibration(args.calibration, judge_provider)
        span.set_attribute("eval.cases", len(cases))

    def rate(key: str, subset: list[str] | None = None) -> float:
        values = [rows[c.id][key] for c in cases if (subset is None or c.id in subset) and rows[c.id][key] is not None]
        return metrics.mean(float(v) for v in values)

    latencies = [rows[c.id]["latency_ms"] for c in cases]
    judge_scores = [rows[c.id]["judge"]["score"] for c in cases]
    answers = {
        "structured_output_valid": rate("structured_output_valid"),
        "citation_validity": rate("citation_validity"),
        "citation_relevance": rate("citation_relevance"),
        "must_include_rate": rate("must_include_hit"),
        "tool_selection_accuracy": rate("tool_selection_ok"),
        "abstention_accuracy": rate("abstention_ok"),
        "judge_pass_rate": metrics.mean(1.0 if rows[c.id]["judge"]["verdict"] == "pass" else 0.0 for c in cases),
        "judge_mean_score": metrics.mean(judge_scores),
        "latency_ms_p50": metrics.percentile(latencies, 50),
        "latency_ms_p95": metrics.percentile(latencies, 95),
        "input_tokens": sum(rows[c.id]["input_tokens"] for c in cases),
        "output_tokens": sum(rows[c.id]["output_tokens"] for c in cases),
    }
    by_tag: dict[str, dict[str, float]] = {}
    for tag in sorted({t for c in cases for t in c.tags}):
        ids = [c.id for c in cases if tag in c.tags]
        by_tag[tag] = {
            "n": len(ids),
            "judge_pass_rate": metrics.mean(1.0 if rows[i]["judge"]["verdict"] == "pass" else 0.0 for i in ids),
        }

    now = datetime.now(UTC)
    report: dict[str, Any] = {
        "run_id": f"{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}",
        "created_at": now.isoformat(timespec="seconds"),
        "dataset": {"name": args.dataset.parent.name, "version": args.dataset.stem, "sha256": sha, "cases": len(cases)},
        "provider": {
            "agent": agent.name,
            "agent_model": agent.model,
            "judge": judge_provider.name,
            "judge_model": judge_provider.model,
        },
        "embedding_model": get_embedder().name,
        "agent_store": agent_store,
        "retrieval": {
            "k": args.k,
            "evaluated_cases": len(retrieval_cases),
            "by_mode": retrieval,  # pgvector
            **({"qdrant_by_mode": qdrant_retrieval} if qdrant_retrieval is not None else {}),
        },
        "answers": answers,
        "by_tag": by_tag,
        "judge_calibration": calibration,
        "duration_s": round(time.perf_counter() - started, 1),
        "cases": [
            {
                "id": c.id,
                "question": c.question,
                "tags": c.tags,
                "answerable": c.answerable,
                "retrieval": retrieval_cases.get(c.id, {}),
                **rows[c.id],
                "passed": rows[c.id]["judge"]["verdict"] == "pass" and rows[c.id]["structured_output_valid"],
            }
            for c in cases
        ],
    }
    baselines = json.loads(args.baseline.read_text()) if args.baseline.is_file() else {}
    report["gate"] = apply_gate(report, thresholds, profile, baselines.get(profile))

    if args.update_baseline:
        baselines[profile] = baseline_snapshot(report, thresholds.get("regression_metrics", []))
        args.baseline.write_text(json.dumps(baselines, indent=2) + "\n")

    langfuse = None if args.no_langfuse else get_langfuse()
    if langfuse is not None:
        from evals.langfuse_export import export_run

        try:
            report["langfuse"] = await asyncio.to_thread(export_run, langfuse, report, cases)
        except Exception as exc:  # Langfuse being down must not change the gate result
            report["langfuse"] = {"error": f"{type(exc).__name__}: {exc}"}
    flush_tracing()

    text = json.dumps(report, indent=2)
    (out_dir / f"{report['run_id']}.json").write_text(text)
    (out_dir / "latest.json").write_text(text)
    markdown = render_markdown(report)
    (out_dir / "latest.md").write_text(markdown)
    print(markdown)
    return 0 if report["gate"]["passed"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
