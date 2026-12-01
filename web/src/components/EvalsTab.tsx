import { useCallback, useEffect, useState } from "react";
import { ApiError, getJson } from "../api";

type M = Partial<Record<"recall_at_k" | "mrr" | "hit_rate" | "ndcg_at_k", number>>;
interface EvalCase {
  id?: string;
  question?: string;
  tags?: string[];
  passed?: boolean;
  answer?: string;
  must_include_hit?: boolean;
  tools_called?: string[];
  retrieval?: { hybrid?: { recall?: number; rr?: number } };
  judge?: { verdict?: string; score?: number; reason?: string };
}
interface EvalReport {
  run_id?: string;
  created_at?: string;
  dataset?: { name?: string; version?: string; sha256?: string; cases?: number };
  provider?: { agent?: string; agent_model?: string; judge?: string; judge_model?: string };
  embedding_model?: string;
  retrieval?: { k?: number; by_mode?: Record<string, M>; qdrant_by_mode?: Record<string, M> };
  answers?: Record<string, number | undefined>;
  judge_calibration?: { agreement?: number; n?: number; cohen_kappa?: number };
  gate?: {
    passed?: boolean;
    checks?: { name?: string; value?: number; op?: string; threshold?: number; passed?: boolean }[];
  };
  cases?: EvalCase[];
}

const RETRIEVAL_COLS: { key: keyof M; label: string }[] = [
  { key: "recall_at_k", label: "Recall@k" },
  { key: "mrr", label: "MRR" },
  { key: "hit_rate", label: "Hit rate" },
  { key: "ndcg_at_k", label: "nDCG@k" },
];

const ANSWER_ROWS: { key: string; label: string; unit?: "ms" }[] = [
  { key: "structured_output_valid", label: "Structured output valid" },
  { key: "citation_validity", label: "Citation validity" },
  { key: "must_include_rate", label: "Must-include rate" },
  { key: "tool_selection_accuracy", label: "Tool selection accuracy" },
  { key: "abstention_accuracy", label: "Abstention accuracy" },
  { key: "judge_pass_rate", label: "Judge pass rate" },
  { key: "judge_mean_score", label: "Judge mean score" },
  { key: "latency_ms_p50", label: "Latency p50", unit: "ms" },
  { key: "latency_ms_p95", label: "Latency p95", unit: "ms" },
];

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const fmt = (v: unknown, digits = 3) => (isNum(v) ? (Number.isInteger(v) && Math.abs(v) >= 10 ? String(v) : v.toFixed(digits)) : "n/a");
const short = (s?: string) => (s ? s.slice(0, 10) : "n/a");

export function EvalsTab({ active, onAuthLost }: { active: boolean; onAuthLost: () => void }) {
  const [report, setReport] = useState<EvalReport | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "ready" | "empty" | "error">("idle");
  const [error, setError] = useState<string | null>(null);
  const [failuresOnly, setFailuresOnly] = useState(false);

  const load = useCallback(() => {
    setState("loading");
    getJson<EvalReport>("/api/evals/latest")
      .then((r) => {
        setReport(r);
        setState("ready");
      })
      .catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 401) return onAuthLost();
        if (err instanceof ApiError && err.status === 404) setState("empty");
        else {
          setError(err instanceof Error ? err.message : "Could not load the report.");
          setState("error");
        }
      });
  }, [onAuthLost]);

  useEffect(() => {
    if (active && state === "idle") load();
  }, [active, state, load]);

  if (state === "idle" || state === "loading") return <p className="muted" role="status">Loading evaluation report...</p>;
  if (state === "empty")
    return (
      <div className="card empty">
        <h2 className="section-title">No evaluation report yet</h2>
        <p className="muted">
          Run the evaluation harness in the backend to produce a report, then reload this tab.
        </p>
        <button type="button" className="btn" onClick={load}>
          Reload
        </button>
      </div>
    );
  if (state === "error" || !report)
    return (
      <div className="card">
        <p className="alert alert-error" role="alert">{error ?? "Could not load the report."}</p>
        <button type="button" className="btn" onClick={load}>Retry</button>
      </div>
    );

  const modes: [string, M][] = [
    ...Object.entries(report.retrieval?.by_mode ?? {}).map(([m, v]): [string, M] => [`pgvector ${m}`, v]),
    ...Object.entries(report.retrieval?.qdrant_by_mode ?? {}).map(([m, v]): [string, M] => [`qdrant ${m}`, v]),
  ];
  const best = (key: keyof M) => {
    const vals = modes.map(([, m]) => m[key]).filter(isNum);
    return vals.length > 1 ? Math.max(...vals) : undefined;
  };
  const cases = (report.cases ?? []).filter((c) => !failuresOnly || c.passed === false);
  const gate = report.gate;
  const answers = report.answers ?? {};
  const cal = report.judge_calibration;

  return (
    <div className="stack">
      <section className={`card gate ${gate?.passed === undefined ? "" : gate.passed ? "gate-pass" : "gate-fail"}`} aria-label="Quality gate">
        <div className="answer-head">
          <h2 className="section-title">Quality gate</h2>
          {gate?.passed !== undefined && (
            <span className={`badge ${gate.passed ? "badge-high" : "badge-low"}`}>{gate.passed ? "passed" : "failed"}</span>
          )}
          <div className="spacer" />
          <button type="button" className="btn btn-quiet" onClick={load}>Reload</button>
        </div>
        {gate?.checks && gate.checks.length > 0 ? (
          <ul className="checks">
            {gate.checks.map((c, i) => (
              <li key={`${c.name}-${i}`} className={c.passed ? "ok" : "bad"}>
                <span aria-hidden="true">{c.passed ? "✓" : "✗"}</span>
                <span className="sr-only">{c.passed ? "Passed: " : "Failed: "}</span>
                <span>{c.name ?? "check"}</span>
                <span className="muted">
                  {fmt(c.value)} {c.op} {fmt(c.threshold)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No gate checks in this report.</p>
        )}
      </section>

      <section className="card" aria-label="Run info">
        <h2 className="section-title">Run</h2>
        <dl className="facts">
          <dt>Run</dt><dd><code>{report.run_id ?? "n/a"}</code>{report.created_at && <span className="muted"> &middot; {report.created_at}</span>}</dd>
          <dt>Dataset</dt>
          <dd>
            {report.dataset?.name ?? "n/a"}/{report.dataset?.version ?? "?"}
            <span className="muted"> &middot; {report.dataset?.cases ?? "?"} cases &middot; sha </span>
            <code title={report.dataset?.sha256}>{short(report.dataset?.sha256)}</code>
          </dd>
          <dt>Agent</dt><dd>{report.provider?.agent ?? "n/a"} <span className="muted">/ {report.provider?.agent_model ?? "n/a"}</span></dd>
          <dt>Judge</dt><dd>{report.provider?.judge ?? "n/a"} <span className="muted">/ {report.provider?.judge_model ?? "n/a"}</span></dd>
          <dt>Embeddings</dt><dd>{report.embedding_model ?? "n/a"}</dd>
        </dl>
      </section>

      <section className="card" aria-label="Retrieval metrics">
        <h2 className="section-title">Retrieval{report.retrieval?.k !== undefined && <span className="muted"> (k = {report.retrieval.k})</span>}</h2>
        {modes.length === 0 ? (
          <p className="muted">No retrieval metrics.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Store / mode</th>
                  {RETRIEVAL_COLS.map((c) => <th key={c.key} scope="col" className="num">{c.label}</th>)}
                </tr>
              </thead>
              <tbody>
                {modes.map(([mode, m]) => (
                  <tr key={mode}>
                    <th scope="row">{mode}</th>
                    {RETRIEVAL_COLS.map((c) => (
                      <td key={c.key} className={`num ${isNum(m[c.key]) && m[c.key] === best(c.key) ? "best" : ""}`}>
                        {fmt(m[c.key])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="two-col">
        <section className="card" aria-label="Answer metrics">
          <h2 className="section-title">Answers</h2>
          <table>
            <tbody>
              {ANSWER_ROWS.filter((r) => answers[r.key] !== undefined).map((r) => (
                <tr key={r.key}>
                  <th scope="row">{r.label}</th>
                  <td className="num">{fmt(answers[r.key])}{r.unit ? ` ${r.unit}` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="card" aria-label="Judge calibration">
          <h2 className="section-title">Judge calibration</h2>
          {cal ? (
            <table>
              <tbody>
                <tr><th scope="row">Agreement with human labels</th><td className="num">{fmt(cal.agreement)}</td></tr>
                <tr><th scope="row">Cohen&apos;s kappa</th><td className="num">{fmt(cal.cohen_kappa)}</td></tr>
                <tr><th scope="row">Labelled cases</th><td className="num">{cal.n ?? "n/a"}</td></tr>
              </tbody>
            </table>
          ) : (
            <p className="muted">No calibration data.</p>
          )}
        </section>
      </div>

      <section className="card" aria-label="Cases">
        <div className="answer-head">
          <h2 className="section-title">Cases</h2>
          <span className="muted">{cases.length} shown</span>
          <div className="spacer" />
          <label className="check">
            <input type="checkbox" checked={failuresOnly} onChange={(e) => setFailuresOnly(e.target.checked)} />
            <span>Failures only</span>
          </label>
        </div>
        {cases.length === 0 ? (
          <p className="muted">{failuresOnly ? "No failing cases." : "No cases in this report."}</p>
        ) : (
          <div className="table-wrap">
            <table className="cases">
              <thead>
                <tr>
                  <th scope="col">Case</th>
                  <th scope="col">Result</th>
                  <th scope="col">Must include</th>
                  <th scope="col">Tools</th>
                  <th scope="col" className="num">Recall</th>
                  <th scope="col" className="num">RR</th>
                  <th scope="col">Judge</th>
                </tr>
              </thead>
              <tbody>
                {cases.map((c, i) => (
                  <CaseRow key={c.id ?? i} c={c} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function CaseRow({ c }: { c: EvalCase }) {
  const h = c.retrieval?.hybrid;
  return (
    <tr className={c.passed === false ? "row-fail" : undefined}>
      <td>
        <details>
          <summary>
            <code>{c.id ?? "?"}</code> {c.question}
          </summary>
          {c.tags && c.tags.length > 0 && <p className="muted">{c.tags.join(", ")}</p>}
          {c.answer && <p className="case-answer">{c.answer}</p>}
          {c.judge?.reason && <p className="muted">Judge: {c.judge.reason}</p>}
        </details>
      </td>
      <td><span className={`badge ${c.passed ? "badge-high" : c.passed === false ? "badge-low" : ""}`}>{c.passed === undefined ? "n/a" : c.passed ? "pass" : "fail"}</span></td>
      <td>{c.must_include_hit === undefined ? "n/a" : c.must_include_hit ? "yes" : "no"}</td>
      <td>{c.tools_called?.length ? c.tools_called.join(", ") : "none"}</td>
      <td className="num">{fmt(h?.recall)}</td>
      <td className="num">{fmt(h?.rr)}</td>
      <td>{c.judge ? `${c.judge.verdict ?? "?"} (${c.judge.score ?? "?"})` : "n/a"}</td>
    </tr>
  );
}
