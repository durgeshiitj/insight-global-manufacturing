import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Chat } from "../Chat";
import { SidePanel } from "../SidePanel";
import { AreaTrend, Columns, HBars } from "../charts";
import { Flag } from "../ui";
import type { Turn } from "../types";

const noop = () => {};
const props = { busy: false, awaiting: false, uploads: [], onSend: noop, onStop: noop, onRetry: noop, onDecide: async () => {}, onSelect: noop, onAttach: noop, onRemoveUpload: noop };
const turn = (p: Partial<Turn>): Turn => ({ id: "1", question: "How do I lock out the press?", status: "done", startedAt: 1, trace: [], ...p });
const html = (turns: Turn[], extra = {}) => renderToStaticMarkup(<Chat {...props} {...extra} turns={turns} />);

describe("render", () => {
  it("empty state offers suggestions", () => {
    expect(html([])).toContain("Ask the floor documentation");
  });
  it("streaming shows a loading state", () => {
    const h = html([turn({ status: "streaming" })]);
    expect(h).toContain("Routing your question");
    expect(h).toContain("skeleton");
  });
  it("error shows message and Retry", () => {
    const h = html([turn({ status: "error", error: "Can't reach the assistant API." })]);
    expect(h).toContain("Couldn&#x27;t get an answer");
    expect(h).toContain("Can&#x27;t reach the assistant API.");
    expect(h).toContain("Retry");
  });
  it("awaiting shows approval card with draft + args, and blocks sending", () => {
    const h = html(
      [turn({ status: "awaiting", threadId: "t", pending: { interrupt_id: "i", summary: "draft_work_order", message: "Draft text", action: { args: { title: "Inspect bearing", priority: "high" } } } })],
      { awaiting: true },
    );
    expect(h).toContain("Approval needed");
    expect(h).toContain("Draft text");
    expect(h).toContain("Inspect bearing");
    expect(h).toContain("Approve");
    expect(h).toContain("Approve or reject the pending action first");
  });
  it("done answer shows citations count, sources, confidence, flags", () => {
    const h = html([turn({ trace: [{ type: "route", sources: ["safety"] }], answer: { text: "Step 1", citations: [{ doc_id: "A", title: "T", section: "s", snippet: "x", score: 0.8 }], confidence: 0.7, flags: ["extractive", "safety_paraphrase"] } })]);
    expect(h).toContain("1 source");
    expect(h).toContain("Safety");
    expect(h).toContain("70%");
    expect(h).toContain("Quoted from documents");
    expect(h).toContain("verify against the SOP");
  });
  it("evidence panel lists citation title, section and snippet", () => {
    const h = renderToStaticMarkup(<SidePanel onClose={noop} turn={turn({ answer: { text: "a", confidence: 1, flags: [], citations: [{ doc_id: "SOP-1", title: "Lockout/Tagout", section: "§3 Procedure", snippet: "Apply lock and tag", score: 0.78 }] } })} />);
    expect(h).toContain("Lockout/Tagout");
    expect(h).toContain("§3 Procedure");
    expect(h).toContain("Apply lock and tag");
  });
  it("flags: known, pii prefix, unknown", () => {
    expect(renderToStaticMarkup(<Flag name="safety_bypass" />)).toContain("danger");
    expect(renderToStaticMarkup(<Flag name="pii:email" />)).toContain("Personal data detected (email)");
    expect(renderToStaticMarkup(<Flag name="brand_new_flag" />)).toContain("brand new flag");
  });
  it("charts render with accessible labels", () => {
    expect(renderToStaticMarkup(<HBars data={[{ label: "Safety", value: 3, color: "red" }]} />)).toContain("Safety");
    expect(renderToStaticMarkup(<Columns data={[{ label: "<40%", count: 2 }]} />)).toContain("aria-label");
    expect(renderToStaticMarkup(<AreaTrend data={[{ label: "Dec 1", count: 1 }, { label: "Dec 2", count: 3 }]} />)).toContain("Questions per day");
  });
});
