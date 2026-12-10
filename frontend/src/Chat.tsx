import { useEffect, useRef, useState } from "react";
import { errorMessage } from "./api";
import type { Turn, UploadItem } from "./types";
import { ACCEPT } from "./uploads";
import { Banner, Confidence, Flag, Skeleton, SourceChip, Spinner, fmtSize } from "./ui";

const SUGGESTIONS = [
  "What are the lockout/tagout steps before servicing the press?",
  "How often should Line C conveyor bearings be greased?",
  "What's the torque spec for flange bolts and what if it's out of tolerance?",
];

interface Props {
  turns: Turn[];
  selectedId?: string;
  busy: boolean;
  awaiting: boolean;
  uploads: UploadItem[];
  onSend: (q: string) => void;
  onStop: () => void;
  onRetry: (t: Turn) => void;
  onDecide: (t: Turn, d: "approve" | "reject") => Promise<void>;
  onSelect: (id: string, openPanel?: boolean) => void;
  onAttach: (files: File[]) => void;
  onRemoveUpload: (id: string) => void;
}

export function Chat(p: Props) {
  const [input, setInput] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const last = p.turns[p.turns.length - 1];

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [p.turns.length, last?.status, last?.trace.length]);

  function submit() {
    const q = input.trim();
    if (!q || p.busy || p.awaiting) return;
    setInput("");
    p.onSend(q);
  }

  return (
    <section className="chat" aria-label="Conversation">
      <div className="messages" aria-live="polite">
        {p.turns.length === 0 && (
          <div className="welcome">
            <h2>Ask the floor documentation</h2>
            <p className="muted">
              Questions are routed to Safety, Maintenance or Quality documents. Every answer shows its sources and the steps the assistant took.
            </p>
            <div className="suggest">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="card-btn" onClick={() => p.onSend(s)}>{s}</button>
              ))}
            </div>
          </div>
        )}
        {p.turns.map((t) => (
          <TurnView key={t.id} t={t} selected={t.id === p.selectedId} p={p} />
        ))}
        <div ref={endRef} />
      </div>

      <div className="composer-wrap">
        {p.uploads.length > 0 && (
          <ul className="attach-list">
            {p.uploads.slice(0, 4).map((u) => (
              <li key={u.id} className={`attach ${u.status}`} title={u.message}>
                {u.status === "uploading" && <Spinner />}
                <span>{u.name}</span>
                <small>{fmtSize(u.size)}</small>
                <button aria-label={`Remove ${u.name}`} onClick={() => p.onRemoveUpload(u.id)}>×</button>
              </li>
            ))}
          </ul>
        )}
        <div className="composer">
          <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { p.onAttach([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <button className="icon-btn" onClick={() => fileRef.current?.click()} aria-label="Attach your own evidence" title="Attach your own document as evidence">＋</button>
          <textarea
            value={input}
            rows={1}
            maxLength={2000}
            placeholder={p.awaiting ? "Approve or reject the pending action first…" : "Ask about safety, maintenance, or quality…"}
            aria-label="Your question"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
          />
          {p.busy ? (
            <button className="btn" onClick={p.onStop}>Stop</button>
          ) : (
            <button className="btn primary" onClick={submit} disabled={!input.trim() || p.awaiting}>Send</button>
          )}
        </div>
        <small className="muted hint">Enter to send · Shift+Enter for a new line · {input.length}/2000</small>
      </div>
    </section>
  );
}

function TurnView({ t, selected, p }: { t: Turn; selected: boolean; p: Props }) {
  const a = t.answer;
  const route = t.trace.find((e) => e.type === "route") as { sources?: any[] } | undefined;
  const liveStep = t.trace.length ? "Retrieving and reasoning…" : "Routing your question…";
  return (
    <div className="turn">
      <div className="bubble user">{t.question}</div>
      <article className={`bubble bot ${selected ? "selected" : ""}`}>
        {t.status === "streaming" && (
          <>
            <Spinner label={liveStep} />
            <Skeleton />
          </>
        )}
        {t.status === "awaiting" && t.pending && <ApprovalCard t={t} onDecide={p.onDecide} />}
        {t.status === "error" && (
          <Banner tone="error" title="Couldn't get an answer" action={<button className="btn sm" onClick={() => p.onRetry(t)} disabled={p.busy}>Retry</button>}>
            {t.error}
          </Banner>
        )}
        {a && (
          <>
            <div className="answer">{a.text}</div>
            {t.resolution && (
              <p className={`small resolution ${t.resolution.decision}`}>
                {t.resolution.decision === "approve"
                  ? t.resolution.created ? "Approved: work order created." : "Approved, but no work order was created."
                  : "Rejected: nothing was created."}
              </p>
            )}
            {a.flags.length > 0 && (
              <div className="row-wrap">
                {a.flags.map((f) => <Flag key={f} name={f} />)}
              </div>
            )}
            <footer className="answer-foot">
              {route?.sources?.map((s) => <SourceChip key={s} source={s} />)}
              <Confidence value={a.confidence} kind="answer" />
              {t.demo && <span className="flag">Demo</span>}
              <button className="link" onClick={() => p.onSelect(t.id, true)}>
                {a.citations.length ? `${a.citations.length} source${a.citations.length > 1 ? "s" : ""} · ` : ""}Evidence &amp; trace
              </button>
            </footer>
          </>
        )}
      </article>
    </div>
  );
}

function ApprovalCard({ t, onDecide }: { t: Turn; onDecide: Props["onDecide"] }) {
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [err, setErr] = useState("");
  const pa = t.pending!;
  async function go(d: "approve" | "reject") {
    setBusy(d);
    setErr("");
    try {
      await onDecide(t, d);
    } catch (e) {
      setErr(errorMessage(e));
      setBusy(null);
    }
  }
  return (
    <div className="approval" role="group" aria-label="Approval required">
      <strong>Approval needed</strong>
      <p className="small">{pa.summary ?? "The assistant wants to create a work order."}</p>
      {pa.message && <div className="answer draft">{pa.message}</div>}
      {pa.action?.args && (
        <dl className="kv">
          {Object.entries(pa.action.args).map(([k, v]) => (
            <div key={k}><dt>{k.replace(/_/g, " ")}</dt><dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></div>
          ))}
        </dl>
      )}
      <div className="row-wrap">
        <button className="btn primary sm" disabled={!!busy} onClick={() => go("approve")}>Approve</button>
        <button className="btn sm" disabled={!!busy} onClick={() => go("reject")}>Reject</button>
        {busy && <Spinner label="Sending decision…" />}
      </div>
      {err && <p className="small err-text" role="alert">{err}</p>}
    </div>
  );
}
