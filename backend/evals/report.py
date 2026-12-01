"""Render an eval report as Markdown (for the CI job summary and the repo)."""

from __future__ import annotations

from typing import Any


def _pct(value: Any) -> str:
    return "n/a" if value is None else f"{value:.0%}" if isinstance(value, float) and value <= 1 else str(value)


def render_markdown(report: dict[str, Any]) -> str:
    gate = report["gate"]
    p = report["provider"]
    lines = [
        f"# Eval report `{report['run_id']}`",
        "",
        f"**Release gate ({gate['profile']}): {'PASSED' if gate['passed'] else 'FAILED'}**",
        "",
        f"- Dataset: `{report['dataset']['name']}/{report['dataset']['version']}` "
        f"({report['dataset']['cases']} cases, sha256 `{report['dataset']['sha256'][:12]}`)",
        f"- Agent: `{p['agent']}` / `{p['agent_model']}`; judge: `{p['judge']}` / `{p['judge_model']}`",
        f"- Embeddings: `{report['embedding_model']}`; agent searches `{report.get('agent_store', 'pgvector')}`; "
        f"duration {report['duration_s']} s",
    ]
    lf = report.get("langfuse")
    if lf:
        lines.append(
            f"- Langfuse: error `{lf['error']}`"
            if "error" in lf
            else f"- Langfuse: dataset `{lf['dataset']}`, experiment `{lf['experiment_id']}`, "
            f"{lf['scored_traces']} scored traces"
        )
    if p["agent"] == "mock":
        lines.append(
            "- Offline run: answers come from the deterministic extractive mock and verdicts from the heuristic "
            "judge. Retrieval metrics are real; answer metrics test the pipeline, not Claude."
        )
    r = report["retrieval"]
    lines += [
        "",
        f"## Retrieval (k={r['k']}, {r['evaluated_cases']} answerable cases)",
        "",
        "| Mode | Recall@k | MRR | Hit rate | nDCG@k |",
        "|---|---|---|---|---|",
    ]
    stores = [("pgvector", r.get("by_mode") or {}), ("qdrant", r.get("qdrant_by_mode") or {})]
    lines[-2:] = ["| Store | Mode | Recall@k | MRR | Hit rate | nDCG@k |", "|---|---|---|---|---|---|"]
    for store, by_mode in stores:
        for mode, m in by_mode.items():
            lines.append(
                f"| {store} | {mode} | {m['recall_at_k']:.3f} | {m['mrr']:.3f} | {m['hit_rate']:.3f} "
                f"| {m['ndcg_at_k']:.3f} |"
            )
    a = report["answers"]
    lines += ["", "## Answers", "", "| Metric | Value |", "|---|---|"]
    for key in (
        "structured_output_valid",
        "citation_validity",
        "citation_relevance",
        "must_include_rate",
        "tool_selection_accuracy",
        "abstention_accuracy",
        "judge_pass_rate",
    ):
        lines.append(f"| {key} | {_pct(a[key])} |")
    lines += [
        f"| judge_mean_score | {a['judge_mean_score']:.2f} / 5 |",
        f"| latency p50 / p95 | {a['latency_ms_p50']} ms / {a['latency_ms_p95']} ms |",
        f"| tokens in / out | {a['input_tokens']:,} / {a['output_tokens']:,} |",
    ]
    lines += ["", "| Tag | n | Judge pass rate |", "|---|---|---|"]
    for tag, t in report["by_tag"].items():
        lines.append(f"| {tag} | {t['n']} | {_pct(t['judge_pass_rate'])} |")
    c = report["judge_calibration"]
    lines += [
        "",
        f"## Judge calibration ({c['n']} human-labelled answers)",
        "",
        f"Agreement {_pct(c['agreement'])}, Cohen's kappa {c['cohen_kappa']:.2f}.",
    ]
    for d in c["disagreements"]:
        lines.append(f"- `{d['id']}`: human {d['human']}, judge {d['judge']} ({d['note']})")
    lines += ["", "## Gate checks", "", "| Check | Value | Rule | Result |", "|---|---|---|---|"]
    for chk in gate["checks"]:
        value = "missing" if chk["value"] is None else f"{chk['value']:.3f}"
        lines.append(
            f"| {chk['name']} | {value} | {chk['op']} {chk['threshold']} | {'pass' if chk['passed'] else 'FAIL'} |"
        )
    for reg in gate["regressions"]:
        lines.append(
            f"| regression: {reg['name']} | {reg['value']:.3f} | >= baseline {reg['baseline']:.3f} - "
            f"{reg['tolerance']} | {'pass' if reg['passed'] else 'FAIL'} |"
        )
    if gate.get("note"):
        lines += ["", f"_{gate['note']}_"]
    failed = [case for case in report["cases"] if not case["passed"]]
    if failed:
        lines += ["", f"## Failed cases ({len(failed)})", "", "| Case | Tags | Judge | Reason |", "|---|---|---|---|"]
        for case in failed:
            reason = case["judge"]["reason"].replace("|", "/")[:140]
            lines.append(f"| {case['id']} | {', '.join(case['tags'])} | {case['judge']['score']} | {reason} |")
    return "\n".join(lines) + "\n"
