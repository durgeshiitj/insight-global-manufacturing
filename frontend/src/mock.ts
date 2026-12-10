import type { Citation, FinalAnswer, ResumeResult, Source } from "./types";
import type { SseEvent } from "./api";

/** Demo mode: simulates the backend stream so the UI can be shown before the agent is wired. */

interface Canned {
  match: RegExp;
  sources: Source[];
  rationale: string;
  answer: FinalAnswer;
}

const cite = (
  doc_id: string,
  title: string,
  section: string,
  snippet: string,
  score: number,
): Citation => ({ doc_id, title, section, snippet, score });

const CANNED: Canned[] = [
  {
    match: /lock|loto|tagout|energy|isolate/i,
    sources: ["safety"],
    rationale: "Mentions lockout/tagout, an energy-isolation procedure covered by Safety SOPs.",
    answer: {
      text:
        "Before servicing the press you must apply lockout/tagout on every energy source:\n" +
        "1. Notify affected operators and shut the machine down normally.\n" +
        "2. Isolate electrical, hydraulic and pneumatic sources and apply your personal lock and tag [1].\n" +
        "3. Release or block stored energy (hydraulic accumulators, springs) [1].\n" +
        "4. Verify zero energy with a try-start before touching the machine [2].",
      confidence: 0.91,
      flags: [],
      citations: [
        cite("SAF-004", "Lockout/Tagout Program", "§5.2 Applying controls", "Each authorized employee shall affix a personal lock and tag to every energy-isolating device before servicing begins. Stored or residual energy must be relieved, disconnected, restrained or otherwise rendered safe.", 0.88),
        cite("SAF-004", "Lockout/Tagout Program", "§5.4 Verification", "Before work begins, verify isolation by attempting to start the machine. Return controls to neutral after the test.", 0.81),
      ],
    },
  },
  {
    match: /bearing|conveyor|vibrat|lubric|grease|pm\b|preventive/i,
    sources: ["maintenance"],
    rationale: "Asks about conveyor bearing service interval: maintenance manual territory.",
    answer: {
      text:
        "Conveyor drive bearings are greased every 500 operating hours or monthly, whichever comes first [1]. " +
        "Use NLGI 2 lithium-complex grease and stop at 2-3 pump strokes per fitting to avoid seal blowout [1]. " +
        "Vibration above 7.1 mm/s RMS on the drive-end bearing should trigger an inspection work order [2].",
      confidence: 0.84,
      flags: [],
      citations: [
        cite("MNT-112", "Conveyor Line C Maintenance Manual", "§3.1 Lubrication schedule", "Drive-end and non-drive-end bearings: NLGI 2 lithium-complex grease, 2-3 strokes, every 500 h or monthly.", 0.86),
        cite("MNT-090", "Condition Monitoring Guide", "§2.3 Vibration alert limits", "Overall velocity above 7.1 mm/s RMS (ISO 10816 zone C) requires inspection within one shift.", 0.74),
      ],
    },
  },
  {
    match: /torque|tolerance|spec|inspect|reject|defect|ncr|quality|gauge/i,
    sources: ["quality"],
    rationale: "Question about acceptance limits and handling nonconforming parts: Quality standards.",
    answer: {
      text:
        "The flange bolt torque spec is 85 N·m ±5% (80.75–89.25 N·m) [1]. A part outside that window is nonconforming: " +
        "tag it, move it to the red-tag cage and open an NCR before the next shift [2].",
      confidence: 0.78,
      flags: [],
      citations: [
        cite("QC-210", "Assembly Inspection Standard", "Table 4: Fastener torque", "Flange M12 bolts, class 10.9: 85 N·m, tolerance ±5%. Calibrated click wrench required.", 0.8),
        cite("QC-033", "Nonconforming Material Procedure", "§4 Containment", "Tag and segregate nonconforming product immediately; raise an NCR in the QMS before end of shift.", 0.71),
      ],
    },
  },
];

const FALLBACK: Canned = {
  match: /./,
  sources: [],
  rationale: "No confident match in Safety, Maintenance or Quality documents.",
  answer: {
    text:
      "I couldn't find this in the Safety, Maintenance or Quality documents I can search, so I won't guess. " +
      "Try naming the machine, procedure or part number, or upload the relevant document.",
    confidence: 0.2,
    flags: ["abstain"],
    citations: [],
  },
};

const wait = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });

const WORK_ORDER = /work order|create a ticket|raise a ticket|schedule (a )?repair/i;

export async function mockResume(decision: "approve" | "reject"): Promise<ResumeResult> {
  await wait(600);
  return decision === "approve"
    ? {
        decision,
        work_order_created: true,
        work_order: { work_order_id: "WO-DEMO-1042" },
        final: { text: "Work order WO-DEMO-1042 created for the Line C conveyor bearing inspection.", citations: [], confidence: 1, flags: [] },
      }
    : { decision, work_order_created: false, final: { text: "Understood: no work order was created.", citations: [], confidence: 1, flags: [] } };
}

export async function mockChat(
  message: string,
  threadId: string | undefined,
  onEvent: (e: SseEvent) => void,
  signal?: AbortSignal,
) {
  const wantsWO = WORK_ORDER.test(message);
  const hit = wantsWO ? CANNED[1] : CANNED.find((c) => c.match.test(message)) ?? FALLBACK;
  onEvent({ event: "thread", data: { thread_id: threadId ?? `demo-${Date.now().toString(36)}` } });
  await wait(450, signal);
  onEvent({
    event: "route",
    data: {
      type: "route",
      sources: hit.sources,
      confidence: hit.sources.length ? 0.9 : 0.3,
      needs_clarification: false,
      rationale: hit.rationale,
    },
  });
  await wait(650, signal);
  onEvent({
    event: "retrieve",
    data: {
      type: "retrieve",
      count: hit.answer.citations.length,
      sources: hit.sources,
      top_score: hit.answer.citations[0]?.score ?? 0,
    },
  });
  await wait(700, signal);
  if (wantsWO) {
    onEvent({
      event: "interrupt",
      data: {
        interrupt_id: "demo-wo-1",
        kind: "approval",
        summary: "draft_work_order: title=Inspect Line C conveyor drive bearing, priority=high",
        action: { tool: "draft_work_order", args: { title: "Inspect Line C conveyor drive bearing", priority: "high", equipment: "CONV-C1" } },
        message: hit.answer.text,
      },
    });
    return;
  }
  onEvent({ event: "final", data: hit.answer });
}
