import type { SseEvent } from "./api";
import type { FinalAnswer, Interrupt, ResumeResult, Turn } from "./types";

/** Pure turn state transitions, kept out of React so they can be unit-tested. */

export function applyEvent(t: Turn, e: SseEvent): Turn {
  switch (e.event) {
    case "thread":
      return { ...t, threadId: e.data.thread_id };
    case "final":
      return { ...t, answer: e.data as FinalAnswer };
    case "error":
      return { ...t, error: e.data?.message ?? "The assistant reported an error." };
    case "interrupt":
      return {
        ...t,
        pending: e.data as Interrupt,
        trace: [...t.trace, { type: "interrupt", ...e.data }],
      };
    default:
      return { ...t, trace: [...t.trace, { type: e.event, ...e.data }] };
  }
}

/** Called when the stream closes cleanly. */
export function finishStream(t: Turn, now: number): Turn {
  if (t.error && !t.answer) return { ...t, status: "error" };
  if (t.answer) return { ...t, status: "done", durationMs: now - t.startedAt };
  if (t.pending) return { ...t, status: "awaiting" };
  return { ...t, status: "error", error: "The response ended before an answer arrived." };
}

/** Apply the human's decision using the /api/resume response. */
export function applyResume(t: Turn, res: ResumeResult, now: number): Turn {
  const f = res.final;
  const rejected = res.decision === "reject";
  const answer: FinalAnswer = {
    text: f?.text || (rejected ? "Action rejected. No work order was created." : "Approved."),
    citations: f?.citations ?? [],
    confidence: f?.confidence ?? 1,
    flags: f?.flags ?? [],
  };
  return {
    ...t,
    status: "done",
    pending: undefined,
    answer,
    durationMs: now - t.startedAt,
    resolution: { decision: res.decision, work_order: res.work_order ?? null, created: !!res.work_order_created },
    trace: [...t.trace, { type: "approval", decision: res.decision, work_order_created: !!res.work_order_created }],
  };
}
