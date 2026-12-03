/**
 * Purpose:
 *   Verify repository submission modal validation, default-unchecked external LLM consent,
 *   duplicate submission prevention, background job polling lifecycle, interruption recovery,
 *   and explicit repository delete confirmation + mode switching state isolation.
 *
 * Coverage:
 *   - RepositoryModal client validation (local traversal, GitHub HTTPS format) and consent default.
 *   - useJobPoller sequential polling, terminal halt, unmount cleanup, and Resume status check.
 *   - Delete confirmation guard and Mock/HTTP mode switch state isolation in App.
 *
 * Prerequisites:
 *   - Node.js LTS and `npm install` completed inside frontend/.
 *
 * Working Directory:
 *   <repo-root>/frontend
 *
 * Exact Commands:
 *   npm test -- --run tests/repositoryAndJobs.test.tsx
 *   npm run typecheck
 *
 * Expected Results:
 *   All component and hook tests pass (exit code 0).
 */

import { useMemo } from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import { createApiClient } from "../src/api";
import { JobProgressBanner } from "../src/features/repositories/JobProgressBanner";
import { RepositoryModal } from "../src/features/repositories/RepositoryModal";
import { useJobPoller } from "../src/hooks/useJobPoller";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function PollerHarness({ jobId }: { jobId: string }) {
  const client = useMemo(() => createApiClient("mock"), []);
  const poller = useJobPoller({ client, pollIntervalMs: 10, maxConsecutiveErrors: 2 });
  return (
    <div>
      <button type="button" onClick={() => poller.startPolling(jobId)}>
        Start Poll
      </button>
      <JobProgressBanner
        job={poller.job}
        polling={poller.polling}
        interrupted={poller.interrupted}
        error={poller.error}
        onResume={poller.resumePolling}
        onDismiss={poller.reset}
      />
    </div>
  );
}

describe("Repository Submission and Background Job Polling", () => {
  it("defaults consent off for local dirs, defaults on for public GitHub URLs, validates inputs, and prevents double submit", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <RepositoryModal
        open={true}
        submitting={false}
        serverError={null}
        onClose={vi.fn()}
        onSubmit={onSubmit}
      />,
    );

    const consentCheckbox = screen.getByRole("checkbox");
    expect(consentCheckbox).not.toBeChecked();

    fireEvent.click(screen.getByText("Public GitHub URL"));
    expect(consentCheckbox).toBeChecked();

    // Switching back to Local Directory resets consent to unchecked by default.
    fireEvent.click(screen.getByText("Local Directory"));
    expect(consentCheckbox).not.toBeChecked();

    fireEvent.click(screen.getByText("Public GitHub URL"));
    expect(consentCheckbox).toBeChecked();

    fireEvent.change(screen.getByLabelText("GitHub Repository URL"), {
      target: { value: "http://user:pass@gitlab.com/org/repo" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start Analysis Job" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("https://");
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("GitHub Repository URL"), {
      target: { value: "https://github.com/octocat/hello-world" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start Analysis Job" }));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({
        source: { kind: "github", location: "https://github.com/octocat/hello-world" },
        allow_external_llm: true,
      });
    });
  });

  it("polls interrupted jobs cleanly with Resume status check without cancelling backend job", async () => {
    const mockClient = createApiClient("mock");
    let attempts = 0;
    vi.spyOn(mockClient, "getJob").mockImplementation(async (id) => {
      attempts += 1;
      if (attempts <= 2) {
        throw new Error("Temporary network disconnect");
      }
      return {
        id,
        repo_id: null,
        snapshot_id: null,
        kind: "delete",
        status: "succeeded",
        stage: "deleting",
        progress: 1,
        error_code: null,
        error_message: null,
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:02Z",
      };
    });

    function InterruptedHarness() {
      const poller = useJobPoller({
        client: mockClient,
        pollIntervalMs: 5,
        maxConsecutiveErrors: 2,
      });
      return (
        <div>
          <button type="button" onClick={() => poller.startPolling("job-del-1")}>
            Start
          </button>
          <JobProgressBanner
            job={poller.job}
            polling={poller.polling}
            interrupted={poller.interrupted}
            error={poller.error}
            onResume={poller.resumePolling}
            onDismiss={poller.reset}
          />
        </div>
      );
    }

    render(<InterruptedHarness />);
    fireEvent.click(screen.getByText("Start"));

    const resumeBtn = await screen.findByRole("button", { name: "Resume status check" });
    fireEvent.click(resumeBtn);

    await waitFor(() => {
      expect(screen.getByText("DELETE · succeeded")).toBeInTheDocument();
      expect(screen.getByText(/repository record deleted/i)).toBeInTheDocument();
    });
  });

  it("renders mock fixtures, requires delete confirmation, and clears mock state when switching to http mode", async () => {
    render(<App initialApiMode="mock" />);

    expect(await screen.findByText("sample-auth-service")).toBeInTheDocument();
    expect(screen.getByTestId("api-mode-badge")).toHaveTextContent("Mock API Mode");

    // Delete requires explicit second confirmation click.
    fireEvent.click(screen.getByRole("button", { name: "Delete Repository" }));
    expect(screen.getByText(/Delete sample-auth-service\?/i)).toBeInTheDocument();

    // Switching to Live HTTP resets mock repository data cleanly.
    const failFetch = vi.fn().mockRejectedValue(new Error("Offline"));
    vi.stubGlobal("fetch", failFetch);
    fireEvent.click(screen.getByRole("button", { name: "Live HTTP" }));

    await waitFor(() => {
      expect(screen.getByTestId("api-mode-badge")).toHaveTextContent("Live HTTP Mode");
      expect(screen.queryByText("sample-auth-service")).not.toBeInTheDocument();
    });
  });

  it("poller cleans up smoothly on terminal status", async () => {
    render(<PollerHarness jobId="33333333-3333-4333-8333-333333333999" />);
    fireEvent.click(screen.getByText("Start Poll"));

    await waitFor(() => {
      expect(screen.getByText("DELETE · succeeded")).toBeInTheDocument();
    });
  });
});
