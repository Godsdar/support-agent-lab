"""Langfuse export of an eval run, against a fake client (the live check is scripts/langfuse_check.py)."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from evals.langfuse_export import export_run, item_id
from evals.run import Case


@dataclass
class FakeLangfuse:
    datasets: dict[str, list[Any]] = field(default_factory=dict)
    scores: list[dict[str, Any]] = field(default_factory=list)
    experiment: dict[str, Any] = field(default_factory=dict)
    flushed: bool = False

    def get_dataset(self, name: str) -> Any:
        if name not in self.datasets:
            raise LookupError(name)
        return SimpleNamespace(items=self.datasets[name])

    def create_dataset(self, *, name: str, **_: Any) -> None:
        self.datasets[name] = []

    def create_dataset_item(self, *, dataset_name: str, id: str, **kwargs: Any) -> None:
        items = [i for i in self.datasets[dataset_name] if i.id != id]
        self.datasets[dataset_name] = [*items, SimpleNamespace(id=id, **kwargs)]

    def run_experiment(
        self, *, data: list[Any], task: Any, evaluators: list[Any], run_evaluators: list[Any], **kw: Any
    ):
        outputs = [task(item=item) for item in data]
        self.experiment = {
            "run_name": kw["run_name"],
            "items": {
                item.id: [e.name for ev in evaluators for e in ev(output=out)]
                for item, out in zip(data, outputs, strict=True)
            },
            "run_scores": {e.name: e.value for ev in run_evaluators for e in ev(item_results=[])},
        }
        return SimpleNamespace(experiment_id="exp-1", experiment_url="http://lf/exp-1")

    def create_score(self, **kwargs: Any) -> None:
        self.scores.append(kwargs)

    def flush(self) -> None:
        self.flushed = True


def case(cid: str, answerable: bool = True) -> Case:
    return Case(
        id=cid,
        question=f"question {cid}?",
        answerable=answerable,
        relevant=["doc#a"] if answerable else [],
        must_include=["24 hours"] if answerable else [],
        reference_answer="ref",
        expected_tools=["search_knowledge_base"],
        tags=["single-hop"],
        difficulty="easy",
    )


def row(cid: str, trace_id: str, must_include: bool | None) -> dict[str, Any]:
    return {
        "id": cid,
        "answer": "Keys are kept for 24 hours.",
        "answerable_pred": True,
        "tools_called": ["search_knowledge_base"],
        "error": None,
        "trace_id": trace_id,
        "structured_output_valid": True,
        "tool_selection_ok": True,
        "abstention_ok": True,
        "must_include_hit": must_include,
        "citation_validity": 1.0,
        "citation_relevance": None,
        "judge": {"verdict": "pass", "score": 5, "reason": "ok", "unsupported_claims": []},
    }


def report() -> dict[str, Any]:
    answers = {
        k: 1.0
        for k in (
            "structured_output_valid",
            "citation_validity",
            "must_include_rate",
            "tool_selection_accuracy",
            "abstention_accuracy",
            "judge_pass_rate",
        )
    }
    return {
        "run_id": "run-1",
        "dataset": {"name": "kb-qa", "version": "v1", "sha256": "abc", "cases": 2},
        "provider": {"agent": "mock", "agent_model": "m", "judge": "mock", "judge_model": "m"},
        "agent_store": "pgvector",
        "retrieval": {
            "by_mode": {"hybrid": {"recall_at_k": 0.9, "mrr": 0.8}},
            "qdrant_by_mode": {"hybrid": {"recall_at_k": 0.88, "mrr": 0.79}},
        },
        "answers": {**answers, "judge_mean_score": 4.5},
        "gate": {"passed": True, "profile": "ci"},
        "cases": [row("c1", "t" * 32, True), row("c2", "u" * 32, None)],
    }


def test_export_creates_dataset_experiment_and_trace_scores() -> None:
    lf = FakeLangfuse()
    summary = export_run(lf, report(), [case("c1"), case("c2", answerable=False)])  # type: ignore[arg-type]

    assert summary == {
        "dataset": "kb-qa-v1",
        "items": 2,
        "experiment_id": "exp-1",
        "experiment_url": "http://lf/exp-1",
        "scored_traces": 2,
    }
    assert [i.id for i in lf.datasets["kb-qa-v1"]] == [item_id("kb-qa-v1", "c1"), item_id("kb-qa-v1", "c2")]
    assert lf.experiment["run_name"] == "run-1"
    c1 = lf.experiment["items"]["kb-qa-v1:c1"]
    assert {"judge_score", "judge_pass", "key_facts_present", "citation_validity"} <= set(c1)
    assert "citation_relevance" not in c1  # None values are skipped, not sent as 0
    assert "key_facts_present" not in lf.experiment["items"]["kb-qa-v1:c2"]
    assert lf.experiment["run_scores"]["release_gate_passed"] == 1.0
    assert lf.experiment["run_scores"]["qdrant_hybrid_mrr"] == 0.79
    traced = {s["trace_id"] for s in lf.scores}
    assert traced == {"t" * 32, "u" * 32} and lf.flushed


def test_export_reuses_an_existing_dataset_and_upserts_items() -> None:
    lf = FakeLangfuse()
    export_run(lf, report(), [case("c1"), case("c2")])  # type: ignore[arg-type]
    export_run(lf, report(), [case("c1"), case("c2")])  # type: ignore[arg-type]
    assert len(lf.datasets["kb-qa-v1"]) == 2
