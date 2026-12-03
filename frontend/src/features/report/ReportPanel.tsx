import { useCallback, useEffect, useState } from "react";
import { Download, FileText, RefreshCw } from "lucide-react";
import { ApiClientError, type CodeIntelApiClient } from "../../api/client";
import { StatusBadge, type BadgeTone } from "../../components/StatusBadge";
import { useJobPoller } from "../../hooks/useJobPoller";
import type { EntityId, ReportResponseDTO } from "../../types/contracts";
import { SafeMarkdown } from "../../utils/safeMarkdown";
import { JobProgressBanner } from "../repositories/JobProgressBanner";

export interface ReportPanelProps {
  client: CodeIntelApiClient;
  snapshotId: EntityId | null;
  repoName: string | null;
  allowExternalLlm: boolean;
  onReportSynced?: (snapshotId: EntityId, report: ReportResponseDTO | null) => void;
}

function toneForReportStatus(status: ReportResponseDTO["status"]): BadgeTone {
  switch (status) {
    case "ready":
      return "success";
    case "failed":
      return "error";
    case "running":
      return "accent";
    case "queued":
      return "warning";
  }
}

export function sanitizeDownloadFilename(name: string): string {
  const cleaned = name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return cleaned || "repository";
}

export function ReportPanel({
  client,
  snapshotId,
  repoName,
  allowExternalLlm,
  onReportSynced,
}: ReportPanelProps) {
  const [report, setReport] = useState<ReportResponseDTO | null>(null);
  const [loading, setLoading] = useState(false);
  const [notGeneratedYet, setNotGeneratedYet] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadReport = useCallback(
    async (targetSnapshotId: EntityId, signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      setNotGeneratedYet(false);

      try {
        const dto = await client.getReport(targetSnapshotId, signal);
        if (!signal?.aborted) {
          setReport(dto);
          setLoading(false);
          onReportSynced?.(targetSnapshotId, dto);
        }
      } catch (err) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (err instanceof ApiClientError && err.status === 404) {
          setReport(null);
          setNotGeneratedYet(true);
          setLoading(false);
          onReportSynced?.(targetSnapshotId, null);
          return;
        }
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Failed to load architecture report.";
        setError(message);
        setLoading(false);
      }
    },
    [client, onReportSynced],
  );

  const reportPoller = useJobPoller({
    client,
    pollIntervalMs: client.mode === "mock" ? 500 : 2500,
    maxPolls: 480,
    onTerminal: () => {
      if (snapshotId) {
        void loadReport(snapshotId);
      }
    },
  });

  useEffect(() => {
    reportPoller.reset();
    if (!snapshotId) {
      setReport(null);
      setError(null);
      setNotGeneratedYet(false);
      return;
    }

    const controller = new AbortController();
    void loadReport(snapshotId, controller.signal);

    return () => {
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, loadReport, snapshotId]);

  if (!snapshotId) {
    return (
      <section className="panel empty-panel">
        <h2>Architecture Report Unavailable</h2>
        <p className="muted-text">Select a READY repository snapshot to view or generate a report.</p>
      </section>
    );
  }

  const handleGenerate = async () => {
    if (submitting) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const accepted = await client.generateReport(snapshotId);
      reportPoller.startPolling(accepted.job_id);
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Unable to queue report generation job.";
      setError(message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleDownload = () => {
    if (!report?.markdown) {
      return;
    }
    const baseName = sanitizeDownloadFilename(repoName ?? "codebase");
    const filename = `${baseName}-report-${snapshotId.slice(0, 8)}.md`;
    const blob = new Blob([report.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="stack-lg">
      <section className="panel">
        <div className="panel-header">
          <div>
            <div className="title-with-badges">
              <h3>Architecture Intelligence Report</h3>
              {report && (
                <StatusBadge
                  label={report.status.toUpperCase()}
                  tone={toneForReportStatus(report.status)}
                />
              )}
            </div>
            <p className="muted-text small-text">
              Snapshot <code className="mono-text">{snapshotId}</code>
              {report?.model ? ` · Model ${report.model}` : ""}
            </p>
          </div>

          <div className="button-row">
            {report?.status === "ready" && report.markdown && (
              <button type="button" className="btn-secondary" onClick={handleDownload}>
                <Download size={15} aria-hidden="true" />
                <span>Export .md</span>
              </button>
            )}
            <button
              type="button"
              className="btn-primary"
              disabled={submitting || reportPoller.polling}
              onClick={() => void handleGenerate()}
            >
              <RefreshCw size={15} aria-hidden="true" />
              <span>{report ? "Regenerate Report" : "Generate Report"}</span>
            </button>
          </div>
        </div>

        {!allowExternalLlm && (
          <div className="alert-banner alert-banner--warning" role="status">
            External LLM consent is disabled for this repository. Report generation requires
            external LLM authorization.
          </div>
        )}

        <JobProgressBanner
          job={reportPoller.job}
          polling={reportPoller.polling}
          interrupted={reportPoller.interrupted}
          error={reportPoller.error}
          onResume={reportPoller.resumePolling}
          onDismiss={reportPoller.reset}
        />

        {error && (
          <div role="alert" className="alert-banner alert-banner--error">
            {error}
          </div>
        )}

        {loading && <p className="muted-text">Loading snapshot report…</p>}

        {!loading && notGeneratedYet && !report && (
          <div className="empty-inline">
            <FileText size={20} aria-hidden="true" />
            <p className="muted-text">
              No report has been generated for this snapshot yet. Click Generate Report to synthesize
              hierarchical evidence into Markdown.
            </p>
          </div>
        )}

        {!loading && report && report.status === "failed" && (
          <div role="alert" className="alert-banner alert-banner--error">
            Previous report generation failed for this snapshot. You can retry with Regenerate
            Report.
          </div>
        )}

        {!loading && report && report.status === "ready" && report.markdown && (
          <article className="report-markdown-body">
            <SafeMarkdown markdown={report.markdown} />
          </article>
        )}
      </section>
    </div>
  );
}
