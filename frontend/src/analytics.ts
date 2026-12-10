import type { Source, Turn } from "./types";

/** One answered question, reduced to what the business charts need. */
export interface Record_ {
  ts: number;
  sources: Source[];
  confidence: number;
  grounded: boolean; // answered with at least one citation
  abstained: boolean;
  ms: number;
}

/** Assumption shown in the UI: minutes a supervisor spends hunting through binders/SharePoint. */
export const MANUAL_LOOKUP_MIN = 6;

export function toRecords(turns: Turn[]): Record_[] {
  return turns
    .filter((t) => t.status === "done" && t.answer)
    .map((t) => {
      const route = t.trace.find((e) => e.type === "route") as { sources?: Source[] } | undefined;
      const a = t.answer!;
      const grounded = a.citations.length > 0;
      return {
        ts: t.startedAt,
        sources: route?.sources ?? [],
        confidence: a.confidence,
        grounded,
        abstained: a.flags.includes("abstain") || (!grounded && a.confidence < 0.5),
        ms: t.durationMs ?? 0,
      };
    });
}

/** Deterministic sample so the dashboard is never empty in a demo. Clearly labelled in the UI. */
export function sampleRecords(now = Date.now()): Record_[] {
  let s = 7;
  const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
  const out: Record_[] = [];
  const day = 86_400_000;
  for (let d = 13; d >= 0; d--) {
    const n = 3 + Math.floor(rnd() * 6) + (13 - d) / 3;
    for (let i = 0; i < n; i++) {
      const r = rnd();
      const sources: Source[] = r < 0.38 ? ["maintenance"] : r < 0.68 ? ["safety"] : r < 0.9 ? ["quality"] : ["safety", "maintenance"];
      const abstained = rnd() < 0.09;
      const confidence = abstained ? 0.15 + rnd() * 0.3 : 0.55 + rnd() * 0.42;
      out.push({
        ts: now - d * day + Math.floor(rnd() * 8 * 3_600_000),
        sources,
        confidence,
        grounded: !abstained,
        abstained,
        ms: 1800 + Math.floor(rnd() * 3200),
      });
    }
  }
  return out;
}

export interface Summary {
  total: number;
  groundedPct: number;
  abstainPct: number;
  avgConfidence: number;
  avgSeconds: number;
  hoursSaved: number;
  bySource: { source: Source; count: number }[];
  histogram: { label: string; count: number }[];
  perDay: { label: string; count: number }[];
}

export function summarize(rs: Record_[], days = 14): Summary {
  const total = rs.length;
  const pct = (n: number) => (total ? (n / total) * 100 : 0);
  const grounded = rs.filter((r) => r.grounded).length;
  const abstained = rs.filter((r) => r.abstained).length;
  const bySource = (["safety", "maintenance", "quality"] as Source[]).map((source) => ({
    source,
    count: rs.filter((r) => r.sources.includes(source)).length,
  }));
  const bins = ["<40%", "40–60%", "60–80%", "80–100%"];
  const histogram = bins.map((label) => ({ label, count: 0 }));
  for (const r of rs) {
    const c = r.confidence;
    histogram[c < 0.4 ? 0 : c < 0.6 ? 1 : c < 0.8 ? 2 : 3].count++;
  }
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const perDay = Array.from({ length: days }, (_, i) => {
    const d = new Date(start);
    d.setDate(d.getDate() - (days - 1 - i));
    const from = d.getTime();
    return {
      label: d.toLocaleDateString(undefined, { month: "short", day: "numeric" }),
      count: rs.filter((r) => r.ts >= from && r.ts < from + 86_400_000).length,
    };
  });
  const timed = rs.filter((r) => r.ms > 0);
  return {
    total,
    groundedPct: pct(grounded),
    abstainPct: pct(abstained),
    avgConfidence: total ? (rs.reduce((a, r) => a + r.confidence, 0) / total) * 100 : 0,
    avgSeconds: timed.length ? timed.reduce((a, r) => a + r.ms, 0) / timed.length / 1000 : 0,
    hoursSaved: (grounded * MANUAL_LOOKUP_MIN) / 60,
    bySource,
    histogram,
    perDay,
  };
}
