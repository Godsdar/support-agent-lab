"""Release-gate logic, judge wiring and report rendering."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.schemas import Usage
from evals.judge import JudgeVerdict, build_judge_input, judge
from evals.report import render_markdown
from evals.run import apply_gate, baseline_snapshot, load_cases

THRESHOLDS = {
    "profiles": {
        "ci": [
            {"metric": "retrieval.by_mode.hybrid.recall_at_k", "op": ">=", "threshold": 0.8},
            {"metric": "answers.citation_validity", "op": "==", "threshold": 1.0},
        ]
    },
    "regression_tolerance": 0.03,
    "regression_metrics": ["retrieval.by_mode.hybrid.recall_at_k", "answers.judge_pass_rate"],
}


def report(recall: float = 0.9, citation: float = 1.0, judge_pass: float = 0.6, sha: str = "abc") -> dict[str, Any]:
    return {
        "run_id": "r1",
        "created_at": "now",
        "duration_s": 1.0,
        "dataset": {"name": "kb-qa", "version": "v1", "sha256": sha, "cases": 1},
        "provider": {"agent": "mock", "agent_model": "m", "judge": "mock", "judge_model": "m"},
        "embedding_model": "e",
        "retrieval": {
            "k": 5,
            "evaluated_cases": 1,
            "by_mode": {"hybrid": {"recall_at_k": recall, "mrr": 0.8, "hit_rate": 1.0, "ndcg_at_k": 0.8}},
        },
        "answers": {
            "structured_output_valid": 1.0,
            "citation_validity": citation,
            "citation_relevance": 1.0,
            "must_include_rate": 1.0,
            "tool_selection_accuracy": 1.0,
            "abstention_accuracy": 1.0,
            "judge_pass_rate": judge_pass,
            "judge_mean_score": 4.0,
            "latency_ms_p50": 1.0,
            "latency_ms_p95": 2.0,
            "input_tokens": 10,
            "output_tokens": 5,
        },
        "by_tag": {"single-hop": {"n": 1, "judge_pass_rate": 1.0}},
        "judge_calibration": {"n": 1, "agreement": 1.0, "cohen_kappa": 1.0, "disagreements": []},
        "cases": [
            {"id": "c1", "tags": ["single-hop"], "passed": False, "judge": {"score": 2, "reason": "missing | fact"}}
        ],
    }


def test_gate_passes_and_fails_on_thresholds() -> None:
    assert apply_gate(report(), THRESHOLDS, "ci", None)["passed"] is True
    failed = apply_gate(report(citation=0.9), THRESHOLDS, "ci", None)
    assert failed["passed"] is False
    assert [c["name"] for c in failed["checks"] if not c["passed"]] == ["answers.citation_validity"]


def test_gate_detects_regressions_against_baseline() -> None:
    baseline = baseline_snapshot(report(judge_pass=0.7), THRESHOLDS["regression_metrics"])
    assert baseline["metrics"]["answers"]["judge_pass_rate"] == 0.7
    ok = apply_gate(report(judge_pass=0.68), THRESHOLDS, "ci", baseline)  # within tolerance
    bad = apply_gate(report(judge_pass=0.6), THRESHOLDS, "ci", baseline)
    assert ok["passed"] and not bad["passed"]
    assert next(r for r in bad["regressions"] if not r["passed"])["name"] == "answers.judge_pass_rate"


def test_gate_skips_regressions_when_dataset_changed() -> None:
    baseline = baseline_snapshot(report(sha="old"), THRESHOLDS["regression_metrics"])
    gate = apply_gate(report(judge_pass=0.1, sha="new"), THRESHOLDS, "ci", baseline)
    assert gate["regressions"] == [] and "dataset changed" in gate["note"]


def test_missing_metric_fails_its_check() -> None:
    thresholds = {"profiles": {"ci": [{"metric": "answers.nonexistent", "op": ">=", "threshold": 0}]}}
    assert apply_gate(report(), thresholds, "ci", None)["passed"] is False


def test_load_cases_rejects_duplicate_ids(tmp_path: Path) -> None:
    line = json.dumps(
        {
            "id": "x",
            "question": "q",
            "answerable": True,
            "relevant": ["a#b"],
            "must_include": [],
            "reference_answer": "r",
            "expected_tools": [],
            "tags": [],
            "difficulty": "easy",
        }
    )
    path = tmp_path / "v1.jsonl"
    path.write_text(line + "\n" + line + "\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(path)


class StubJudge:
    name, model = "stub", "stub-1"

    def __init__(self, verdict: dict[str, Any]) -> None:
        self.verdict = verdict
        self.prompt = ""

    async def parse(
        self, *, system: str, messages: list[dict[str, Any]], output_model: Any, max_tokens: int | None = None
    ):
        self.prompt = messages[0]["content"]
        return output_model.model_validate(self.verdict), Usage(input_tokens=1, output_tokens=1)


async def test_judge_prompt_carries_inputs_and_verdict_follows_score() -> None:
    stub = StubJudge({"reasoning": "fine", "score": 4, "verdict": "fail", "unsupported_claims": []})
    payload = build_judge_input(
        question="Q?",
        reference_answer="24 hours",
        candidate_answer="a day (24 hours)",
        must_include=["24 hours"],
        cited_sources=[{"chunk_id": "c", "text": "t"}],
    )
    verdict, _ = await judge(stub, payload)
    assert isinstance(verdict, JudgeVerdict) and verdict.verdict == "pass"  # score 4 => pass under the rubric
    assert "<judge_input>" in stub.prompt and '"candidate_answer": "a day (24 hours)"' in stub.prompt


def test_markdown_report_renders_failures_and_escapes_pipes() -> None:
    gate = apply_gate(report(), THRESHOLDS, "ci", None)
    text = render_markdown({**report(), "gate": gate})
    assert "Release gate (ci): PASSED" in text and "| c1 |" in text and "missing / fact" in text
