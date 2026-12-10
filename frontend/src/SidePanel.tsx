import { useState } from "react";
import type { Interrupt, RouteDecision, TraceEvent, Turn } from "./types";
import { Confidence, SourceChip, Spinner } from "./ui";

type Tab = "evidence" | "trace";

export function SidePanel({ turn, onClose }: { turn?: Turn; onClose: () => void }) {
  const [tab, setTab] = useState<Tab>("evidence");
  const n = turn?.answer?.citations.length ?? 0;
  return (
    <aside className="panel" aria-label="Evidence and agent trace">
      <header className="panel-head">
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "evidence"} onClick={() => setTab("evidence")}>
            Evidence{n > 0 && <span className="count">{n}</span>}
          </button>
          <button role="tab" aria-selected={tab === "trace"} onClick={() => setTab("trace")}>
            Agent trace{turn && turn.trace.length > 0 && <span className="count">{turn.trace.length}</span>}
          </button>
        </div>
        <button className="icon-btn close-mobile" onClick={onClose} aria-label="Close panel">×</button>
      </header>
      <div className="panel-body">
        {!turn ? (
          <p className="muted pad">Ask a question, then select an answer to see where it came from.</p>
        ) : tab === "evidence" ? (
          <Evidence turn={turn} />
        ) : (
          <Trace turn={turn} />
        )}
      </div>
    </aside>
  );
}

function Evidence({ turn }: { turn: Turn }) {
  if (turn.status === "streaming") return <p className="pad"><Spinner label="Gathering evidence…" /></p>;
  if (turn.status === "awaiting") return <p className="pad muted">Evidence will be shown once you approve or reject the pending action.</p>;
  const cites = turn.answer?.citations ?? [];
  if (!cites.length)
    return (
      <div className="empty pad">
        <strong>No citations for this answer</strong>
        <p className="muted">
          {turn.status === "error"
            ? "The request failed before evidence was retrieved."
            : "The assistant didn't find supporting passages. Treat this answer as unverified, or upload the relevant document."}
        </p>
      </div>
    );
  return (
    <ol className="evidence">
      {cites.map((c, i) => (
        <li key={i} id={`cite-${turn.id}-${i + 1}`}>
          <div className="ev-top">
            <span className="ev-n">{i + 1}</span>
            <div>
              <strong>{c.title}</strong>
              <div className="muted small">{c.doc_id} · {c.section}</div>
            </div>
            <span className="ev-score" title="Retrieval similarity">{Math.round(c.score * 100)}%</span>
          </div>
          <blockquote>{c.snippet}</blockquote>
        </li>
      ))}
    </ol>
  );
}

function Trace({ turn }: { turn: Turn }) {
  return (
    <ol className="trace">
      {turn.trace.length === 0 && turn.status !== "streaming" && (
        <li className="muted pad">No trace events were recorded.</li>
      )}
      {turn.trace.map((e, i) => (
        <li key={i} className="step">
          <span className="dot" aria-hidden />
          <TraceStep e={e} />
        </li>
      ))}
      {turn.status === "streaming" && (
        <li className="step live"><span className="dot" aria-hidden /><Spinner label="Working…" /></li>
      )}
      {turn.status === "error" && (
        <li className="step err"><span className="dot" aria-hidden /><span>Failed: {turn.error}</span></li>
      )}
    </ol>
  );
}

const TITLES: Record<string, string> = {
  agent: "Drafted answer",
  route: "Routed question",
  retrieve: "Searched documents",
  tool: "Called tool",
  guard: "Safety check",
  interrupt: "Approval needed",
};

function TraceStep({ e }: { e: TraceEvent }) {
  if (e.type === "route") {
    const r = e as unknown as RouteDecision & { type: string };
    return (
      <div>
        <strong>{TITLES.route}</strong>
        <div className="row-wrap">
          {r.sources.length ? r.sources.map((s) => <SourceChip key={s} source={s} />) : <span className="muted small">no source matched</span>}
          <Confidence value={r.confidence} kind="routing" />
        </div>
        {r.rationale && <p className="muted small">{r.rationale}</p>}
        {r.needs_clarification && <p className="small warn-text">Needs clarification from the user.</p>}
      </div>
    );
  }
  if (e.type === "interrupt") {
    const i = e as unknown as Interrupt;
    return (
      <div>
        <strong>{TITLES.interrupt}</strong>
        <p className="muted small">{i.summary ?? "Waiting for the supervisor's decision."}</p>
      </div>
    );
  }
  if (e.type === "approval") {
    return (
      <div>
        <strong>Supervisor decision</strong>
        <p className="muted small">
          {e.decision === "approve" ? (e.work_order_created ? "Approved. Work order created." : "Approved.") : "Rejected."}
        </p>
      </div>
    );
  }
  if (e.type === "retrieve") {
    const docs = (e.docs as string[] | undefined) ?? [];
    return (
      <div>
        <strong>{TITLES.retrieve}</strong>
        <p className="small">
          {String(e.count ?? 0)} passages{typeof e.top_score === "number" ? ` · best match ${Math.round(e.top_score * 100)}%` : ""}
        </p>
        {docs.length > 0 && <div className="row-wrap">{docs.map((d) => <code key={d}>{d}</code>)}</div>}
        {e.degraded === true && <p className="small warn-text">Search ran in degraded mode; results may be incomplete.</p>}
      </div>
    );
  }
  // Generic renderer so new backend event types show up without a UI change.
  const { type, ...rest } = e;
  const entries = Object.entries(rest);
  return (
    <div>
      <strong>{TITLES[type] ?? type.replace(/_/g, " ")}</strong>
      {entries.length > 0 && (
        <dl className="kv">
          {entries.map(([k, v]) => (
            <div key={k}>
              <dt>{k.replace(/_/g, " ")}</dt>
              <dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
