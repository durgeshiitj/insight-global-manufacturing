import { describe, expect, it } from "vitest";
import { sampleRecords, summarize, toRecords } from "../analytics";
import { mockChat } from "../mock";
import type { Turn } from "../types";

const mk = (conf: number, cites: number, ms: number, src: string[], flags: string[] = [], status: Turn["status"] = "done"): Turn => ({
  id: "x", question: "q", status, startedAt: Date.now(), durationMs: ms,
  trace: [{ type: "route", sources: src }],
  answer: { text: "", citations: Array(cites).fill({ doc_id: "d", title: "t", section: "s", snippet: "", score: 1 }), confidence: conf, flags },
});

describe("analytics", () => {
  it("summarises only completed answers", () => {
    const s = summarize(toRecords([mk(0.9, 2, 2000, ["safety"]), mk(0.7, 1, 4000, ["maintenance", "safety"]), mk(0.2, 0, 3000, [], ["abstain"]), mk(0.5, 1, 1, [], [], "error")]));
    expect(s.total).toBe(3);
    expect(s.groundedPct).toBeCloseTo(66.67, 1);
    expect(s.abstainPct).toBeCloseTo(33.33, 1);
    expect(s.avgSeconds).toBeCloseTo(3);
    expect(s.bySource.find((b) => b.source === "safety")!.count).toBe(2);
    expect(s.histogram.map((h) => h.count)).toEqual([1, 0, 1, 1]);
    expect(s.hoursSaved).toBeCloseTo(0.2);
    expect(s.perDay).toHaveLength(14);
  });
  it("handles zero answers without NaN", () => {
    const s = summarize([]);
    expect([s.groundedPct, s.avgSeconds, s.avgConfidence, s.hoursSaved]).toEqual([0, 0, 0, 0]);
  });
  it("sample data is deterministic", () => {
    expect(sampleRecords(1e12)).toEqual(sampleRecords(1e12));
  });
});

describe("demo mock", () => {
  it("normal question ends with final", async () => {
    const evs: string[] = [];
    await mockChat("greasing conveyor bearing", undefined, (e) => evs.push(e.event));
    expect(evs).toEqual(["thread", "route", "retrieve", "final"]);
  });
  it("work-order question pauses on interrupt (no final)", async () => {
    const evs: string[] = [];
    await mockChat("create a work order for the conveyor bearing", undefined, (e) => evs.push(e.event));
    expect(evs[evs.length - 1]).toBe("interrupt");
    expect(evs).not.toContain("final");
  });
  it("abort rejects with AbortError", async () => {
    const ctl = new AbortController();
    const p = mockChat("lockout", undefined, () => {}, ctl.signal);
    ctl.abort();
    await expect(p).rejects.toMatchObject({ name: "AbortError" });
  });
});
