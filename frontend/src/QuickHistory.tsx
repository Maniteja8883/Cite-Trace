import { BrainCircuit } from "lucide-react";
import type { HistoryEvent } from "./quickTypes";

export function QuickHistory({ events }: { events: HistoryEvent[] }) {
  const ordered = [...events].reverse();
  const width = 560;
  const height = 110;
  const pad = 16;

  const points =
    ordered.length > 0
      ? ordered.flatMap((ev, idx) => {
          const step = ordered.length === 1 ? 0.5 : idx / (ordered.length - 1);
          const x = pad + step * (width - pad * 2);
          const y = height - pad - (Math.min(100, Math.max(0, ev.score_after)) / 100) * (height - pad * 2);
          return [{ x, y, score: ev.score_after, label: ev.domain }];
        })
      : [];

  return (
    <section className="card quick-section" aria-labelledby="history-heading">
      <div className="quick-row-between">
        <div>
          <h2 id="history-heading">
            <BrainCircuit size={18} /> Hindsight Change History &amp; Score Trend
          </h2>
          <p>Every live or simulated Fix Pack logs an outcome event so future audits remember what worked.</p>
        </div>
        <span className="quick-badge">{events.length} logged</span>
      </div>

      {events.length === 0 ? (
        <div className="quick-empty">
          No optimization events logged yet. Run <strong>Generate Fix Pack</strong> on the demo site or any URL to
          record the first before/after memory event.
        </div>
      ) : (
        <>
          {points.length > 0 && (
            <div className="quick-chart-box">
              <svg viewBox={`0 0 ${width} ${height}`} className="quick-chart" role="img" aria-label="SEO score trend">
                <line x1={pad} y1={height - pad} x2={width - pad} y2={height - pad} stroke="var(--border)" />
                <line x1={pad} y1={pad} x2={width - pad} y2={pad} stroke="var(--border)" strokeDasharray="3 4" />
                {points.length > 1 && (
                  <polyline
                    fill="none"
                    stroke="var(--cyan)"
                    strokeWidth="2.5"
                    strokeLinejoin="round"
                    points={points.map((p) => `${p.x},${p.y}`).join(" ")}
                  />
                )}
                {points.map((p, idx) => (
                  <g key={idx}>
                    <circle cx={p.x} cy={p.y} r="4.5" fill="var(--cyan)" />
                    <text x={p.x} y={Math.max(12, p.y - 8)} textAnchor="middle" fill="var(--text)" fontSize="10">
                      {p.score}
                    </text>
                  </g>
                ))}
              </svg>
            </div>
          )}

          <div className="quick-table-wrap">
            <table className="quick-table">
              <thead>
                <tr>
                  <th>Domain</th>
                  <th>Mode</th>
                  <th>Change</th>
                  <th>Score</th>
                  <th>Hindsight</th>
                </tr>
              </thead>
              <tbody>
                {events.map((ev) => (
                  <tr key={ev.event_id}>
                    <td>
                      <code>{ev.domain}</code>
                    </td>
                    <td>
                      <span className={ev.mode === "live" ? "quick-badge live" : "quick-badge sim"}>
                        {ev.mode.toUpperCase()}
                      </span>
                    </td>
                    <td>{ev.change}</td>
                    <td>
                      <strong>
                        {ev.score_before} → {ev.score_after}
                      </strong>
                    </td>
                    <td>{ev.hindsight_synced ? "Synced" : "Local log"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
