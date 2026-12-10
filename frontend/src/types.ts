/**
 * Mirrors backend/app/schemas.py (the shared contract). The backend owns these
 * shapes: if they change there, change them here and nowhere else in the UI.
 */
export type Source = "safety" | "maintenance" | "quality";

export interface Citation {
  doc_id: string;
  title: string;
  section: string;
  snippet: string;
  score: number;
}

export interface RouteDecision {
  sources: Source[];
  confidence: number;
  needs_clarification: boolean;
  rationale: string;
}

export interface FinalAnswer {
  text: string;
  citations: Citation[];
  confidence: number;
  flags: string[];
}

export interface ErrorBody {
  code: string;
  message: string;
}

export interface Health {
  llm: string; // "ok" | "missing_api_key" | "api_down"
  vectorstore: string;
  chunks: number;
}

/**
 * Trace events come from state["trace"]; each is sent as an SSE event named
 * after `type` with the whole object as data. Only `route` is defined today,
 * so everything else is rendered generically (see Trace.tsx).
 */
export interface TraceEvent {
  type: string;
  [key: string]: unknown;
}

/** `interrupt` SSE payload: the stream pauses (no `final`) until a human decides. */
export interface Interrupt {
  interrupt_id: string;
  kind?: string;
  summary?: string;
  action?: { tool?: string; args?: Record<string, unknown> } & Record<string, unknown>;
  /** The guarded draft answer that rides on the interrupt. */
  message?: string;
  thread_id?: string;
}

/** Response of POST /api/resume. */
export interface ResumeResult {
  thread_id?: string;
  decision: "approve" | "reject";
  work_order?: Record<string, unknown> | null;
  work_order_created?: boolean;
  final?: Partial<FinalAnswer>;
}

export type TurnStatus = "streaming" | "awaiting" | "done" | "error";

export interface Turn {
  id: string;
  question: string;
  status: TurnStatus;
  startedAt: number;
  durationMs?: number;
  trace: TraceEvent[];
  answer?: FinalAnswer;
  error?: string;
  threadId?: string;
  demo?: boolean;
  /** Set while status === "awaiting": an action needs the supervisor's approval. */
  pending?: Interrupt;
  resolution?: { decision: "approve" | "reject"; work_order?: Record<string, unknown> | null; created: boolean };
}

export type UploadStatus = "uploading" | "uploaded" | "local" | "error";

export interface UploadItem {
  id: string;
  name: string;
  size: number;
  source: Source | "auto";
  status: UploadStatus;
  message?: string;
}

/** Item of GET /api/documents -> { count, documents: DocumentInfo[] }. */
export interface DocumentInfo {
  doc_id: string;
  title: string;
  source: Source;
  doc_type?: string;
  version?: string;
  effective?: string;
}

/** GET /api/sources. */
export interface SourceStats {
  ready: boolean;
  degraded: boolean;
  chunks: number;
  by_source: Partial<Record<Source, number>>;
}

export const SOURCE_META: Record<Source, { label: string; blurb: string; color: string }> = {
  safety: {
    label: "Safety",
    blurb: "Lockout/tagout, PPE, incident response, hazard procedures",
    color: "var(--c-safety)",
  },
  maintenance: {
    label: "Maintenance",
    blurb: "Equipment manuals, PM schedules, fault diagnosis",
    color: "var(--c-maint)",
  },
  quality: {
    label: "Quality",
    blurb: "Inspection specs, tolerances, nonconformance handling",
    color: "var(--c-quality)",
  },
};
