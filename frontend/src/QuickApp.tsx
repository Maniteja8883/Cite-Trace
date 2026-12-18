import { useState, type FormEvent } from "react";
import {
  AlertTriangle,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  Layers3,
  LoaderCircle,
  ShieldAlert,
  Sparkles,
  Terminal,
  XCircle,
} from "lucide-react";
import { CountUp } from "./effects";
import { QuickHistory } from "./QuickHistory";
import { QuickMcpModal } from "./QuickMcpModal";
import {
  apiUrl,
  quickApi,
  type FixPackResponse,
  type HistoryEvent,
  type ScanResponse,
} from "./quickTypes";

export function QuickApp() {
  const [urlInput, setUrlInput] = useState("");
  const [scanData, setScanData] = useState<ScanResponse | null>(null);
  const [fixPack, setFixPack] = useState<FixPackResponse | null>(null);
  const [history, setHistory] = useState<HistoryEvent[]>([]);
  const [showBreakdown, setShowBreakdown] = useState(false);
  const [showRawJson, setShowRawJson] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [mcpOpen, setMcpOpen] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [fixing, setFixing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const runScan = async (target: string) => {
    setErrorMsg(null);
    setScanning(true);
    setFixPack(null);
    try {
      const data = await quickApi.scan(target);
      setScanData(data);
      setHistory(data.history || []);
      setShowBreakdown(false);
    } catch (err) {
      setErrorMsg((err as Error).message || "Unable to scan URL.");
    } finally {
      setScanning(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!urlInput.trim()) return;
    void runScan(urlInput.trim());
  };

  const handleGenerateFixPack = async () => {
    if (!scanData) return;
    setErrorMsg(null);
    setFixing(true);
    try {
      const pack = await quickApi.fixPack(scanData.url);
      setFixPack(pack);
      setHistory(pack.history || []);
      const refreshed = await quickApi.scan(scanData.url);
      setScanData(refreshed);
      setHistory(refreshed.history || pack.history || []);
    } catch (err) {
      setErrorMsg((err as Error).message || "Failed to generate Fix Pack.");
    } finally {
      setFixing(false);
    }
  };

  const handleToggleHistory = async () => {
    const next = !showHistory;
    setShowHistory(next);
    if (next) {
      try {
        const res = await quickApi.history();
        setHistory(res.events || []);
      } catch {
        // Keep cached history if request fails
      }
    }
  };

  const displayedScore = fixPack ? fixPack.score_after : scanData?.score ?? null;
  const blocked = fixPack?.blocked_tactics?.[0] || scanData?.memory?.blocked_tactics?.[0] || null;

  return (
    <div className="quick-shell">
      <header className="quick-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <Layers3 size={18} />
          </span>
          <div>
            <span className="brand-name">RankMemory</span>
            <small className="brand-sub">SEO Scorer &amp; Hindsight Memory</small>
          </div>
        </div>

        <nav className="quick-nav" aria-label="Primary actions">
          <button type="button" className="quick-pill" onClick={() => void handleToggleHistory()}>
            <BrainCircuit size={14} /> History ({history.length})
          </button>
          <button type="button" className="quick-pill accent" onClick={() => setMcpOpen(true)}>
            <Terminal size={14} /> Connect MCP
          </button>
        </nav>
      </header>

      <main className="quick-main">
        <section className="quick-hero" aria-labelledby="hero-title">
          <h1 id="hero-title">Audit a website, block past SEO mistakes, and ship a Fix Pack.</h1>
          <p className="quick-lead">
            Enter any URL to run our deterministic SEO scorer with <strong>Hindsight</strong> experiment memory.
          </p>

          <form className="quick-search-form" onSubmit={handleSubmit}>
            <label htmlFor="target-url" className="sr-only">
              Website URL to scan
            </label>
            <input
              id="target-url"
              type="text"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="https://yourwebsite.com"
              autoComplete="url"
              disabled={scanning || fixing}
            />
            <button type="submit" className="quick-btn-primary" disabled={scanning || fixing || !urlInput.trim()}>
              {scanning ? (
                <>
                  <LoaderCircle size={16} className="animate-spin" /> Scanning…
                </>
              ) : (
                "Scan"
              )}
            </button>
          </form>
        </section>

        {errorMsg && (
          <div className="quick-alert error" role="alert">
            <AlertTriangle size={16} />
            <span>{errorMsg}</span>
          </div>
        )}

        {scanData && (
          <section className="quick-results" aria-label="Scan results">
            {scanData.fetch_notice && (
              <div className="quick-alert warn" role="status">
                <AlertTriangle size={16} />
                <span>{scanData.fetch_notice}</span>
              </div>
            )}

            <div className="card quick-score-card">
              <div className="quick-score-left">
                <div className="quick-score-num">
                  <CountUp value={displayedScore ?? scanData.score} />
                  <span>/100</span>
                </div>
                <div>
                  <div className="quick-meta-line">
                    <strong>{scanData.domain}</strong>
                    <span className={scanData.mode === "live" ? "quick-badge live" : "quick-badge sim"}>
                      {scanData.mode === "live" ? "LIVE DEMO SITE" : "SIMULATED STAGING"}
                    </span>
                  </div>
                  <p>
                    {fixPack
                      ? `Updated ${fixPack.score_before} → ${fixPack.score_after} (+${fixPack.score_delta}). ${fixPack.disclaimer}`
                      : `${scanData.passing_count} passed, ${scanData.failing_count} failing checks. ${
                          scanData.mode === "simulated"
                            ? "External sites never get modified directly — Fix Pack tests changes on a sandbox copy."
                            : "Controlled demo target supports live patch & re-scan."
                        }`}
                  </p>
                </div>
              </div>

              <div className="quick-score-actions">
                <button
                  type="button"
                  className="quick-btn-primary"
                  disabled={fixing || scanning}
                  onClick={() => void handleGenerateFixPack()}
                >
                  {fixing ? (
                    <>
                      <LoaderCircle size={16} className="animate-spin" /> Generating…
                    </>
                  ) : (
                    <>
                      <Sparkles size={16} /> Generate Fix Pack
                    </>
                  )}
                </button>
                {fixPack && (
                  <a className="quick-btn-secondary" href={apiUrl(fixPack.download_url)} download>
                    <Download size={15} /> Download Fix Pack (.zip)
                  </a>
                )}
              </div>
            </div>

            {blocked && (
              <div className="quick-hindsight-banner" role="status">
                <ShieldAlert size={18} />
                <div>
                  <strong>
                    Hindsight Memory Active — Blocked <code>{blocked.tactic}</code> ({blocked.experiment_id})
                  </strong>
                  <p>{blocked.reason}</p>
                </div>
              </div>
            )}

            <div className="card quick-section">
              <div className="quick-row-between">
                <div>
                  <h2>Check Breakdown &amp; Manual Fix Guide</h2>
                  <p>
                    Auditable 100-point rule set. Expand to inspect every check, manual instructions, and raw JSON.
                  </p>
                </div>
                <button
                  type="button"
                  className="quick-pill"
                  aria-expanded={showBreakdown}
                  onClick={() => setShowBreakdown((v) => !v)}
                >
                  {showBreakdown ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                  {showBreakdown ? "Hide Checks" : `Inspect ${scanData.checks.length} Checks`}
                </button>
              </div>

              {showBreakdown && (
                <div className="quick-breakdown">
                  <ul className="quick-check-list">
                    {scanData.checks.map((chk) => (
                      <li key={chk.id} className={chk.passed ? "quick-check pass" : "quick-check fail"}>
                        <div className="quick-check-main">
                          {chk.passed ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
                          <div>
                            <div className="quick-check-title">
                              <strong>{chk.label}</strong>
                              <span className="quick-weight">
                                {chk.earned}/{chk.weight} pts
                              </span>
                            </div>
                            <small>{chk.observed}</small>
                            {chk.recommendation && <p className="quick-rec">Manual fix: {chk.recommendation}</p>}
                          </div>
                        </div>
                      </li>
                    ))}
                  </ul>

                  <div className="quick-raw-toggle">
                    <button type="button" className="quick-pill" onClick={() => setShowRawJson((v) => !v)}>
                      {showRawJson ? "Hide Raw JSON" : "View Audit JSON"}
                    </button>
                    {showRawJson && (
                      <pre className="quick-pre">
                        {JSON.stringify(fixPack ? fixPack.check_diffs : scanData.raw_audit_json || scanData.checks, null, 2)}
                      </pre>
                    )}
                  </div>
                </div>
              )}
            </div>

            {fixPack && (
              <section className="card quick-section" aria-labelledby="diff-heading">
                <div className="quick-row-between">
                  <div>
                    <h2 id="diff-heading">Fix Pack Diff &amp; Re-Scan ({fixPack.score_before} → {fixPack.score_after})</h2>
                    <p>
                      {fixPack.disclaimer} Bundle includes <code>index.patched.html</code>, <code>CHANGES.md</code>, and{" "}
                      <code>rescan-report.json</code>.
                    </p>
                  </div>
                  <span className="quick-badge">{fixPack.model_used}</span>
                </div>

                {fixPack.changes.length > 0 && (
                  <div className="quick-table-wrap">
                    <table className="quick-table">
                      <thead>
                        <tr>
                          <th>Target</th>
                          <th>Before</th>
                          <th>After</th>
                        </tr>
                      </thead>
                      <tbody>
                        {fixPack.changes.map((c) => (
                          <tr key={c.check_id}>
                            <td>
                              <code>{c.field}</code>
                            </td>
                            <td>{c.before}</td>
                            <td>{c.after}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            )}
          </section>
        )}

        {showHistory && <QuickHistory events={history} />}
      </main>

      <QuickMcpModal open={mcpOpen} onClose={() => setMcpOpen(false)} />
    </div>
  );
}
