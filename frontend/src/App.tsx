import { useCallback, useEffect, useState } from "react";
import { ApiClientError, fetchHealth } from "./api/client";
import type { HealthViewModel } from "./types/contracts";

interface LoadState {
  loading: boolean;
  health: HealthViewModel | null;
  error: string | null;
}

export function App() {
  const [state, setState] = useState<LoadState>({
    loading: true,
    health: null,
    error: null,
  });

  const loadHealth = useCallback(async () => {
    setState((prev) => ({ ...prev, loading: true, error: null }));
    try {
      const data = await fetchHealth();
      setState({ loading: false, health: data, error: null });
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Backend health endpoint unreachable.";
      setState({ loading: false, health: null, error: message });
    }
  }, []);

  useEffect(() => {
    void loadHealth();
  }, [loadHealth]);

  return (
    <main className="app-shell">
      <header className="shell-header">
        <div>
          <h1>Codebase Intelligence Platform</h1>
          <p>Evidence-backed repository analysis, graph exploration, and grounded Q&amp;A.</p>
        </div>
        <span className="phase-badge">Phase 00 · Contract Freeze Shell</span>
      </header>

      <section className="panel" aria-labelledby="health-heading">
        <div className="panel-header">
          <h2 id="health-heading">API &amp; Dependency Readiness</h2>
          <button
            type="button"
            className="refresh-button"
            onClick={() => void loadHealth()}
          >
            Refresh
          </button>
        </div>

        {state.loading && <p>Checking backend health...</p>}

        {!state.loading && state.error && (
          <p role="alert" className="error-text">
            {state.error}
          </p>
        )}

        {!state.loading && state.health && (
          <>
            <p>
              Service status:{" "}
              <strong data-testid="overall-status">{state.health.status}</strong> · v
              {state.health.version} ({state.health.environment})
            </p>
            <div className="dependency-grid">
              <article className="dependency-card">
                <span className="dependency-label">Database (PostgreSQL)</span>
                <span
                  className="dependency-value"
                  data-state={state.health.dependencies.database}
                >
                  {state.health.dependencies.database}
                </span>
              </article>
              <article className="dependency-card">
                <span className="dependency-label">Vector Store (Chroma)</span>
                <span
                  className="dependency-value"
                  data-state={state.health.dependencies.vectorStore}
                >
                  {state.health.dependencies.vectorStore}
                </span>
              </article>
              <article className="dependency-card">
                <span className="dependency-label">LLM Provider (Groq)</span>
                <span
                  className="dependency-value"
                  data-state={state.health.dependencies.llmProvider}
                >
                  {state.health.dependencies.llmProvider}
                </span>
              </article>
            </div>
          </>
        )}
      </section>
    </main>
  );
}

export default App;
