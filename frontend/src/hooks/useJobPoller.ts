import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, type CodeIntelApiClient } from "../api/client";
import type { EntityId, JobStatusDTO } from "../types/contracts";

export interface UseJobPollerOptions {
  client: CodeIntelApiClient;
  pollIntervalMs?: number;
  maxPolls?: number;
  maxConsecutiveErrors?: number;
  onTerminal?: (job: JobStatusDTO) => void;
}

export interface JobPollerState {
  job: JobStatusDTO | null;
  polling: boolean;
  interrupted: boolean;
  error: string | null;
}

const DEFAULT_MAX_POLLS = 120;
const DEFAULT_MAX_ERRORS = 3;

export function useJobPoller({
  client,
  pollIntervalMs,
  maxPolls = DEFAULT_MAX_POLLS,
  maxConsecutiveErrors = DEFAULT_MAX_ERRORS,
  onTerminal,
}: UseJobPollerOptions) {
  const [state, setState] = useState<JobPollerState>({
    job: null,
    polling: false,
    interrupted: false,
    error: null,
  });

  const activeJobIdRef = useRef<EntityId | null>(null);
  const timerRef = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const inFlightRef = useRef(false);
  const onTerminalRef = useRef(onTerminal);
  onTerminalRef.current = onTerminal;

  const resolvedInterval =
    pollIntervalMs ?? (client.mode === "mock" ? 500 : 1200);

  const clearScheduled = useCallback(() => {
    if (timerRef.current !== null) {
      globalThis.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    inFlightRef.current = false;
  }, []);

  const runLoop = useCallback(
    async (jobId: EntityId, pollAttempt: number, errorStreak: number) => {
      if (activeJobIdRef.current !== jobId || inFlightRef.current) {
        return;
      }

      const controller = new AbortController();
      abortRef.current = controller;
      inFlightRef.current = true;

      try {
        const snapshot = await client.getJob(jobId, controller.signal);
        inFlightRef.current = false;

        if (activeJobIdRef.current !== jobId || controller.signal.aborted) {
          return;
        }

        const isTerminal =
          snapshot.status === "succeeded" || snapshot.status === "failed";

        if (isTerminal) {
          activeJobIdRef.current = null;
          setState({
            job: snapshot,
            polling: false,
            interrupted: false,
            error:
              snapshot.status === "failed"
                ? snapshot.error_message ||
                  snapshot.error_code ||
                  "Background job failed."
                : null,
          });
          onTerminalRef.current?.(snapshot);
          return;
        }

        if (pollAttempt + 1 >= maxPolls) {
          setState({
            job: snapshot,
            polling: false,
            interrupted: true,
            error:
              "Polling limit reached. The background job may still be running on the server.",
          });
          return;
        }

        setState({
          job: snapshot,
          polling: true,
          interrupted: false,
          error: null,
        });

        timerRef.current = globalThis.setTimeout(() => {
          void runLoop(jobId, pollAttempt + 1, 0);
        }, resolvedInterval);
      } catch (err) {
        inFlightRef.current = false;
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }

        const nextStreak = errorStreak + 1;
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Unable to check background job status.";

        if (nextStreak >= maxConsecutiveErrors) {
          setState((prev) => ({
            ...prev,
            polling: false,
            interrupted: true,
            error: `${message} Polling paused; use Resume status check to retry.`,
          }));
          return;
        }

        setState((prev) => ({
          ...prev,
          polling: true,
          interrupted: false,
          error: message,
        }));

        timerRef.current = globalThis.setTimeout(() => {
          void runLoop(jobId, pollAttempt + 1, nextStreak);
        }, resolvedInterval);
      }
    },
    [client, maxConsecutiveErrors, maxPolls, resolvedInterval],
  );

  const startPolling = useCallback(
    (jobId: EntityId, initialJob?: JobStatusDTO) => {
      clearScheduled();
      activeJobIdRef.current = jobId;
      setState({
        job: initialJob ?? null,
        polling: true,
        interrupted: false,
        error: null,
      });
      void runLoop(jobId, 0, 0);
    },
    [clearScheduled, runLoop],
  );

  const resumePolling = useCallback(() => {
    const jobId = activeJobIdRef.current ?? state.job?.id;
    if (!jobId) {
      return;
    }
    clearScheduled();
    activeJobIdRef.current = jobId;
    setState((prev) => ({
      ...prev,
      polling: true,
      interrupted: false,
      error: null,
    }));
    void runLoop(jobId, 0, 0);
  }, [clearScheduled, runLoop, state.job?.id]);

  const stopPolling = useCallback(() => {
    activeJobIdRef.current = null;
    clearScheduled();
    setState((prev) => ({ ...prev, polling: false }));
  }, [clearScheduled]);

  const reset = useCallback(() => {
    activeJobIdRef.current = null;
    clearScheduled();
    setState({ job: null, polling: false, interrupted: false, error: null });
  }, [clearScheduled]);

  // Cancel polling immediately when client mode changes or component unmounts.
  useEffect(() => {
    return () => {
      activeJobIdRef.current = null;
      clearScheduled();
    };
  }, [clearScheduled, client]);

  return {
    ...state,
    startPolling,
    resumePolling,
    stopPolling,
    reset,
  };
}
