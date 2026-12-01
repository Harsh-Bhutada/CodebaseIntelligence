import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, X } from "lucide-react";
import { StatusBadge, type BadgeTone } from "../../components/StatusBadge";
import type { JobStatusDTO } from "../../types/contracts";

export interface JobProgressBannerProps {
  job: JobStatusDTO | null;
  polling: boolean;
  interrupted: boolean;
  error: string | null;
  onResume: () => void;
  onDismiss: () => void;
}

function toneForJobStatus(status: JobStatusDTO["status"]): BadgeTone {
  switch (status) {
    case "succeeded":
      return "success";
    case "failed":
      return "error";
    case "running":
      return "accent";
    case "queued":
      return "warning";
  }
}

export function JobProgressBanner({
  job,
  polling,
  interrupted,
  error,
  onResume,
  onDismiss,
}: JobProgressBannerProps) {
  if (!job && !error && !polling) {
    return null;
  }

  const pct =
    job && job.progress !== null ? Math.round(Math.max(0, Math.min(1, job.progress)) * 100) : null;
  const isTerminal = job?.status === "succeeded" || job?.status === "failed";

  return (
    <section
      className="job-banner"
      aria-label="Background analysis job status"
      aria-live="polite"
    >
      <div className="job-banner__main">
        <div className="job-banner__title-row">
          {job ? (
            <StatusBadge
              label={`${job.kind.toUpperCase()} · ${job.status}`}
              tone={toneForJobStatus(job.status)}
              icon={
                job.status === "succeeded" ? (
                  <CheckCircle2 size={14} />
                ) : job.status === "failed" ? (
                  <AlertTriangle size={14} />
                ) : (
                  <Loader2 size={14} className={polling ? "spin" : ""} />
                )
              }
            />
          ) : (
            <StatusBadge label="JOB · polling" tone="accent" />
          )}

          {job && (
            <span className="mono-text small-text">
              Stage: <strong>{job.stage}</strong>
              {pct !== null ? ` (${pct}%)` : ""}
              {job.repo_id === null && job.kind === "delete"
                ? " · repository record deleted"
                : ""}
            </span>
          )}
        </div>

        {pct !== null && (
          <div className="progress-track" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <div className="progress-fill" style={{ width: `${pct}%` }} />
          </div>
        )}

        {error && (
          <p role="alert" className="error-text small-text">
            {error}
          </p>
        )}
      </div>

      <div className="job-banner__actions">
        {interrupted && (
          <button type="button" className="btn-secondary btn-sm" onClick={onResume}>
            <RefreshCw size={14} aria-hidden="true" />
            <span>Resume status check</span>
          </button>
        )}
        {(isTerminal || interrupted) && (
          <button
            type="button"
            className="icon-button"
            onClick={onDismiss}
            aria-label="Dismiss job status banner"
          >
            <X size={16} />
          </button>
        )}
      </div>
    </section>
  );
}
