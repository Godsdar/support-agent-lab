"""Record an eval run in Langfuse: dataset, experiment run, per-case and run-level scores.

The harness computes every metric itself (so the release gate works offline and
in CI without Langfuse); this module mirrors the finished run into Langfuse:

1. the eval set becomes a Langfuse dataset (``kb-qa-v1``), one item per case,
   upserted by a stable id, with the reference answer as expected output;
2. the run becomes an experiment on that dataset (run name = eval run id) via
   ``Langfuse.run_experiment``: each item's output is the agent's answer, and the
   item evaluators attach the harness's scores (LLM-judge verdict and score, key
   facts, citation validity, abstention, tool selection, schema validity);
3. run-level scores hold the aggregate metrics and whether the gate passed;
4. the same per-case scores are attached to each case's agent trace (the
   ``eval <case>`` traces with the LangGraph, tool and retrieval spans), so a bad
   score leads straight to the trace that produced it.

Experiments of successive runs on the same dataset can then be compared in the
Langfuse UI.
"""

from __future__ import annotations

import logging
from typing import Any

from langfuse import Evaluation, Langfuse

log = logging.getLogger(__name__)

CASE_SCORES: tuple[tuple[str, str], ...] = (
    # (score name, row key) - booleans become 0/1 numeric scores
    ("structured_output_valid", "structured_output_valid"),
    ("tool_selection_ok", "tool_selection_ok"),
    ("abstention_ok", "abstention_ok"),
    ("key_facts_present", "must_include_hit"),
    ("citation_validity", "citation_validity"),
    ("citation_relevance", "citation_relevance"),
)
RUN_SCORES = (
    "structured_output_valid",
    "citation_validity",
    "must_include_rate",
    "tool_selection_accuracy",
    "abstention_accuracy",
    "judge_pass_rate",
    "judge_mean_score",
)


def item_id(dataset_name: str, case_id: str) -> str:
    # Langfuse dataset item ids are global per project, so the dataset name is part of the id.
    return f"{dataset_name}:{case_id}"


def case_evaluations(row: dict[str, Any]) -> list[Evaluation]:
    judge = row["judge"]
    evaluations = [
        Evaluation(name="judge_score", value=float(judge["score"]), comment=judge["reason"]),
        Evaluation(name="judge_pass", value=1.0 if judge["verdict"] == "pass" else 0.0, comment=judge["verdict"]),
    ]
    for name, key in CASE_SCORES:
        value = row.get(key)
        if value is not None:  # e.g. no key facts to check for an unanswerable case
            evaluations.append(Evaluation(name=name, value=float(value)))
    return evaluations


def export_run(langfuse: Langfuse, report: dict[str, Any], cases: list[Any]) -> dict[str, Any]:
    dataset = report["dataset"]
    dataset_name = f"{dataset['name']}-{dataset['version']}"
    rows = {c["id"]: c for c in report["cases"]}

    try:
        langfuse.get_dataset(dataset_name)
    except Exception:  # not found: the SDK raises the API's NotFoundError
        langfuse.create_dataset(
            name=dataset_name,
            description="Support-agent eval set: questions about the synthetic Quokka Cloud handbook.",
            metadata={"source": f"backend/evals/datasets/{dataset['name']}/{dataset['version']}.jsonl"},
        )
    for case in cases:
        langfuse.create_dataset_item(
            dataset_name=dataset_name,
            id=item_id(dataset_name, case.id),
            input={"question": case.question},
            expected_output={
                "answerable": case.answerable,
                "reference_answer": case.reference_answer,
                "must_include": case.must_include,
                "relevant_sections": case.relevant,
                "expected_tools": case.expected_tools,
            },
            metadata={"case_id": case.id, "tags": case.tags, "difficulty": case.difficulty},
        )
    items = langfuse.get_dataset(dataset_name).items
    by_item = {item_id(dataset_name, cid): row for cid, row in rows.items()}

    def task(*, item: Any, **_: Any) -> dict[str, Any]:
        row = by_item[item.id]
        return {
            "answer": row["answer"],
            "answerable": row["answerable_pred"],
            "tools_called": row["tools_called"],
            "error": row["error"],
            "agent_trace_id": row.get("trace_id"),
            "_case_id": row["id"],
        }

    def evaluator(*, output: dict[str, Any], **_: Any) -> list[Evaluation]:
        return case_evaluations(rows[output["_case_id"]])

    def run_evaluator(**_: Any) -> list[Evaluation]:
        answers = report["answers"]
        out = [Evaluation(name=f"avg_{name}", value=float(answers[name])) for name in RUN_SCORES]
        hybrid = report["retrieval"].get("by_mode", {}).get("hybrid")
        if hybrid:
            out += [
                Evaluation(name="pgvector_hybrid_recall_at_k", value=float(hybrid["recall_at_k"])),
                Evaluation(name="pgvector_hybrid_mrr", value=float(hybrid["mrr"])),
            ]
        qdrant = (report["retrieval"].get("qdrant_by_mode") or {}).get("hybrid")
        if qdrant:
            out += [
                Evaluation(name="qdrant_hybrid_recall_at_k", value=float(qdrant["recall_at_k"])),
                Evaluation(name="qdrant_hybrid_mrr", value=float(qdrant["mrr"])),
            ]
        gate = report["gate"]
        out.append(
            Evaluation(name="release_gate_passed", value=1.0 if gate["passed"] else 0.0, comment=gate["profile"])
        )
        return out

    provider = report["provider"]
    result = langfuse.run_experiment(
        name="support-agent eval",
        run_name=report["run_id"],
        description=f"agent {provider['agent']}/{provider['agent_model']}, judge {provider['judge']}/"
        f"{provider['judge_model']}, store {report.get('agent_store', 'pgvector')}",
        data=items,
        task=task,
        evaluators=[evaluator],
        run_evaluators=[run_evaluator],
        metadata={
            "agent": f"{provider['agent']}/{provider['agent_model']}",
            "judge": f"{provider['judge']}/{provider['judge_model']}",
            "agent_store": str(report.get("agent_store", "pgvector")),
            "dataset_sha256": dataset["sha256"],
            "gate": "passed" if report["gate"]["passed"] else "failed",
        },
        max_concurrency=8,
    )

    # The same scores on the agent traces themselves.
    traced = 0
    for row in report["cases"]:
        trace_id = row.get("trace_id")
        if not trace_id:
            continue
        for evaluation in case_evaluations(row):
            langfuse.create_score(
                trace_id=trace_id,
                name=evaluation.name,
                value=evaluation.value,
                comment=evaluation.comment,
                metadata={"eval_run_id": report["run_id"]},
            )
        traced += 1
    langfuse.flush()
    summary = {
        "dataset": dataset_name,
        "items": len(items),
        "experiment_id": result.experiment_id,
        "experiment_url": result.experiment_url,
        "scored_traces": traced,
    }
    log.info("Langfuse: %s", summary)
    return summary
