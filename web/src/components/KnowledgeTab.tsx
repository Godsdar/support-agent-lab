import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import type { DocTarget } from "../App";
import { ApiError, getJson } from "../api";
import { parseMarkdown, slugify, type Block, type Inline } from "../lib/markdown";
import type { DocDetail, DocSummary } from "../lib/types";

interface Props {
  docs: DocSummary[];
  docsError: string | null;
  target: DocTarget | null;
  active: boolean;
  onAuthLost: () => void;
}

export function KnowledgeTab({ docs, docsError, target, active, onAuthLost }: Props) {
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<DocDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // A citation click selects the document.
  useEffect(() => {
    if (target) setSelected(target.docId);
  }, [target]);

  useEffect(() => {
    if (!selected) return;
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    getJson<DocDetail>(`/api/documents/${encodeURIComponent(selected)}`, ctrl.signal)
      .then(setDetail)
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) onAuthLost();
        else setError(err instanceof ApiError && err.status === 404 ? "Document not found." : "Could not load the document.");
        setDetail(null);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [selected, onAuthLost]);

  const blocks = useMemo(() => (detail ? parseMarkdown(detail.markdown) : []), [detail]);

  // Scroll to the cited section once the document has rendered and the tab is visible.
  useEffect(() => {
    if (!active || !detail || !target || target.docId !== detail.doc_id || !target.section) return;
    const summary = docs.find((d) => d.doc_id === detail.doc_id);
    const hit = summary?.sections.find(
      (s) => s.anchor === target.section || s.heading === target.section || s.anchor === slugify(target.section ?? ""),
    );
    const id = hit?.anchor ?? slugify(target.section);
    const el = document.getElementById(id);
    if (el) {
      el.scrollIntoView({ block: "start", behavior: "smooth" });
      el.classList.add("flash");
      const t = window.setTimeout(() => el.classList.remove("flash"), 2000);
      return () => window.clearTimeout(t);
    }
    return undefined;
  }, [active, detail, target, docs]);

  const grouped = useMemo(() => {
    const map = new Map<string, DocSummary[]>();
    for (const d of docs) {
      const list = map.get(d.category) ?? [];
      list.push(d);
      map.set(d.category, list);
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [docs]);

  return (
    <div className="kb">
      <nav className="card kb-list" aria-label="Documents">
        {docsError && (
          <p className="alert alert-error" role="alert">
            {docsError}
          </p>
        )}
        {grouped.length === 0 && !docsError && <p className="muted">No documents.</p>}
        {grouped.map(([category, items]) => (
          <div key={category}>
            <h2 className="kb-category">{category}</h2>
            <ul>
              {items.map((d) => (
                <li key={d.doc_id}>
                  <button
                    type="button"
                    className="kb-item"
                    aria-current={selected === d.doc_id ? "true" : undefined}
                    onClick={() => setSelected(d.doc_id)}
                  >
                    {d.title}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

      <article className="card kb-doc" aria-busy={loading}>
        {!selected && <p className="muted">Select a document to read it.</p>}
        {selected && loading && !detail && <p className="muted">Loading...</p>}
        {error && (
          <p className="alert alert-error" role="alert">
            {error}
          </p>
        )}
        {detail && (
          <>
            <p className="muted kb-meta">
              {detail.category} &middot; <code>{detail.doc_id}</code>
            </p>
            <div className="md">
              {blocks.map((b, i) => (
                <BlockView key={i} block={b} />
              ))}
            </div>
          </>
        )}
      </article>
    </div>
  );
}

function InlineView({ nodes }: { nodes: Inline[] }): ReactNode {
  return (
    <>
      {nodes.map((n, i) => {
        if (n.kind === "code") return <code key={i}>{n.text}</code>;
        if (n.kind === "bold") return <strong key={i}><InlineView nodes={n.children} /></strong>;
        return <Fragment key={i}>{n.text}</Fragment>;
      })}
    </>
  );
}

function BlockView({ block }: { block: Block }) {
  switch (block.kind) {
    case "heading": {
      const Tag = `h${Math.min(block.level + 1, 6)}` as "h2";
      // `##` headings carry the slug id that citations link to.
      const id = block.level === 2 && block.id ? block.id : undefined;
      return (
        <Tag id={id}>
          <InlineView nodes={block.inlines} />
        </Tag>
      );
    }
    case "paragraph":
      return (
        <p>
          <InlineView nodes={block.inlines} />
        </p>
      );
    case "list": {
      const Tag = block.ordered ? "ol" : "ul";
      return (
        <Tag>
          {block.items.map((item, i) => (
            <li key={i}>
              <InlineView nodes={item} />
            </li>
          ))}
        </Tag>
      );
    }
    case "table":
      return (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {block.header.map((c, i) => (
                  <th key={i} scope="col">
                    <InlineView nodes={c} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, ci) => (
                    <td key={ci}>
                      <InlineView nodes={c} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "code":
      return (
        <pre>
          <code>{block.text}</code>
        </pre>
      );
  }
}
