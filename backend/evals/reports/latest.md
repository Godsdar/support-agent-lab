# Eval report `20261201T100229Z-5fa606`

**Release gate (ci): PASSED**

- Dataset: `kb-qa/v1` (30 cases, sha256 `f9fa06b61d21`)
- Agent: `mock` / `mock-extractive-v1`; judge: `mock` / `mock-extractive-v1`
- Embeddings: `BAAI/bge-small-en-v1.5`; agent searches `pgvector`; duration 1.1 s
- Offline run: answers come from the deterministic extractive mock and verdicts from the heuristic judge. Retrieval metrics are real; answer metrics test the pipeline, not Claude.

## Retrieval (k=5, 26 answerable cases)

| Store | Mode | Recall@k | MRR | Hit rate | nDCG@k |
|---|---|---|---|---|---|
| pgvector | vector | 0.923 | 0.837 | 0.962 | 0.838 |
| pgvector | keyword | 0.904 | 0.776 | 0.923 | 0.783 |
| pgvector | hybrid | 0.923 | 0.875 | 0.962 | 0.858 |
| qdrant | vector | 0.923 | 0.837 | 0.962 | 0.838 |
| qdrant | keyword | 0.872 | 0.809 | 0.923 | 0.787 |
| qdrant | hybrid | 0.929 | 0.885 | 0.962 | 0.871 |

## Answers

| Metric | Value |
|---|---|
| structured_output_valid | 100% |
| citation_validity | 100% |
| citation_relevance | 58% |
| must_include_rate | 50% |
| tool_selection_accuracy | 100% |
| abstention_accuracy | 97% |
| judge_pass_rate | 53% |
| judge_mean_score | 3.53 / 5 |
| latency p50 / p95 | 16.4 ms / 37.1 ms |
| tokens in / out | 61,859 / 9,093 |

| Tag | n | Judge pass rate |
|---|---|---|
| calculation | 3 | 100% |
| keyword | 5 | 80% |
| multi-hop | 6 | 17% |
| paraphrase | 10 | 40% |
| single-hop | 17 | 53% |
| unanswerable | 4 | 75% |

## Judge calibration (12 human-labelled answers)

Agreement 75%, Cohen's kappa 0.50.
- `cal-03`: human pass, judge fail (Both facts correct (15 minutes, 5 business days) expressed with different words.)
- `cal-04`: human pass, judge fail (Correct allowance and price ($0.05/GB), paraphrased.)
- `cal-05`: human pass, judge fail (Correct uptime and credit percentage.)

## Gate checks

| Check | Value | Rule | Result |
|---|---|---|---|
| retrieval.by_mode.hybrid.recall_at_k | 0.923 | >= 0.85 | pass |
| retrieval.by_mode.hybrid.mrr | 0.875 | >= 0.75 | pass |
| retrieval.qdrant_by_mode.hybrid.recall_at_k | 0.929 | >= 0.85 | pass |
| retrieval.qdrant_by_mode.hybrid.mrr | 0.885 | >= 0.75 | pass |
| answers.structured_output_valid | 1.000 | == 1.0 | pass |
| answers.citation_validity | 1.000 | == 1.0 | pass |
| answers.tool_selection_accuracy | 1.000 | == 1.0 | pass |
| answers.abstention_accuracy | 0.967 | >= 0.9 | pass |
| answers.must_include_rate | 0.500 | >= 0.45 | pass |
| answers.judge_pass_rate | 0.533 | >= 0.5 | pass |
| judge_calibration.agreement | 0.750 | >= 0.7 | pass |
| regression: retrieval.by_mode.hybrid.recall_at_k | 0.923 | >= baseline 0.923 - 0.03 | pass |
| regression: retrieval.by_mode.hybrid.mrr | 0.875 | >= baseline 0.875 - 0.03 | pass |
| regression: retrieval.by_mode.hybrid.ndcg_at_k | 0.858 | >= baseline 0.858 - 0.03 | pass |
| regression: answers.must_include_rate | 0.500 | >= baseline 0.500 - 0.03 | pass |
| regression: answers.abstention_accuracy | 0.967 | >= baseline 0.967 - 0.03 | pass |
| regression: answers.judge_pass_rate | 0.533 | >= baseline 0.533 - 0.03 | pass |

## Failed cases (14)

| Case | Tags | Judge | Reason |
|---|---|---|---|
| kbqa-003 | single-hop, keyword | 1 | Key facts present: 0/1. Missing: 24 hours. |
| kbqa-004 | single-hop, paraphrase | 1 | Key facts present: 0/1. Missing: 365 days. |
| kbqa-006 | single-hop, paraphrase | 1 | Key facts present: 0/1. Missing: 8 attempts. |
| kbqa-007 | single-hop, paraphrase | 1 | Key facts present: 0/1. Missing: 30 days. |
| kbqa-008 | single-hop, paraphrase | 1 | Key facts present: 0/2. Missing: business, enterprise. |
| kbqa-009 | single-hop, paraphrase | 1 | Key facts present: 0/1. Missing: 7 days. |
| kbqa-010 | single-hop, paraphrase | 3 | Key facts present: 1/2. Missing: $0.05. |
| kbqa-013 | single-hop | 1 | Key facts present: 0/1. Missing: 90 days. |
| kbqa-018 | multi-hop | 3 | Key facts present: 2/3. Missing: $399. |
| kbqa-020 | multi-hop | 3 | Key facts present: 1/2. Missing: 30 days. |
| kbqa-021 | multi-hop | 3 | Key facts present: 1/2. Missing: $399. |
| kbqa-022 | multi-hop | 3 | Key facts present: 1/2. Missing: 3,000. |
| kbqa-023 | multi-hop | 3 | Key facts present: 1/2. Missing: 5 business days. |
| kbqa-029 | unanswerable | 1 | Unanswerable question: the answer must abstain. It answered anyway. |
