import { useCallback, useEffect, useRef, useState } from "react";
import { Chat } from "./Chat";
import { Insights } from "./Insights";
import { Plant } from "./Plant";
import { SidePanel } from "./SidePanel";
import { Sources } from "./Sources";
import { errorMessage, getHealth, resume, streamChat, type SseEvent } from "./api";
import { mockChat, mockResume } from "./mock";
import { applyEvent, applyResume, finishStream } from "./turns";
import type { Health, Turn } from "./types";
import { useUploads } from "./uploads";
import { Banner } from "./ui";

const USER_ID = "demo-supervisor"; // TODO: replace with real auth identity
const HISTORY_KEY = "fsa.history.v1";
const MODE_KEY = "fsa.demo";
type View = "ask" | "insights" | "sources" | "plant";

function loadHistory(): Turn[] {
  try {
    const raw: Turn[] = JSON.parse(localStorage.getItem(HISTORY_KEY) ?? "[]");
    // A turn that was streaming when the tab closed can never finish.
    return raw.map((t) => (t.status === "streaming" ? { ...t, status: "error", error: "Interrupted. Retry to run it again." } : t));
  } catch {
    return [];
  }
}

export default function App() {
  const [view, setView] = useState<View>("ask");
  const [turns, setTurns] = useState<Turn[]>(loadHistory);
  const [threadId, setThreadId] = useState<string>();
  const [selectedId, setSelectedId] = useState<string>();
  const [panelOpen, setPanelOpen] = useState(false);
  const [demo, setDemo] = useState(() => localStorage.getItem(MODE_KEY) === "1");
  const [health, setHealth] = useState<Health | null>(null);
  const [healthState, setHealthState] = useState<"loading" | "ok" | "down">("loading");
  const abortRef = useRef<AbortController | null>(null);
  const uploads = useUploads(USER_ID, threadId, demo);

  const busy = turns.some((t) => t.status === "streaming");
  const awaiting = turns.some((t) => t.status === "awaiting");
  const selected = turns.find((t) => t.id === selectedId) ?? turns[turns.length - 1];

  useEffect(() => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(turns.slice(-100)));
  }, [turns]);
  useEffect(() => localStorage.setItem(MODE_KEY, demo ? "1" : "0"), [demo]);

  const checkHealth = useCallback(() => {
    setHealthState("loading");
    getHealth()
      .then((h) => {
        setHealth(h);
        setHealthState("ok");
      })
      .catch(() => {
        setHealth(null);
        setHealthState("down");
      });
  }, []);
  useEffect(checkHealth, [checkHealth]);

  const patch = (id: string, p: Partial<Turn> | ((t: Turn) => Partial<Turn>)) =>
    setTurns((ts) => ts.map((t) => (t.id === id ? { ...t, ...(typeof p === "function" ? p(t) : p) } : t)));

  const send = useCallback(
    async (question: string) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      setTurns((ts) => [...ts, { id, question, status: "streaming", startedAt: Date.now(), trace: [], demo, threadId }]);
      setSelectedId(id);
      const ctl = new AbortController();
      abortRef.current = ctl;
      let tid = threadId;

      const onEvent = (e: SseEvent) => {
        if (e.event === "thread") {
          tid = e.data.thread_id;
          setThreadId(tid);
        }
        patch(id, (t) => applyEvent(t, e));
      };

      try {
        if (demo) await mockChat(question, tid, onEvent, ctl.signal);
        else await streamChat({ thread_id: tid, user_id: USER_ID, message: question }, onEvent, ctl.signal);
        patch(id, (t) => finishStream(t, Date.now()));
      } catch (e) {
        const stopped = e instanceof DOMException && e.name === "AbortError";
        patch(id, (t) => ({ ...t, status: "error", error: stopped ? "Stopped." : t.error ?? errorMessage(e) }));
        if (!stopped) checkHealth();
      } finally {
        abortRef.current = null;
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [threadId, demo, checkHealth],
  );

  /** Throws on failure so the approval card can show the error and let the user retry. */
  const decide = useCallback(async (t: Turn, decision: "approve" | "reject") => {
    if (!t.pending || !t.threadId) throw new Error("This action can no longer be approved.");
    const res = t.demo ? await mockResume(decision) : await resume(t.threadId, t.pending.interrupt_id, decision);
    setTurns((ts) => ts.map((x) => (x.id === t.id ? applyResume(x, res, Date.now()) : x)));
  }, []);

  function newChat() {
    abortRef.current?.abort();
    setThreadId(undefined);
    setTurns([]);
    setSelectedId(undefined);
  }

  const llmWarn = healthState === "ok" && health && health.llm !== "ok";

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden>◈</span>
          <div>
            <strong>Floor Supervisor Assistant</strong>
            <small className="muted">Safety · Maintenance · Quality</small>
          </div>
        </div>
        <nav className="nav" aria-label="Main">
          {(["ask", "plant", "insights", "sources"] as View[]).map((v) => (
            <button key={v} aria-current={view === v ? "page" : undefined} onClick={() => setView(v)}>
              {v === "ask" ? "Ask" : v === "plant" ? "Plant" : v === "insights" ? "Insights" : "Sources"}
            </button>
          ))}
        </nav>
        <div className="top-actions">
          <button className={`pill ${demo ? "demo" : healthState}`} onClick={checkHealth} title="Click to re-check the API">
            <i aria-hidden />
            {demo ? "Demo mode" : healthState === "loading" ? "Connecting…" : healthState === "ok" ? "API connected" : "API offline"}
          </button>
          <label className="switch" title="Simulate the backend with canned answers">
            <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} />
            <span>Demo</span>
          </label>
        </div>
      </header>

      {!demo && healthState === "down" && (
        <Banner
          tone="error"
          title="Can't reach the backend"
          action={<div className="row-wrap"><button className="btn sm" onClick={checkHealth}>Retry</button><button className="btn sm primary" onClick={() => setDemo(true)}>Use demo mode</button></div>}
        >
          Start it with <code>make dev-api</code> (port 8000).
        </Banner>
      )}
      {!demo && llmWarn && (
        <Banner tone="warn" title="Language model isn't configured">
          Backend reports <code>{health!.llm}</code>. Add <code>ANTHROPIC_API_KEY</code> to <code>backend/.env</code>; answers will be scaffold placeholders until then.
        </Banner>
      )}

      <main className={`main view-${view}`}>
        {view === "ask" && (
          <div className={`ask ${panelOpen ? "panel-open" : ""}`}>
            <div className="chat-col">
              {turns.length > 0 && (
                <div className="chat-tools">
                  <button className="btn sm" onClick={newChat}>New chat</button>
                </div>
              )}
              <Chat
                turns={turns}
                selectedId={selected?.id}
                busy={busy}
                awaiting={awaiting}
                uploads={uploads.items}
                onSend={send}
                onStop={() => abortRef.current?.abort()}
                onRetry={(t) => send(t.question)}
                onDecide={decide}
                onSelect={(id, open) => {
                  setSelectedId(id);
                  if (open) setPanelOpen(true);
                }}
                onAttach={(f) => uploads.add(f)}
                onRemoveUpload={uploads.remove}
              />
            </div>
            <SidePanel turn={selected} onClose={() => setPanelOpen(false)} />
          </div>
        )}
        {view === "plant" && <Plant userId={USER_ID} />}
        {view === "insights" && <Insights turns={turns} demo={demo} />}
        {view === "sources" && (
          <Sources health={health} demo={demo} uploads={uploads.items} onAdd={uploads.add} onRemove={uploads.remove} />
        )}
      </main>
    </div>
  );
}
