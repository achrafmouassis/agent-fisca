"use client";

import { FormEvent, useEffect, useRef, useState } from "react";

type Citation = {
  source_id: string;
  title: string;
  url: string;
  domain?: string;
  authority?: string | null;
  article: string | null;
  section?: string | null;
  page: number;
  edition_year: number | null;
  version: string | null;
};

type ChatResponse = {
  status: "answer" | "needs_clarification" | "insufficient_sources";
  text: string;
  citations: Citation[];
  simulated: boolean;
  unverified?: boolean;
  mode?: "gemini" | "extractive";
};

type Turn = { question: string; response: ChatResponse };

const DOMAIN_LABELS: Record<string, string> = {
  fiscal: "Fiscal",
  comptable: "Comptable",
  commercial: "Commercial",
  civil: "Civil",
};

function BrandMark({ small = false }: { small?: boolean }) {
  return <span className={small ? "brand-mark brand-mark-small" : "brand-mark"} aria-hidden="true"><i /><i /><i /></span>;
}

function headingLabel(response: ChatResponse): string {
  if (response.status === "needs_clarification") return "Précision nécessaire";
  if (response.status === "insufficient_sources") return "Sources insuffisantes";
  if (response.unverified || (!response.simulated && response.citations.length === 0)) {
    return "Réponse non vérifiée";
  }
  if (response.mode === "extractive" || response.simulated) return "Extraits des sources";
  return "Réponse citée";
}

export default function Home() {
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ text: string; question: string } | null>(null);
  const [atEnd, setAtEnd] = useState(true);
  const [copyState, setCopyState] = useState<{ index: number; ok: boolean } | null>(null);
  const conversation = useRef<HTMLElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const followLatest = useRef(true);
  const loading = pendingQuestion !== null;
  const canReset = Boolean(turns.length || failure || draft.trim());

  useEffect(() => {
    const panel = conversation.current;
    if (panel && followLatest.current) panel.scrollTop = panel.scrollHeight;
  }, [turns, pendingQuestion, failure]);

  useEffect(() => {
    const input = field.current;
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight}px`;
  }, [draft]);

  useEffect(() => {
    if (!copyState) return;
    const timeout = window.setTimeout(() => setCopyState(null), 2200);
    return () => window.clearTimeout(timeout);
  }, [copyState]);

  function reset() {
    followLatest.current = true;
    setAtEnd(true);
    setTurns([]);
    setDraft("");
    setFailure(null);
    setCopyState(null);
    field.current?.focus();
  }

  async function copyResponse(index: number, response: ChatResponse) {
    try {
      const sources = response.citations.map(({ title, url }) => `${title} — ${url}`).join("\n");
      await navigator.clipboard.writeText(sources ? `${response.text}\n\n${sources}` : response.text);
      setCopyState({ index, ok: true });
    } catch {
      setCopyState({ index, ok: false });
    }
  }

  async function submitQuestion(question: string) {
    if (question.length < 8 || loading) return;
    followLatest.current = true;
    setAtEnd(true);
    setPendingQuestion(question);
    setDraft("");
    setFailure(null);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(
          response.status === 422
            ? "Vérifiez que votre question contient au moins huit caractères."
            : typeof data.detail === "string"
              ? data.detail
              : "Le service est indisponible."
        );
      }
      setTurns((previous) => [...previous, { question, response: data as ChatResponse }]);
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "Erreur inconnue";
      setFailure({ text: `Impossible d'obtenir une réponse. ${detail}`, question });
    } finally {
      setPendingQuestion(null);
    }
  }

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuestion(draft.trim());
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <BrandMark />
          <div className="brand-copy">
            <h1>FiscalAI <span>Morocco</span></h1>
            <p>Fiscalité et droit marocains</p>
          </div>
        </div>
        <button className="new-chat" type="button" onClick={reset} disabled={loading || !canReset}>
          <span aria-hidden="true">＋</span> <span>Nouvelle discussion</span>
        </button>
      </header>
      <section
        className="chat-panel"
        aria-label="Conversation"
        ref={conversation}
        onScroll={(event) => {
          const panel = event.currentTarget;
          const nearEnd = panel.scrollHeight - panel.scrollTop - panel.clientHeight < 64;
          followLatest.current = nearEnd;
          setAtEnd(nearEnd);
        }}
      >
        <div className="turns" aria-live="polite">
          {turns.map((turn, index) => {
            const isUnverified =
              turn.response.status === "answer" &&
              (Boolean(turn.response.unverified) || (!turn.response.simulated && turn.response.citations.length === 0));
            return (
              <div className="turn" key={index}>
                <div className="question">{turn.question}</div>
                <div className={`response ${turn.response.status}${isUnverified ? " unverified" : ""}`}>
                  <div className="response-heading">
                    <BrandMark small />
                    <strong>{headingLabel(turn.response)}</strong>
                    <button className="copy-response" type="button" onClick={() => void copyResponse(index, turn.response)}>
                      {copyState?.index === index ? (copyState.ok ? "Copié" : "Copie indisponible") : "Copier"}
                    </button>
                  </div>
                  <p className="response-text">{turn.response.text}</p>
                  {turn.response.citations.length > 0 && (
                    <details className="citations">
                      <summary><span>Sources</span><span className="source-count">{turn.response.citations.length}</span></summary>
                      <div className="citation-list">
                      {turn.response.citations.map((citation) => (
                        <a key={citation.source_id} href={citation.url} target="_blank" rel="noopener noreferrer">
                          <span className="citation-meta">
                            <span className="domain-tag">{DOMAIN_LABELS[citation.domain ?? "fiscal"] ?? citation.domain}</span>
                            <span className="source-title">{citation.title}</span>
                          </span>
                          <span>
                            {[
                              citation.article ?? citation.section,
                              `p. ${citation.page}`,
                              citation.version ?? (citation.edition_year ? `édition ${citation.edition_year}` : null),
                            ]
                              .filter(Boolean)
                              .join(" · ")}{" "}
                            ↗
                          </span>
                        </a>
                      ))}
                      </div>
                    </details>
                  )}
                </div>
              </div>
            );
          })}
          {pendingQuestion && (
            <div className="turn">
              <div className="question">{pendingQuestion}</div>
              <div className="response response-loading" role="status">
                <div className="waiting">
                  <BrandMark small />
                  <span>Recherche dans les textes…</span>
                  <span className="loading-dots" aria-hidden="true"><i /><i /><i /></span>
                </div>
                <div className="response-skeleton" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            </div>
          )}
          {failure && (
            <div className="turn">
              <div className="question">{failure.question}</div>
              <div className="error" role="alert">
                <span>{failure.text}</span>
                <button type="button" onClick={() => void submitQuestion(failure.question)}>Réessayer</button>
              </div>
            </div>
          )}
        </div>
      </section>
      <footer className="composer-dock">
        {!atEnd && <button className="jump-latest" type="button" onClick={() => {
          followLatest.current = true;
          const panel = conversation.current;
          panel?.scrollTo({ top: panel.scrollHeight, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
        }}>Dernier message <span aria-hidden="true">↓</span></button>}
        <form className="composer" ref={form} onSubmit={send}>
        <label className="sr-only" htmlFor="question">Votre question</label>
        <div className="composer-row">
          <textarea
            id="question"
            ref={field}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                form.current?.requestSubmit();
              }
            }}
            placeholder="Posez votre question…"
            rows={1}
            maxLength={2000}
          />
          <button className="send-button" type="submit" aria-label="Envoyer" disabled={loading || draft.trim().length < 8}>
            <span aria-hidden="true">{loading ? "…" : "↑"}</span>
          </button>
        </div>
      </form>
        <small className="composer-note">À titre documentaire. Vérifiez les textes applicables à votre situation.</small>
      </footer>
    </main>
  );
}
