import { useState, type FormEvent } from "react";
import { FolderGit2, Globe, Lock, X } from "lucide-react";
import type { CreateRepositoryRequestDTO, RepoSourceKind } from "../../types/contracts";

export interface RepositoryModalProps {
  open: boolean;
  submitting: boolean;
  serverError: string | null;
  onClose: () => void;
  onSubmit: (payload: CreateRepositoryRequestDTO) => Promise<void>;
}

function validateRepoLocation(kind: RepoSourceKind, raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return kind === "local"
      ? "Enter a local directory path inside configured server roots."
      : "Enter a public https://github.com/<owner>/<repo> URL.";
  }

  if (kind === "local") {
    if (trimmed.includes("..")) {
      return "Local paths must not contain '..' traversal segments.";
    }
    if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
      return "Switch source kind to GitHub URL for remote repositories.";
    }
    return null;
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return "Enter a valid HTTPS GitHub repository URL.";
  }

  if (parsed.protocol !== "https:") {
    return "GitHub repository URL must use https://.";
  }
  if (parsed.hostname !== "github.com") {
    return "Only public github.com repositories are supported.";
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    return "Remove embedded credentials, query parameters, or fragments from the URL.";
  }
  const segments = parsed.pathname.split("/").filter(Boolean);
  if (segments.length !== 2) {
    return "GitHub URL must point directly to https://github.com/<owner>/<repo>.";
  }
  return null;
}

export function RepositoryModal({
  open,
  submitting,
  serverError,
  onClose,
  onSubmit,
}: RepositoryModalProps) {
  const [kind, setKind] = useState<RepoSourceKind>("local");
  const [location, setLocation] = useState("");
  const [allowExternalLlm, setAllowExternalLlm] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  if (!open) {
    return null;
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting) {
      return;
    }
    const err = validateRepoLocation(kind, location);
    if (err) {
      setValidationError(err);
      return;
    }
    setValidationError(null);
    await onSubmit({
      source: { kind, location: location.trim() },
      allow_external_llm: allowExternalLlm,
    });
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="add-repo-title"
    >
      <div className="modal-panel">
        <div className="panel-header">
          <div>
            <h2 id="add-repo-title">Submit Repository for Analysis</h2>
            <p className="muted-text">
              Index an approved local Python workspace or a public GitHub repository.
            </p>
          </div>
          <button
            type="button"
            className="icon-button"
            onClick={onClose}
            aria-label="Close repository submission dialog"
          >
            <X size={18} />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="stack-md" noValidate>
          <fieldset className="source-kind-group">
            <legend>Repository Source Type</legend>
            <label className={`radio-card ${kind === "local" ? "radio-card--active" : ""}`}>
              <input
                type="radio"
                name="source_kind"
                value="local"
                checked={kind === "local"}
                onChange={() => {
                  setKind("local");
                  setAllowExternalLlm(false);
                  setValidationError(null);
                }}
              />
              <FolderGit2 size={16} aria-hidden="true" />
              <span>Local Directory</span>
            </label>
            <label className={`radio-card ${kind === "github" ? "radio-card--active" : ""}`}>
              <input
                type="radio"
                name="source_kind"
                value="github"
                checked={kind === "github"}
                onChange={() => {
                  setKind("github");
                  setAllowExternalLlm(true);
                  setValidationError(null);
                }}
              />
              <Globe size={16} aria-hidden="true" />
              <span>Public GitHub URL</span>
            </label>
          </fieldset>

          <div className="field-group">
            <label htmlFor="repo-location-input">
              {kind === "local" ? "Local Directory Path" : "GitHub Repository URL"}
            </label>
            <input
              id="repo-location-input"
              type="text"
              className="text-input mono-input"
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder={
                kind === "local"
                  ? "phase02_python_repo"
                  : "https://github.com/owner/repository"
              }
              autoFocus
            />
          </div>

          <label className="consent-box">
            <input
              type="checkbox"
              checked={allowExternalLlm}
              onChange={(e) => setAllowExternalLlm(e.target.checked)}
            />
            <div>
              <span className="consent-title">
                <Lock size={14} aria-hidden="true" /> Allow external LLM analysis for this
                repository
              </span>
              <p className="muted-text small-text">
                {kind === "github"
                  ? "Enabled by default for public GitHub repositories. Selected, secret-filtered public code snippets may be sent to the server's configured external AI provider for Q&A and reports (subject to global server policy)."
                  : "Disabled by default for local directories. Enabling permits Q&A and report generation to send selected, secret-filtered code snippets to the server's configured external LLM provider (subject to global server policy)."}
              </p>
            </div>
          </label>

          {(validationError || serverError) && (
            <div role="alert" className="alert-banner alert-banner--error">
              {validationError ?? serverError}
            </div>
          )}

          <div className="modal-actions">
            <button type="button" className="btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn-primary" disabled={submitting}>
              {submitting ? "Submitting…" : "Start Analysis Job"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
