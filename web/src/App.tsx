import { useCallback, useEffect, useState } from "react";
import { ApiError, fetchMe, getJson, logout } from "./api";
import { ChatTab } from "./components/ChatTab";
import { EvalsTab } from "./components/EvalsTab";
import { KnowledgeTab } from "./components/KnowledgeTab";
import { LoginForm } from "./components/LoginForm";
import type { DocSummary, User } from "./lib/types";

type Tab = "chat" | "kb" | "evals";
const TABS: { id: Tab; label: string }[] = [
  { id: "chat", label: "Ask" },
  { id: "kb", label: "Knowledge base" },
  { id: "evals", label: "Evaluation" },
];

export interface DocTarget {
  docId: string;
  section: string | null;
  nonce: number;
}

export function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [tab, setTab] = useState<Tab>("chat");
  const [docs, setDocs] = useState<DocSummary[]>([]);
  const [docsError, setDocsError] = useState<string | null>(null);
  const [target, setTarget] = useState<DocTarget | null>(null);

  useEffect(() => {
    fetchMe()
      .then(setUser)
      .catch(() => setUser(null));
  }, []);

  const authLost = useCallback(() => {
    setUser(null);
  }, []);

  useEffect(() => {
    if (!user) return;
    const ctrl = new AbortController();
    setDocsError(null);
    getJson<DocSummary[]>("/api/documents", ctrl.signal)
      .then(setDocs)
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) authLost();
        else setDocsError(err instanceof Error ? err.message : "Could not load documents.");
      });
    return () => ctrl.abort();
  }, [user, authLost]);

  const openDoc = useCallback((docId: string, section: string | null) => {
    setTarget({ docId, section, nonce: Date.now() });
    setTab("kb");
  }, []);

  const signOut = async () => {
    try {
      await logout();
    } finally {
      setUser(null);
      setDocs([]);
      setTarget(null);
      setTab("chat");
    }
  };

  if (user === undefined) {
    return (
      <main className="center-screen">
        <p className="muted" role="status">
          Loading...
        </p>
      </main>
    );
  }
  if (user === null) {
    return <LoginForm onLogin={setUser} />;
  }

  return (
    <div className="shell">
      <header className="topbar">
        <h1 className="brand">
          <span className="brand-mark" aria-hidden="true" />
          Support Agent Lab
        </h1>
        <nav className="tabs" role="tablist" aria-label="Sections">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`tab-${t.id}`}
              aria-selected={tab === t.id}
              aria-controls={`panel-${t.id}`}
              className="tab"
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>
        <div className="who">
          <span className="muted">
            {user.email} <span className="pill">{user.role}</span>
          </span>
          <button type="button" className="btn btn-quiet" onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>

      <main className="content">
        <section role="tabpanel" id="panel-chat" aria-labelledby="tab-chat" hidden={tab !== "chat"}>
          <ChatTab docs={docs} onOpenDoc={openDoc} onAuthLost={authLost} />
        </section>
        <section role="tabpanel" id="panel-kb" aria-labelledby="tab-kb" hidden={tab !== "kb"}>
          <KnowledgeTab
            docs={docs}
            docsError={docsError}
            target={target}
            active={tab === "kb"}
            onAuthLost={authLost}
          />
        </section>
        <section role="tabpanel" id="panel-evals" aria-labelledby="tab-evals" hidden={tab !== "evals"}>
          <EvalsTab active={tab === "evals"} onAuthLost={authLost} />
        </section>
      </main>
    </div>
  );
}
