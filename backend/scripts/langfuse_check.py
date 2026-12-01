"""Check that an eval run actually arrived in Langfuse: traces, spans, scores and the experiment.

    LANGFUSE_PUBLIC_KEY=... LANGFUSE_SECRET_KEY=... uv run python scripts/langfuse_check.py [report.json]

Reads the eval report (default: evals/reports/latest.json), then asks the
Langfuse API for what the run should have produced:

* every case's agent trace with the agent's spans: ``eval.case``, ``agent.run``
  (Langfuse type AGENT, from ``gen_ai.operation.name=invoke_agent``), a ``chat``
  GENERATION with model and token usage, the ``search_knowledge_base`` TOOL
  observation and ``retrieval.search``;
* the harness scores on those traces (``judge_score``, ``judge_pass``, ...);
* the experiment on the ``kb-qa-v1`` dataset with one item per case.

Ingestion is asynchronous (web -> queue -> worker -> ClickHouse), so it polls
for up to a minute. Exit code 1 if anything is missing.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from langfuse import Langfuse

from app.config import get_settings

EXPECTED_SPANS = {
    ("eval.case", "SPAN"),
    ("agent.run", "AGENT"),
    ("search_knowledge_base", "TOOL"),
    ("retrieval.search", "SPAN"),
}
EXPECTED_SCORES = {"judge_score", "judge_pass", "structured_output_valid", "tool_selection_ok"}


def poll(check: Any, timeout_s: float = 60.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while True:
        result = check()
        if result or time.monotonic() > deadline:
            return result
        time.sleep(3)


def main(argv: list[str]) -> int:
    report_path = Path(argv[0]) if argv else Path(__file__).resolve().parents[1] / "evals" / "reports" / "latest.json"
    report = json.loads(report_path.read_text())
    lf_info = report.get("langfuse")
    if not lf_info or "error" in lf_info:
        print(f"report {report['run_id']} has no Langfuse export: {lf_info}")
        return 1
    s = get_settings()
    assert s.langfuse_secret_key is not None, "set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY"
    langfuse = Langfuse(
        public_key=s.langfuse_public_key,
        secret_key=s.langfuse_secret_key.get_secret_value(),
        base_url=s.langfuse_base_url,
        tracing_enabled=False,
    )
    failures: list[str] = []
    cases = [c for c in report["cases"] if c.get("trace_id")]
    print(f"run {report['run_id']}: {len(cases)} cases with trace ids, Langfuse at {s.langfuse_base_url}")

    def observations(trace_id: str) -> list[Any]:
        return list(
            langfuse.api.observations.get_many(trace_id=trace_id, fields="core,basic,usage,model", limit=100).data
        )

    def has_spans(obs: list[Any]) -> bool:
        kinds = {(x.name, x.type) for x in obs}
        generations = [x for x in obs if x.type == "GENERATION"]
        return EXPECTED_SPANS <= kinds and bool(generations) and all(g.model and g.usage_details for g in generations)

    complete = 0
    for i, case in enumerate(cases):
        # Wait for ingestion on the first trace only; by then the rest has arrived too.
        timeout = 60.0 if i == 0 else 0.0
        obs = poll(lambda c=case: (o := observations(c["trace_id"])) and has_spans(o) and o, timeout)
        if not obs:
            failures.append(f"{case['id']}: spans missing in trace {case['trace_id']}")
            continue
        if i == 0:
            chat = next(x for x in obs if x.type == "GENERATION")
            kinds = sorted({f"{x.name} ({x.type})" for x in obs})
            print(f"  sample trace {case['trace_id']}: {', '.join(kinds)}")
            print(f"  generation: model={chat.model} usage={chat.usage_details}")
        scores = poll(lambda c=case: list(langfuse.api.scores.get_many(trace_id=c["trace_id"], limit=50).data), timeout)
        missing = EXPECTED_SCORES - {x.name for x in scores}
        if missing:
            failures.append(f"{case['id']}: scores missing on trace: {sorted(missing)}")
            continue
        complete += 1
    print(f"  traces with all spans and scores: {complete}/{len(cases)}")

    since = datetime.fromisoformat(report["created_at"]) - timedelta(hours=1)

    def items() -> list[Any]:
        page = langfuse.api.experiments.list_items(
            from_start_time=since, experiment_id=lf_info["experiment_id"], limit=100
        )
        return list(page.data)

    found = poll(lambda: (x := items()) and len(x) >= len(report["cases"]) and x)
    count = len(found or items())
    print(f"  experiment {lf_info['experiment_id']} on dataset {lf_info['dataset']}: {count} items")
    if count < len(report["cases"]):
        failures.append(f"experiment has {count} items, expected {len(report['cases'])}")
    run_scores = list(langfuse.api.scores.get_many(experiment_id=lf_info["experiment_id"], limit=100).data)
    run_names = sorted({x.name for x in run_scores})
    print(f"  experiment scores: {len(run_scores)} ({', '.join(run_names[:8])}{', ...' if len(run_names) > 8 else ''})")
    if "release_gate_passed" not in run_names:
        failures.append("run-level score release_gate_passed missing")

    print(f"checked at {datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC")
    if failures:
        print("FAILED:\n  " + "\n  ".join(failures))
        return 1
    print("OK: traces, scores and the experiment are in Langfuse")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
