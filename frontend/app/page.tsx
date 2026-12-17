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

function headingLabel(response: ChatResponse): string {
  if (response.status === "needs_clarification") return "Précision nécessaire";
  if (response.status === "insufficient_sources") return "Sources insuffisantes";
  if (response.unverified || (!response.simulated && response.citations.length === 0)) {
    return "Réponse non vérifiée";
  }
  if (response.mode === "extractive" || response.simulated) return "Mode extractif sans modèle";
  return "Réponse citée";
}

export default function Home() {
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [error, setError] = useState("");
  const conversation = useRef<HTMLElement>(null);
  const followLatest = useRef(true);
  const loading = pendingQuestion !== null;

  useEffect(() => {
    const panel = conversation.current;
    if (panel && followLatest.current) panel.scrollTop = panel.scrollHeight;
  }, [turns, pendingQuestion]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const question = draft.trim();
    if (question.length < 8 || loading) return;
    followLatest.current = true;
    setPendingQuestion(question);
    setDraft("");
    setError("");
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
      setError(`Impossible d'obtenir une réponse. ${detail}`);
    } finally {
      setPendingQuestion(null);
    }
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <div className="brand-mark">F</div>
        <div>
          <strong>FiscalAI Morocco</strong>
          <span>Droit fiscal, comptable et civil marocain · Sources officielles</span>
        </div>
      </header>
      <section
        className="chat-panel"
        aria-label="Conversation"
        ref={conversation}
        onScroll={(event) => {
          const panel = event.currentTarget;
          followLatest.current = panel.scrollHeight - panel.scrollTop - panel.clientHeight < 64;
        }}
      >
        <div className="turns" aria-live="polite">
          {turns.map((turn, index) => {
            const isUnverified =
              turn.response.status === "answer" &&
              (Boolean(turn.response.unverified) || (!turn.response.simulated && turn.response.citations.length === 0));
            const isExtractive =
              turn.response.status === "answer" &&
              !isUnverified &&
              (turn.response.mode === "extractive" || turn.response.simulated);
            return (
              <div className="turn" key={index}>
                <div className="question">{turn.question}</div>
                <div className={`response ${turn.response.status}${isUnverified ? " unverified" : ""}`}>
                  <div className="response-heading">
                    <span>{headingLabel(turn.response)}</span>
                    {isExtractive && <span className="demo-badge">Mode extractif local</span>}
                    {isUnverified && <span className="unverified-badge">Réponse non vérifiée</span>}
                  </div>
                  <p>{turn.response.text}</p>
                  {turn.response.citations.length > 0 && (
                    <div className="citations">
                      <strong>Sources vérifiées</strong>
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
                  )}
                </div>
              </div>
            );
          })}
          {pendingQuestion && (
            <div className="turn">
              <div className="question">{pendingQuestion}</div>
              <div className="waiting" role="status">Recherche dans les textes…</div>
            </div>
          )}
        </div>
      </section>
      <form className="composer" onSubmit={send}>
        {error && <p className="error" role="alert">{error}</p>}
        <label htmlFor="question">Votre question</label>
        <div className="composer-row">
          <textarea
            id="question"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Écrivez votre question…"
            rows={2}
            maxLength={2000}
            disabled={loading}
          />
          <button type="submit" disabled={loading || draft.trim().length < 8}>
            {loading ? "Recherche…" : "Envoyer"}
          </button>
        </div>
        <small>Information documentaire uniquement. Vérifiez les textes et la période applicables à votre situation.</small>
      </form>
    </main>
  );
}
