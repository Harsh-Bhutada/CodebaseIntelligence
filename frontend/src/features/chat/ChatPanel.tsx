import { useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, FileCode2, Send, Trash2 } from "lucide-react";
import { ApiClientError, type CodeIntelApiClient } from "../../api/client";
import { StatusBadge } from "../../components/StatusBadge";
import type {
  ChatMessageDTO,
  CitationDTO,
  EntityId,
} from "../../types/contracts";
import { SafeMarkdown } from "../../utils/safeMarkdown";
import type { SourceNavigationTarget } from "../explorer/CodeExplorerPanel";

const MAX_HISTORY_MESSAGES = 20;
const MAX_HISTORY_CHARS = 4000;
const MAX_QUESTION_CHARS = 2000;

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: CitationDTO[];
  insufficientEvidence: boolean;
  warnings: string[];
}

export interface ChatPanelProps {
  client: CodeIntelApiClient;
  snapshotId: EntityId | null;
  allowExternalLlm: boolean;
  onNavigateSource: (target: SourceNavigationTarget) => void;
}

export function ChatPanel({
  client,
  snapshotId,
  allowExternalLlm,
  onNavigateSource,
}: ChatPanelProps) {
  const [turnsBySnapshot, setTurnsBySnapshot] = useState<Record<string, ChatTurn[]>>({});
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  // Cancel active chat call and clear transient errors whenever snapshot or mode switches.
  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setSending(false);
    setError(null);
  }, [snapshotId, client]);

  // Isolate client-local history completely when API mode changes.
  useEffect(() => {
    setTurnsBySnapshot({});
  }, [client]);

  if (!snapshotId) {
    return (
      <section className="panel empty-panel">
        <h2>Grounded Q&amp;A Unavailable</h2>
        <p className="muted-text">
          Select a READY repository snapshot to ask citation-backed codebase questions.
        </p>
      </section>
    );
  }

  const turns = turnsBySnapshot[snapshotId] ?? [];

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (sending) {
      return;
    }

    const cleaned = question.trim();
    if (!cleaned) {
      setError("Enter a question about this repository snapshot.");
      return;
    }
    if (cleaned.length > MAX_QUESTION_CHARS) {
      setError(`Question must be at most ${MAX_QUESTION_CHARS} characters.`);
      return;
    }

    const boundedHistory: ChatMessageDTO[] = turns
      .slice(-MAX_HISTORY_MESSAGES)
      .map((turn) => ({
        role: turn.role,
        content:
          turn.content.length > MAX_HISTORY_CHARS
            ? turn.content.slice(0, MAX_HISTORY_CHARS)
            : turn.content,
      }));

    const controller = new AbortController();
    abortRef.current = controller;

    const userTurn: ChatTurn = {
      id: `u-${Date.now()}-${turns.length}`,
      role: "user",
      content: cleaned,
      citations: [],
      insufficientEvidence: false,
      warnings: [],
    };

    setSending(true);
    setError(null);
    setTurnsBySnapshot((prev) => ({
      ...prev,
      [snapshotId]: [...(prev[snapshotId] ?? []), userTurn],
    }));
    setQuestion("");

    try {
      const answer = await client.chatSnapshot(
        snapshotId,
        { question: cleaned, history: boundedHistory },
        controller.signal,
      );
      if (controller.signal.aborted) {
        return;
      }

      const assistantTurn: ChatTurn = {
        id: `a-${Date.now()}-${turns.length + 1}`,
        role: "assistant",
        content: answer.text,
        citations: answer.citations,
        insufficientEvidence: answer.insufficient_evidence,
        warnings: answer.warnings,
      };
      setTurnsBySnapshot((prev) => ({
        ...prev,
        [snapshotId]: [...(prev[snapshotId] ?? []), assistantTurn],
      }));
      setSending(false);
    } catch (err) {
      if (controller.signal.aborted) {
        return;
      }
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Chat request failed.";
      setError(message);
      setSending(false);
    }
  };

  return (
    <div className="panel chat-panel">
      <div className="panel-header">
        <div>
          <h3>Grounded Codebase Q&amp;A</h3>
          <p className="muted-text small-text">
            Answers are bound to snapshot <code className="mono-text">{snapshotId.slice(0, 8)}</code>
            {" · "}history capped at {MAX_HISTORY_MESSAGES} messages.
          </p>
        </div>

        <div className="button-row">
          <StatusBadge
            label={allowExternalLlm ? "External LLM Allowed" : "External LLM Disabled"}
            tone={allowExternalLlm ? "success" : "warning"}
          />
          {turns.length > 0 && (
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() =>
                setTurnsBySnapshot((prev) => {
                  const next = { ...prev };
                  delete next[snapshotId];
                  return next;
                })
              }
            >
              <Trash2 size={14} aria-hidden="true" />
              <span>Clear Session Chat</span>
            </button>
          )}
        </div>
      </div>

      {!allowExternalLlm && (
        <div className="alert-banner alert-banner--warning" role="status">
          <AlertTriangle size={15} aria-hidden="true" />
          <span>
            External LLM consent is disabled on this repository. Live LLM answers require
            repository consent and global server authorization.
          </span>
        </div>
      )}

      <div className="chat-thread" aria-live="polite">
        {turns.length === 0 ? (
          <p className="muted-text">
            Ask a question (for example: &ldquo;Where is authentication implemented?&rdquo;) to
            receive an evidence-cited answer.
          </p>
        ) : (
          turns.map((turn) => (
            <article
              key={turn.id}
              className={`chat-message chat-message--${turn.role}`}
            >
              <div className="chat-message__meta">
                <strong>{turn.role === "user" ? "Developer" : "Assistant"}</strong>
                {turn.insufficientEvidence && (
                  <StatusBadge label="Insufficient Verified Evidence" tone="warning" />
                )}
              </div>

              {turn.role === "user" ? (
                <p className="chat-user-text">{turn.content}</p>
              ) : (
                <SafeMarkdown markdown={turn.content} />
              )}

              {turn.warnings.length > 0 && (
                <div className="badge-row">
                  {turn.warnings.map((warn, idx) => (
                    <StatusBadge key={`${warn}-${idx}`} label={warn} tone="warning" />
                  ))}
                </div>
              )}

              {turn.citations.length > 0 && (
                <div className="citation-list" aria-label="Source citations">
                  {turn.citations.map((cite) => (
                    <button
                      key={`${cite.chunk_id}-${cite.start_line}-${cite.end_line}`}
                      type="button"
                      className="citation-chip"
                      onClick={() =>
                        onNavigateSource({
                          snapshotId,
                          fileId: cite.file_id,
                          path: cite.path,
                          startLine: cite.start_line,
                          endLine: cite.end_line,
                        })
                      }
                    >
                      <FileCode2 size={13} aria-hidden="true" />
                      <span className="mono-text">
                        {cite.path}:{cite.start_line}-{cite.end_line}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </article>
          ))
        )}
      </div>

      {error && (
        <div role="alert" className="alert-banner alert-banner--error">
          {error}
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="chat-form">
        <textarea
          id="chat-question"
          name="question"
          aria-label="Ask a repository question"
          className="text-input chat-textarea"
          rows={3}
          placeholder="Ask about modules, execution flows, symbols, or error handling…"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <div className="chat-form__footer">
          <span className="muted-text small-text">
            {question.trim().length} / {MAX_QUESTION_CHARS} chars
          </span>
          <button type="submit" className="btn-primary" disabled={sending}>
            <Send size={15} aria-hidden="true" />
            <span>{sending ? "Answering…" : "Ask Question"}</span>
          </button>
        </div>
      </form>
    </div>
  );
}
