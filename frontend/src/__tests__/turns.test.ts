import { describe, expect, it } from "vitest";
import { applyEvent, applyResume, finishStream } from "../turns";
import type { Turn } from "../types";

const base = (): Turn => ({ id: "1", question: "q", status: "streaming", startedAt: 1000, trace: [] });
const run = (evs: [string, any][]) => evs.reduce((t, [event, data]) => applyEvent(t, { event, data }), base());
const FINAL = { text: "Answer [1]", citations: [{ doc_id: "A", title: "T", section: "s", snippet: "x", score: 0.8 }], confidence: 0.9, flags: ["extractive"] };

describe("turn state", () => {
  it("normal turn: thread -> route -> final => done with trace", () => {
    const t = finishStream(run([["thread", { thread_id: "t1" }], ["route", { type: "route", sources: ["safety"] }], ["final", FINAL]]), 3000);
    expect(t).toMatchObject({ status: "done", threadId: "t1", durationMs: 2000 });
    expect(t.trace.map((e) => e.type)).toEqual(["route"]);
  });
  it("interrupt without final => awaiting (not an error)", () => {
    const intr = { interrupt_id: "i1", kind: "approval", summary: "draft_work_order", message: "Draft", action: { tool: "draft_work_order", args: { title: "x" } } };
    const t = finishStream(run([["thread", { thread_id: "t1" }], ["interrupt", intr]]), 2000);
    expect(t.status).toBe("awaiting");
    expect(t.pending?.interrupt_id).toBe("i1");
    expect(t.error).toBeUndefined();
  });
  it("approve => done, uses resume.final, records work order", () => {
    const waiting = finishStream(run([["interrupt", { interrupt_id: "i1" }]]), 2000);
    const t = applyResume(waiting, { decision: "approve", work_order_created: true, work_order: { id: "WO1" }, final: FINAL }, 5000);
    expect(t).toMatchObject({ status: "done", pending: undefined, resolution: { decision: "approve", created: true } });
    expect(t.answer?.citations).toHaveLength(1);
  });
  it("reject without final => sensible fallback text", () => {
    const t = applyResume(finishStream(run([["interrupt", { interrupt_id: "i1" }]]), 2000), { decision: "reject" }, 5000);
    expect(t.answer?.text).toMatch(/no work order/i);
    expect(t.resolution?.created).toBe(false);
  });
  it("backend error event => error with its message", () => {
    const t = finishStream(run([["error", { code: "INTERNAL_ERROR", message: "Please retry." }]]), 2000);
    expect(t).toMatchObject({ status: "error", error: "Please retry." });
  });
  it("empty stream => error", () => {
    expect(finishStream(run([]), 2000).status).toBe("error");
  });
});
