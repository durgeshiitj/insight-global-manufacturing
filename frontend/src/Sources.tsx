import { useEffect, useRef, useState } from "react";
import { ApiError, errorMessage, getSources, listDocuments } from "./api";
import { SOURCE_META, type DocumentInfo, type Health, type Source, type SourceStats, type UploadItem } from "./types";
import { ACCEPT } from "./uploads";
import { Banner, Skeleton, Spinner, fmtSize } from "./ui";

interface Props {
  health: Health | null;
  demo: boolean;
  uploads: UploadItem[];
  onAdd: (files: File[], source: Source | "auto") => void;
  onRemove: (id: string) => void;
}

export function Sources({ health, demo, uploads, onAdd, onRemove }: Props) {
  const [docs, setDocs] = useState<DocumentInfo[] | null>(null);
  const [stats, setStats] = useState<SourceStats | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "unavailable" | "error">("loading");
  const [err, setErr] = useState("");
  const [target, setTarget] = useState<Source | "auto">("auto");
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  function load() {
    if (demo) {
      setDocs([]);
      setState("ready");
      return;
    }
    setState("loading");
    getSources().then(setStats).catch(() => setStats(null));
    listDocuments()
      .then((d) => {
        setDocs(d);
        setState("ready");
      })
      .catch((e) => {
        if (e instanceof ApiError && e.unavailable) setState("unavailable");
        else {
          setErr(errorMessage(e));
          setState("error");
        }
      });
  }
  useEffect(load, [demo]);

  const counts = (s: Source) => docs?.filter((d) => d.source === s).length;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>Sources &amp; evidence</h2>
          <p className="muted">
            The assistant only answers from these documents.
            {health && health.chunks > 0 ? ` ${health.chunks} indexed passages.` : ""}
          </p>
        </div>
      </div>

      <div className="grid-3">
        {(Object.keys(SOURCE_META) as Source[]).map((s) => (
          <div key={s} className="card source-card" style={{ ["--chip" as string]: SOURCE_META[s].color }}>
            <h3><i aria-hidden /> {SOURCE_META[s].label}</h3>
            <p className="muted small">{SOURCE_META[s].blurb}</p>
            <strong>{state === "loading" ? "…" : counts(s) ?? "–"}</strong>
            <small className="muted"> documents{stats?.by_source?.[s] != null ? ` · ${stats.by_source[s]} passages` : ""}</small>
          </div>
        ))}
      </div>

      <section className="card">
        <h3>Add your own evidence</h3>
        <p className="muted small">
          Upload site-specific procedures, OEM manuals or inspection sheets. Files become searchable and answers will cite them.
        </p>
        <div className="row-wrap">
          <label className="small" htmlFor="target">Document type</label>
          <select id="target" value={target} onChange={(e) => setTarget(e.target.value as Source | "auto")}>
            <option value="auto">Auto-detect</option>
            {(Object.keys(SOURCE_META) as Source[]).map((s) => (
              <option key={s} value={s}>{SOURCE_META[s].label}</option>
            ))}
          </select>
        </div>
        <div
          className={`drop ${drag ? "over" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); onAdd([...e.dataTransfer.files], target); }}
        >
          <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { onAdd([...(e.target.files ?? [])], target); e.target.value = ""; }} />
          <p><b>Drag files here</b> or <button className="link" onClick={() => fileRef.current?.click()}>browse</button></p>
          <small className="muted">PDF, DOCX, TXT, MD, CSV · up to 25 MB each</small>
        </div>

        {uploads.length > 0 && (
          <ul className="uploads">
            {uploads.map((u) => (
              <li key={u.id} className={u.status}>
                <div>
                  <strong>{u.name}</strong> <small className="muted">{fmtSize(u.size)}</small>
                  <div className="small">
                    {u.status === "uploading" ? <Spinner label="Uploading…" /> : <span className={`status ${u.status}`}>{u.message}</span>}
                  </div>
                </div>
                <button className="icon-btn" aria-label={`Remove ${u.name}`} onClick={() => onRemove(u.id)}>×</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h3>Document library</h3>
        {state === "loading" && <Skeleton lines={3} />}
        {state === "unavailable" && (
          <Banner tone="info" title="Document library API not available yet">
            The backend doesn't expose <code>GET /api/documents</code> yet. Uploads will appear here once it does.
          </Banner>
        )}
        {state === "error" && (
          <Banner tone="error" title="Couldn't load documents" action={<button className="btn sm" onClick={load}>Retry</button>}>
            {err}
          </Banner>
        )}
        {state === "ready" && docs && docs.length === 0 && <p className="muted">No documents indexed yet.</p>}
        {state === "ready" && docs && docs.length > 0 && (
          <table className="table">
            <thead><tr><th>Title</th><th>Area</th><th>Type</th><th>Version</th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.doc_id}>
                  <td data-label="Title">{d.title}<br /><small className="muted">{d.doc_id}</small></td>
                  <td data-label="Area">{SOURCE_META[d.source]?.label ?? d.source}</td>
                  <td data-label="Type">{d.doc_type ?? "–"}</td>
                  <td data-label="Version">{d.version ?? "–"}{d.effective ? ` · ${d.effective}` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
