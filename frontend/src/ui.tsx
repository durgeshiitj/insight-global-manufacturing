import type { ReactNode } from "react";
import { SOURCE_META, type Source } from "./types";

export function SourceChip({ source }: { source: Source }) {
  const m = SOURCE_META[source];
  return (
    <span className="chip" style={{ ["--chip" as string]: m.color }}>
      <i aria-hidden /> {m.label}
    </span>
  );
}

const CONF_HELP = {
  routing: "How sure the router is about which document set (safety, maintenance, quality) to search. It says nothing about whether the answer is right.",
  answer: "A heuristic for this answer: how well the cited passages matched the question, reduced by guard warnings. It is not a probability of being correct; check the citations.",
} as const;

/** `kind` says which score this is. Routing and answer confidence are different numbers and must not look alike. */
export function Confidence({ value, kind = "answer" }: { value: number; kind?: "routing" | "answer" }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  const tone = pct >= 75 ? "high" : pct >= 50 ? "mid" : "low";
  const label = kind === "routing" ? "Routing" : "Answer";
  return (
    <span className={`conf ${tone}`} title={`${label} confidence ${pct}%. ${CONF_HELP[kind]}`}>
      <small className="conf-kind">{label}</small>
      <span className="conf-track" aria-hidden>
        <span style={{ width: `${pct}%` }} />
      </span>
      <b>{pct}%</b>
      <span className="sr">{label.toLowerCase()} confidence</span>
    </span>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spin-wrap" role="status">
      <span className="spin" aria-hidden />
      {label && <span>{label}</span>}
    </span>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="skeleton" aria-hidden>
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} style={{ width: `${100 - i * 14}%` }} />
      ))}
    </div>
  );
}

export function Banner({
  tone,
  title,
  children,
  action,
}: {
  tone: "error" | "warn" | "info";
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className={`banner ${tone}`} role={tone === "error" ? "alert" : "status"}>
      <div>
        <strong>{title}</strong>
        {children && <p>{children}</p>}
      </div>
      {action}
    </div>
  );
}

/** label + tone for backend flags (guardrails.py / nodes.py). Unknown flags fall back to the raw name. */
const FLAGS: Record<string, { label: string; tone?: "warn" | "danger" }> = {
  stub: { label: "Scaffold response" },
  extractive: { label: "Quoted from documents (no AI summary)" },
  abstain: { label: "Not enough evidence", tone: "warn" },
  clarify: { label: "Needs clarification", tone: "warn" },
  refused: { label: "Request refused", tone: "danger" },
  escalate: { label: "Escalate to a supervisor", tone: "danger" },
  ungrounded: { label: "Not fully supported by sources", tone: "warn" },
  uncited: { label: "Missing citations", tone: "warn" },
  safety_critical: { label: "Safety-critical", tone: "danger" },
  safety_sensitive: { label: "Safety-sensitive", tone: "warn" },
  safety_paraphrase: { label: "Safety text was reworded: verify against the SOP", tone: "warn" },
  safety_procedure: { label: "Safety procedure" },
  safety_bypass: { label: "Safety bypass blocked", tone: "danger" },
  prompt_injection: { label: "Suspicious instructions ignored", tone: "danger" },
};

export function Flag({ name }: { name: string }) {
  if (name.startsWith("pii:")) return <span className="flag warn">{`Personal data detected (${name.slice(4)})`}</span>;
  const f = FLAGS[name];
  return <span className={`flag ${f?.tone ?? ""}`}>{f?.label ?? name.replace(/_/g, " ")}</span>;
}

export function timeAgo(ts: number) {
  const s = Math.max(1, Math.round((Date.now() - ts) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(ts).toLocaleDateString();
}

export function fmtSize(n: number) {
  return n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1048576).toFixed(1)} MB`;
}
