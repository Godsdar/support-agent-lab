import { useCallback, useMemo, useReducer, useRef, useState, type KeyboardEvent } from "react";
import { ApiError, openChatStream } from "../api";
import { toChatEvent } from "../lib/chatEvents";
import { chatReducer, initialChatState, type ToolStep } from "../lib/chatReducer";
import { slugify } from "../lib/markdown";
import { SseParser } from "../lib/sse";
import type { Citation, DocSummary, Mode, Store } from "../lib/types";

interface Props {
  docs: DocSummary[];
  onOpenDoc: (docId: string, section: string | null) => void;
  onAuthLost: () => void;
}

export function ChatTab({ docs, onOpenDoc, onAuthLost }: Props) {
  const [state, dispatch] = useReducer(chatReducer, initialChatState);
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<Mode>("hybrid");
  const [store, setStore] = useState<Store>("pgvector");
  const [topK, setTopK] = useState(5);
  const abortRef = useRef<AbortController | null>(null);

  const streaming = state.status === "streaming";

  const ask = useCallback(
    async (text: string) => {
      const q = text.trim();
      if (!q || abortRef.current) return;
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      dispatch({ type: "start", question: q });
      try {
        const res = await openChatStream({ question: q, mode, store, top_k: topK }, ctrl.signal);
        const reader = res.body!.getReader();
        const decoder = new TextDecoder();
        const parser = new SseParser();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          for (const frame of parser.feed(decoder.decode(value, { stream: true }))) {
            const event = toChatEvent(frame);
            if (event) dispatch({ type: "event", event });
          }
        }
        dispatch({ type: "end" });
      } catch (err) {
        if (ctrl.signal.aborted) {
          dispatch({ type: "stop" });
        } else if (err instanceof ApiError && err.status === 401) {
          onAuthLost();
        } else {
          dispatch({
            type: "fail",
            message: err instanceof Error ? err.message : "The request failed.",
          });
        }
      } finally {
        abortRef.current = null;
      }
    },
    [mode, store, topK, onAuthLost],
  );

  const submit = () => {
    void ask(question);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      submit();
    }
  };

  const reask = (q: string) => {
    setQuestion(q);
    void ask(q);
  };

  const titles = useMemo(() => {
    const map = new Map<string, string>();
    for (const d of docs) map.set(d.doc_id, d.title);
    for (const t of state.tools) for (const h of t.hits ?? []) map.set(h.doc_id, h.title);
    return map;
  }, [docs, state.tools]);

  const { final, meta } = state;
  const started = state.status !== "idle";

  return (
    <div className="stack">
      <form
        className="card ask"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label className="field">
          <span>Your question</span>
          <textarea
            rows={3}
            value={question}
            placeholder="e.g. What credit do I get if monthly uptime drops to 99.2%?"
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={onKeyDown}
          />
        </label>
        <div className="row">
          <label className="field inline">
            <span>Store</span>
            <select value={store} onChange={(e) => setStore(e.target.value as Store)}>
              <option value="pgvector">pgvector</option>
              <option value="qdrant">Qdrant</option>
            </select>
          </label>
          <label className="field inline">
            <span>Retrieval</span>
            <select value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
              <option value="hybrid">Hybrid</option>
              <option value="vector">Vector</option>
              <option value="keyword">Keyword</option>
            </select>
          </label>
          <label className="field inline">
            <span>Top K</span>
            <input
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => setTopK(Math.min(20, Math.max(1, Number(e.target.value) || 1)))}
            />
          </label>
          <div className="spacer" />
          <span className="muted hint">Ctrl/Cmd + Enter</span>
          {streaming && (
            <button type="button" className="btn" onClick={() => abortRef.current?.abort()}>
              Stop
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={streaming || !question.trim()}>
            Ask
          </button>
        </div>
      </form>

      {started && (
        <>
          <section className="card" aria-label="Tool calls">
            <h2 className="section-title">Tool calls</h2>
            {state.tools.length === 0 ? (
              <p className="muted">{streaming ? "Waiting for the model..." : "No tools were called."}</p>
            ) : (
              <ol className="timeline">
                {state.tools.map((t) => (
                  <ToolItem key={t.id} step={t} />
                ))}
              </ol>
            )}
          </section>

          <section className="card" aria-label="Answer">
            <div className="answer-head">
              <h2 className="section-title">Answer</h2>
              {final && (
                <span className={`badge badge-${final.confidence}`}>{final.confidence} confidence</span>
              )}
              {state.status === "stopped" && <span className="badge">stopped</span>}
            </div>
            {final && !final.answerable && (
              <p className="alert alert-warn" role="note">
                This is not answerable from the knowledge base.
              </p>
            )}
            <div className="answer" aria-live="polite" aria-busy={streaming}>
              {state.text || (streaming ? <span className="muted">Thinking...</span> : null)}
              {streaming && state.text && <span className="caret" aria-hidden="true" />}
            </div>
            {state.error && (
              <p className="alert alert-error" role="alert">
                {state.error}
              </p>
            )}

            {final && final.citations.length > 0 && (
              <div className="subsection">
                <h3>Citations</h3>
                <ul className="citations">
                  {final.citations.map((c, i) => (
                    <CitationItem
                      key={`${c.chunk_id}-${i}`}
                      citation={c}
                      title={titles.get(c.doc_id) ?? c.doc_id}
                      onOpen={() => onOpenDoc(c.doc_id, c.section)}
                    />
                  ))}
                </ul>
              </div>
            )}

            {final && final.follow_up_questions.length > 0 && (
              <div className="subsection">
                <h3>Follow-up questions</h3>
                <ul className="chips">
                  {final.follow_up_questions.map((q) => (
                    <li key={q}>
                      <button type="button" className="chip" disabled={streaming} onClick={() => reask(q)}>
                        {q}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {meta && (
            <footer className="runmeta muted">
              <span>
                {meta.provider} / {meta.model}
              </span>
              <span>{meta.latency_ms} ms</span>
              <span>
                {meta.usage.input_tokens} in / {meta.usage.output_tokens} out tokens
              </span>
              <span>{meta.turns} turn{meta.turns === 1 ? "" : "s"}</span>
              <span>
                trace <code>{meta.trace_id}</code>
              </span>
            </footer>
          )}
        </>
      )}
    </div>
  );
}

function ToolItem({ step }: { step: ToolStep }) {
  return (
    <li className={`tool tool-${step.status}`}>
      <div className="tool-head">
        <span className="tool-dot" aria-hidden="true" />
        <code className="tool-name">{step.name}</code>
        <span className="muted">
          {step.status === "running" ? "running..." : step.status === "error" ? "failed" : "done"}
        </span>
      </div>
      {step.input !== undefined && <pre className="tool-input">{JSON.stringify(step.input)}</pre>}
      {step.summary && <p className="tool-summary">{step.summary}</p>}
      {step.hits && step.hits.length > 0 && (
        <ul className="hits">
          {step.hits.map((h) => (
            <li key={h.chunk_id} title={h.snippet}>
              <span className="hit-title">{h.title}</span>
              <span className="muted"> &rsaquo; {h.section}</span>
              <span className="hit-score">{h.score.toFixed(3)}</span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function CitationItem({
  citation,
  title,
  onOpen,
}: {
  citation: Citation;
  title: string;
  onOpen: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        className="citation"
        onClick={onOpen}
        aria-label={`Open ${title}, section ${citation.section}`}
        data-anchor={slugify(citation.section)}
      >
        <span className="citation-title">
          {title} <span className="muted">&rsaquo; {citation.section}</span>
        </span>
        <blockquote>{citation.quote}</blockquote>
      </button>
    </li>
  );
}
