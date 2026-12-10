import { useEffect, useMemo, useState } from "react";
import { getSources } from "./api";
import { AreaTrend, Columns, HBars } from "./charts";
import { MANUAL_LOOKUP_MIN, sampleRecords, summarize, toRecords } from "./analytics";
import { SOURCE_META, type Source, type Turn } from "./types";

function Kpi({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <strong>{value}</strong>
      {sub && <small className="muted">{sub}</small>}
    </div>
  );
}

export function Insights({ turns, demo }: { turns: Turn[]; demo: boolean }) {
  const [coverage, setCoverage] = useState<Partial<Record<Source, number>> | null>(null);
  useEffect(() => {
    if (demo) return setCoverage(null);
    getSources().then((s) => setCoverage(s.by_source)).catch(() => setCoverage(null));
  }, [demo]);
  const live = useMemo(() => toRecords(turns), [turns]);
  const isSample = live.length < 5; // too little real usage to chart meaningfully
  const s = useMemo(() => summarize(isSample ? sampleRecords() : live), [isSample, live]);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>Impact insights</h2>
          <p className="muted">How supervisors use the assistant, and whether answers can be trusted.</p>
        </div>
        {isSample && (
          <span className="flag" title="Fewer than 5 real answers in this browser">
            Sample data · {live.length}/5 real answers so far
          </span>
        )}
      </div>

      <div className="kpis">
        <Kpi label="Questions answered" value={String(s.total)} sub="last 14 days" />
        <Kpi label="Grounded in documents" value={`${s.groundedPct.toFixed(0)}%`} sub="answers with ≥1 citation" />
        <Kpi label="Est. time saved" value={`${s.hoursSaved.toFixed(1)} h`} sub={`assumes ${MANUAL_LOOKUP_MIN} min per manual lookup`} />
        <Kpi label="Avg response" value={`${s.avgSeconds.toFixed(1)} s`} sub={`avg confidence ${s.avgConfidence.toFixed(0)}%`} />
      </div>

      <div className="grid-2">
        <section className="card">
          <h3>Demand by documentation area</h3>
          <p className="muted small">Where supervisors need answers most: informs which manuals to digitise or fix first.</p>
          <HBars
            data={s.bySource.map((b) => ({ label: SOURCE_META[b.source].label, value: b.count, color: SOURCE_META[b.source].color }))}
          />
        </section>
        <section className="card">
          <h3>Answer confidence</h3>
          <p className="muted small">Low-confidence answers are where documents are missing or unclear.</p>
          <Columns data={s.histogram} />
          <p className="small">
            <b>{s.abstainPct.toFixed(0)}%</b> of questions had no supporting evidence: candidates for new uploads.
          </p>
        </section>
      </div>

      {coverage && (
        <section className="card">
          <h3>Evidence coverage</h3>
          <p className="muted small">Indexed passages per area. Compare with demand above: high demand and thin coverage means add documents there.</p>
          <HBars data={(Object.keys(SOURCE_META) as Source[]).map((k) => ({ label: SOURCE_META[k].label, value: coverage[k] ?? 0, color: SOURCE_META[k].color }))} />
        </section>
      )}

      <section className="card">
        <h3>Questions per day</h3>
        <AreaTrend data={s.perDay} />
      </section>
    </div>
  );
}
