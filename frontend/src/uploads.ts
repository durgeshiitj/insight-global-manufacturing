import { useCallback, useState } from "react";
import { ApiError, errorMessage, uploadDocument } from "./api";
import type { Source, UploadItem } from "./types";

export const ACCEPT = ".pdf,.docx,.txt,.md,.csv";
export const MAX_BYTES = 25 * 1024 * 1024;

/**
 * Upload queue shared by the composer and the Sources page.
 * If /api/documents isn't shipped yet the file is kept as "local" (not searchable)
 * so the flow is demonstrable and nothing is silently lost.
 */
export function useUploads(userId: string, threadId?: string, demo?: boolean) {
  const [items, setItems] = useState<UploadItem[]>([]);

  const patch = (id: string, p: Partial<UploadItem>) =>
    setItems((xs) => xs.map((x) => (x.id === id ? { ...x, ...p } : x)));

  const add = useCallback(
    async (files: File[], source: Source | "auto" = "auto") => {
      for (const f of files) {
        const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
        const base = { id, name: f.name, size: f.size, source };
        const ext = "." + (f.name.split(".").pop() ?? "").toLowerCase();
        if (!ACCEPT.split(",").includes(ext)) {
          setItems((xs) => [{ ...base, status: "error", message: "Unsupported type. Use PDF, DOCX, TXT, MD or CSV." }, ...xs]);
          continue;
        }
        if (f.size > MAX_BYTES) {
          setItems((xs) => [{ ...base, status: "error", message: "Larger than 25 MB." }, ...xs]);
          continue;
        }
        setItems((xs) => [{ ...base, status: "uploading" }, ...xs]);
        if (demo) {
          await new Promise((r) => setTimeout(r, 700));
          patch(id, { status: "local", message: "Demo mode: stored in this browser only." });
          continue;
        }
        try {
          await uploadDocument(f, { user_id: userId, thread_id: threadId, source: source === "auto" ? undefined : source });
          patch(id, { status: "uploaded", message: "Indexed and searchable." });
        } catch (e) {
          if (e instanceof ApiError && e.unavailable)
            patch(id, { status: "local", message: "Upload API isn't available yet. Kept in this browser, not searchable." });
          else patch(id, { status: "error", message: errorMessage(e) });
        }
      }
    },
    [userId, threadId, demo],
  );

  const remove = (id: string) => setItems((xs) => xs.filter((x) => x.id !== id));
  return { items, add, remove };
}
