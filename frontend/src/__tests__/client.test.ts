import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, listDocuments, resume, streamChat, uploadDocument } from "../api";

const enc = new TextEncoder();
const stream = (parts: string[], status = 200) =>
  new Response(new ReadableStream({ start(c) { parts.forEach((p) => c.enqueue(enc.encode(p))); c.close(); } }), { status });
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const mockFetch = (f: (u: string, i?: RequestInit) => Response | Promise<Response>) => vi.stubGlobal("fetch", vi.fn(f));
afterEach(() => vi.unstubAllGlobals());

describe("streamChat", () => {
  it("parses CRLF events split across chunks", async () => {
    const raw = 'event: thread\r\ndata: {"thread_id":"t1"}\r\n\r\nevent: final\r\ndata: {"text":"hi"}\r\n\r\n';
    mockFetch(() => stream([raw.slice(0, 7), raw.slice(7, 40), raw.slice(40, 61), raw.slice(61)]));
    const got: string[] = [];
    await streamChat({ user_id: "u", message: "x" }, (e) => got.push(e.event));
    expect(got).toEqual(["thread", "final"]);
  });
  it("turns an ErrorBody response into ApiError", async () => {
    mockFetch(() => json({ code: "INVALID_INPUT", message: "message: too short" }, 422));
    await expect(streamChat({ user_id: "u", message: "" }, () => {})).rejects.toMatchObject({ code: "INVALID_INPUT", status: 422, message: "message: too short" });
  });
  it("maps a network failure to a friendly error", async () => {
    mockFetch(() => { throw new TypeError("fetch failed"); });
    await expect(streamChat({ user_id: "u", message: "x" }, () => {})).rejects.toMatchObject({ code: "network" });
  });
});

describe("documents", () => {
  const doc = { doc_id: "SOP-1", title: "LOTO", source: "safety", doc_type: "sop", version: "5.2" };
  it("unwraps { count, documents }", async () => {
    mockFetch(() => json({ count: 1, documents: [doc] }));
    expect(await listDocuments()).toEqual([doc]);
  });
  it("accepts a bare array", async () => {
    mockFetch(() => json([doc]));
    expect(await listDocuments()).toEqual([doc]);
  });
  it("rejects an unknown shape", async () => {
    mockFetch(() => json({ nope: 1 }));
    await expect(listDocuments()).rejects.toMatchObject({ code: "bad_response" });
  });
  it("flags a 405 upload as unavailable", async () => {
    mockFetch(() => json({ detail: "Method Not Allowed" }, 405));
    const err = await uploadDocument(new File(["x"], "a.txt"), { user_id: "u" }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.unavailable).toBe(true);
  });
});

describe("resume", () => {
  it("posts the decision and returns the body", async () => {
    const fn = vi.fn(() => json({ decision: "approve", work_order_created: true, final: { text: "ok" } }));
    vi.stubGlobal("fetch", fn);
    const res = await resume("t", "i", "approve");
    expect(res.work_order_created).toBe(true);
    expect(JSON.parse((fn.mock.calls[0] as any)[1].body)).toMatchObject({ thread_id: "t", interrupt_id: "i", decision: "approve" });
  });
  it("surfaces 404 NOT_FOUND", async () => {
    mockFetch(() => json({ code: "NOT_FOUND", message: "Unknown thread" }, 404));
    await expect(resume("t", "i", "reject")).rejects.toMatchObject({ code: "NOT_FOUND" });
  });
});
