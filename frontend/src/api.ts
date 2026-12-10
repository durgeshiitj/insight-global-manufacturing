import type { DocumentInfo, ErrorBody, Health, ResumeResult, Source, SourceStats } from "./types";

export type SseEvent = { event: string; data: any };

/** Typed API failure. `unavailable` = endpoint not built yet (404/405/501). */
export class ApiError extends Error {
  constructor(
    message: string,
    public code: string,
    public status?: number,
  ) {
    super(message);
  }
  get unavailable() {
    return this.status === 404 || this.status === 405 || this.status === 501;
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  let body: Partial<ErrorBody> & { detail?: unknown } = {};
  try {
    body = await res.json();
  } catch {
    /* non-JSON error body */
  }
  const detail = typeof body.detail === "string" ? body.detail : undefined;
  return new ApiError(
    body.message ?? detail ?? `Request failed (HTTP ${res.status})`,
    body.code ?? `http_${res.status}`,
    res.status,
  );
}

function networkError(e: unknown): Error {
  if (e instanceof DOMException && e.name === "AbortError") return e;
  if (e instanceof ApiError) return e;
  return new ApiError("Can't reach the assistant API. Is the backend running on :8000?", "network");
}

/** POST + read an SSE stream, invoking onEvent per event. */
export async function streamChat(
  body: { thread_id?: string; user_id: string; message: string },
  onEvent: (e: SseEvent) => void,
  signal?: AbortSignal,
) {
  let res: Response;
  try {
    res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    throw networkError(e);
  }
  if (!res.ok) throw await toApiError(res);
  if (!res.body) throw new ApiError("The server returned an empty response.", "empty");

  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    let chunk: ReadableStreamReadResult<Uint8Array>;
    try {
      chunk = await reader.read();
    } catch (e) {
      throw networkError(e);
    }
    if (chunk.done) break;
    buf += dec.decode(chunk.value, { stream: true }).replace(/\r\n/g, "\n");
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trim());
      }
      if (!data.length) continue;
      try {
        onEvent({ event, data: JSON.parse(data.join("\n")) });
      } catch {
        /* ignore malformed event, keep streaming */
      }
    }
  }
}

export async function getHealth(): Promise<Health> {
  const r = await fetch("/api/health");
  if (!r.ok) throw await toApiError(r);
  return r.json();
}

/** Human-in-the-loop decision for a pending action (ResumeRequest). */
export async function resume(
  thread_id: string,
  interrupt_id: string,
  decision: "approve" | "reject",
  edits?: Record<string, unknown>,
): Promise<ResumeResult> {
  let r: Response;
  try {
    r = await fetch("/api/resume", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread_id, interrupt_id, decision, edits: edits ?? null }),
    });
  } catch (e) {
    throw networkError(e);
  }
  if (!r.ok) throw await toApiError(r);
  return r.json();
}

/**
 * Bring-your-own evidence. POST is NOT in the backend yet (it answers 405); proposed contract:
 *   POST /api/documents  multipart: file, user_id, source? ("safety"|...), thread_id?  -> DocumentInfo
 * Callers treat ApiError.unavailable as "not shipped yet".
 */
export async function uploadDocument(
  file: File,
  opts: { user_id: string; source?: Source; thread_id?: string },
): Promise<DocumentInfo> {
  const form = new FormData();
  form.append("file", file);
  form.append("user_id", opts.user_id);
  if (opts.source) form.append("source", opts.source);
  if (opts.thread_id) form.append("thread_id", opts.thread_id);
  let r: Response;
  try {
    r = await fetch("/api/documents", { method: "POST", body: form });
  } catch (e) {
    throw networkError(e);
  }
  if (!r.ok) throw await toApiError(r);
  return r.json();
}

/** GET /api/documents answers { count, documents[] }; a bare array is tolerated too. */
export async function listDocuments(): Promise<DocumentInfo[]> {
  let r: Response;
  try {
    r = await fetch("/api/documents");
  } catch (e) {
    throw networkError(e);
  }
  if (!r.ok) throw await toApiError(r);
  const body = await r.json();
  const docs = Array.isArray(body) ? body : body?.documents;
  if (!Array.isArray(docs)) throw new ApiError("Unexpected document list format.", "bad_response");
  return docs;
}

export async function getSources(): Promise<SourceStats> {
  let r: Response;
  try {
    r = await fetch("/api/sources");
  } catch (e) {
    throw networkError(e);
  }
  if (!r.ok) throw await toApiError(r);
  return r.json();
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : "Something went wrong.";
}
