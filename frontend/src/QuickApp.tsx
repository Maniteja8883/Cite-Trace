import { useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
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
  type SeoCheck,
} from "./quickTypes";

function CheckSection({
  title,
  subtitle,
  checks,
}: {
  title: string;
  subtitle: string;
  checks: SeoCheck[];
}) {
  const ordered = [...checks].sort((a, b) => Number(a.passed) - Number(b.passed));
  const failing = ordered.filter((c) => !c.passed).length;
  return (
    <div className="quick-subpanel">
      <div className="quick-subhead">
        <div>
          <h3>{title}</h3>
          <small>{subtitle}</small>
        </div>
        <span className={failing > 0 ? "quick-badge sim" : "quick-badge live"}>
          {failing > 0 ? `${failing} to improve` : "All passing"}
        </span>
      </div>
      <ul className="quick-check-list">
        {ordered.map((chk) => (
          <li key={chk.id} className={chk.passed ? "quick-check pass" : "quick-check fail"}>
            <div className="quick-check-main">
              {chk.passed ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
              <div>
                <div className="quick-check-title">
                  <strong>{chk.label}</strong>
                  <span className="quick-weight">
                    {chk.earned}/{chk.weight} pts
                  </span>
                </div>
                <small>{chk.observed}</small>
                {chk.recommendation && <p className="quick-rec">Suggested fix: {chk.recommendation}</p>}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function QuickApp() {
  const [urlInput, setUrlInput] = useState("");
  const [scanData, setScanData] = useState<ScanResponse | null>(null);
  const [fixPack, setFixPack] = useState<FixPackResponse | null>(null);
  const [history, setHistory] = useState<HistoryEvent[]>([]);
  const [leftTab, setLeftTab] = useState<"all" | "json">("all");
  const [rightTab, setRightTab] = useState<"changes" | "llms" | "html">("changes");
  const [showHistory, setShowHistory] = useState(false);
  const [mcpOpen, setMcpOpen] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [fixing, setFixing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const runScan = async (target: string) => {
    setErrorMsg(null);
    setScanning(true);
    setFixPack(null);
    setLeftTab("all");
    setRightTab("changes");
    try {
      const data = await quickApi.scan(target);
      setScanData(data);
      setHistory(data.history || []);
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
      setRightTab("changes");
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
  const displayedAiScore = fixPack ? fixPack.ai_citation_score_after : scanData?.ai_citation_score ?? null;
  const blocked = fixPack?.blocked_tactics?.[0] || scanData?.memory?.blocked_tactics?.[0] || null;
  const activeSeoChecks = fixPack ? fixPack.checks_after : scanData?.checks || [];
  const activeAiChecks = fixPack?.ai_citation_checks_after || scanData?.ai_citation_checks || [];
  const siteHistory = scanData ? history.filter((h) => h.domain === scanData.domain) : [];
  const recalledCount = scanData?.memory?.recalled_memories?.length || 0;

  return (
    <div className="quick-shell">
      <header className="quick-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <Layers3 size={18} />
          </span>
          <div>
            <span className="brand-name">Cite Trace</span>
            <small className="brand-sub">SEO &amp; AI Citation Agent</small>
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
        <section className={scanData ? "quick-hero compact" : "quick-hero"} aria-labelledby="hero-title">
          {!scanData && (
            <>
              <h1 id="hero-title">Audit SEO &amp; AI citations, remember past fixes, and ship patches.</h1>
              <p className="quick-lead">
                Enter your website URL to see what is holding back rankings and AI search citations, then let the agent
                build verified improvements using <strong>Hindsight</strong> memory.
              </p>
            </>
          )}
          {scanData && (
            <h1 id="hero-title" className="sr-only">
              SEO &amp; AI Citation Workspace for {scanData.domain}
            </h1>
          )}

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
                "Scan Website"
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
          <section className="quick-results" aria-label="Audit workspace">
            {scanData.fetch_notice && (
              <div className="quick-alert warn" role="status">
                <AlertTriangle size={16} />
                <span>{scanData.fetch_notice}</span>
              </div>
            )}

            <div className="card quick-score-card">
              <div className="quick-score-left">
                <div className="quick-score-pair">
                  <div className="quick-score-box">
                    <span className="quick-score-kicker">SEO Score</span>
                    <div className="quick-score-num">
                      <CountUp value={displayedScore ?? scanData.score} />
                      <span>/100</span>
                    </div>
                  </div>
                  <div className="quick-score-box ai">
                    <span className="quick-score-kicker">AI Citations</span>
                    <div className="quick-score-num">
                      <CountUp value={displayedAiScore ?? scanData.ai_citation_score} />
                      <span>/100</span>
                    </div>
                  </div>
                </div>

                <div className="quick-domain-summary">
                  <div className="quick-meta-line">
                    <strong>{scanData.domain}</strong>
                    <span className={scanData.mode === "live" ? "quick-badge live" : "quick-badge sim"}>
                      {scanData.mode === "live" ? "LIVE TARGET" : "SANDBOX COPY"}
                    </span>
                    <span className="quick-badge">
                      Scanned {new Date(scanData.analyzed_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                    </span>
                  </div>
                  <p>
                    {fixPack
                      ? `SEO ${fixPack.score_before} → ${fixPack.score_after} (+${fixPack.score_delta}) · AI Citations ${fixPack.ai_citation_score_before} → ${fixPack.ai_citation_score_after} (+${fixPack.ai_citation_score_delta}). ${fixPack.disclaimer}`
                      : `SEO: ${scanData.passing_count}/${scanData.checks.length} passing · AI Citations: ${scanData.ai_citation_passing_count}/${scanData.ai_citation_checks.length} ready · Past site logs: ${siteHistory.length} runs (${recalledCount} Hindsight facts recalled).`}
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
                      <LoaderCircle size={16} className="animate-spin" /> Applying Fixes…
                    </>
                  ) : (
                    <>
                      <Sparkles size={16} /> Fix &amp; Generate Pack
                    </>
                  )}
                </button>
                {fixPack && (
                  <a className="quick-btn-secondary" href={apiUrl(fixPack.download_url)} download>
                    <Download size={15} /> Download Pack (.zip)
                  </a>
                )}
              </div>
            </div>

            {(blocked || siteHistory.length > 0) && (
              <div className="quick-hindsight-banner" role="status">
                <ShieldAlert size={18} />
                <div>
                  <strong>
                    {blocked
                      ? `Hindsight Guardrail Active — Blocked ${blocked.tactic} (${blocked.experiment_id})`
                      : `Hindsight Site Memory — ${siteHistory.length} past optimization run(s) on ${scanData.domain}`}
                  </strong>
                  <p>
                    {blocked
                      ? blocked.reason
                      : `Last recorded change (${new Date(siteHistory[0].timestamp).toLocaleDateString()}): ${siteHistory[0].change} (${siteHistory[0].score_before} → ${siteHistory[0].score_after}).`}
                  </p>
                </div>
              </div>
            )}

            <div className="quick-workspace-grid">
              <div className="card quick-pane">
                <div className="quick-row-between">
                  <div>
                    <h2>What&apos;s Holding Your Site Back</h2>
                    <p>Audit findings grouped by Google search ranking signals and AI search citation readiness.</p>
                  </div>
                  <div className="quick-tabs compact" role="tablist" aria-label="Audit view">
                    <button
                      type="button"
                      role="tab"
                      aria-selected={leftTab === "all"}
                      className={leftTab === "all" ? "quick-tab active" : "quick-tab"}
                      onClick={() => setLeftTab("all")}
                    >
                      All Checks ({activeSeoChecks.length + activeAiChecks.length})
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={leftTab === "json"}
                      className={leftTab === "json" ? "quick-tab active" : "quick-tab"}
                      onClick={() => setLeftTab("json")}
                    >
                      Raw JSON
                    </button>
                  </div>
                </div>

                {leftTab === "all" ? (
                  <div className="quick-sections-stack">
                    <CheckSection
                      title="Technical & On-Page SEO Signals"
                      subtitle="Core HTML structure, metadata lengths, indexability, canonicals, and image accessibility."
                      checks={activeSeoChecks}
                    />
                    <CheckSection
                      title="AI Search & Citation Readiness (GEO / AEO)"
                      subtitle={
                        scanData.ai_citation_visibility?.note ||
                        "Readiness for ChatGPT Search, Perplexity, Claude, and Google AI Overviews."
                      }
                      checks={activeAiChecks}
                    />
                  </div>
                ) : (
                  <pre className="quick-pre tall">
                    {JSON.stringify(
                      fixPack
                        ? { check_diffs: fixPack.check_diffs, ai_check_diffs: fixPack.ai_check_diffs }
                        : {
                            extracted: scanData.extracted,
                            seo_checks: scanData.checks,
                            ai_citation_checks: scanData.ai_citation_checks,
                            ai_citation_visibility: scanData.ai_citation_visibility,
                            memory: scanData.memory,
                          },
                      null,
                      2,
                    )}
                  </pre>
                )}
              </div>

              <div className="card quick-pane" aria-live="polite">
                {!fixPack ? (
                  <div className="quick-right-idle">
                    <div className="quick-right-icon">
                      <Sparkles size={20} />
                    </div>
                    <h2>Agent Improvements (Before → After)</h2>
                    <p>
                      Click <strong>Fix &amp; Generate Pack</strong> above to draft grounded fixes for every failing check
                      on <code>{scanData.domain}</code> without mutating external production servers.
                    </p>
                    <ul className="quick-preview-bullets">
                      <li>Generates fixed HTML tags, JSON-LD entity schema, and image alt text</li>
                      <li>Creates <code>llms.txt</code> and AI crawler rules (<code>robots-ai.txt</code>) for AI citations</li>
                      <li>Shows side-by-side Before vs. After impact and score delta right here</li>
                    </ul>
                    {siteHistory.length > 0 && (
                      <div className="quick-past-box">
                        <small>Past Hindsight &amp; Scan History ({scanData.domain})</small>
                        {siteHistory.slice(0, 3).map((ev) => (
                          <div key={ev.event_id} className="quick-past-row">
                            <span>{new Date(ev.timestamp).toLocaleString()}</span>
                            <strong>
                              SEO {ev.score_before} → {ev.score_after}
                            </strong>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="quick-right-active">
                    <div className="quick-row-between">
                      <div>
                        <h2>Agent Improvements Applied</h2>
                        <p>
                          SEO{" "}
                          <strong>
                            {fixPack.score_before} <ArrowRight size={13} className="inline-icon" /> {fixPack.score_after}
                          </strong>{" "}
                          · AI Citations{" "}
                          <strong>
                            {fixPack.ai_citation_score_before}{" "}
                            <ArrowRight size={13} className="inline-icon" /> {fixPack.ai_citation_score_after}
                          </strong>
                        </p>
                      </div>
                      <span className="quick-badge">{fixPack.model_used}</span>
                    </div>

                    <div className="quick-tabs compact" role="tablist" aria-label="Agent output views">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={rightTab === "changes"}
                        className={rightTab === "changes" ? "quick-tab active" : "quick-tab"}
                        onClick={() => setRightTab("changes")}
                      >
                        Before → After ({fixPack.changes.length})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={rightTab === "llms"}
                        className={rightTab === "llms" ? "quick-tab active" : "quick-tab"}
                        onClick={() => setRightTab("llms")}
                      >
                        llms.txt
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={rightTab === "html"}
                        className={rightTab === "html" ? "quick-tab active" : "quick-tab"}
                        onClick={() => setRightTab("html")}
                      >
                        Patched HTML
                      </button>
                    </div>

                    {rightTab === "changes" && (
                      <>
                        {fixPack.changes.length > 0 ? (
                          <div className="quick-table-wrap">
                            <table className="quick-table">
                              <thead>
                                <tr>
                                  <th>Element Changed</th>
                                  <th>Before</th>
                                  <th>After (Agent Fix)</th>
                                </tr>
                              </thead>
                              <tbody>
                                {fixPack.changes.map((c) => (
                                  <tr key={c.check_id}>
                                    <td>
                                      <code>{c.field}</code>
                                    </td>
                                    <td className="quick-before-cell">{c.before}</td>
                                    <td className="quick-after-cell">{c.after}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : (
                          <div className="quick-empty">
                            Every HTML check already passed on this URL. Re-scan verified {fixPack.score_after}/100 SEO and{" "}
                            {fixPack.ai_citation_score_after}/100 AI Citations readiness.
                          </div>
                        )}
                      </>
                    )}

                    {rightTab === "llms" && (
                      <pre className="quick-pre tall">{fixPack.llms_txt_preview || "No llms.txt preview available."}</pre>
                    )}

                    {rightTab === "html" && <pre className="quick-pre tall">{fixPack.patched_html_preview}</pre>}
                  </div>
                )}
              </div>
            </div>
          </section>
        )}

        {showHistory && <QuickHistory events={history} />}
      </main>

      <QuickMcpModal open={mcpOpen} onClose={() => setMcpOpen(false)} />
    </div>
  );
}