import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "./api";
import {
  decideWorkOrder, getPmDue, listEquipment, listWorkOrders, lookupErrorCode,
  type Equipment, type ErrorCodeInfo, type PmReport, type WorkOrder,
} from "./plantApi";
import { Banner, Skeleton, Spinner } from "./ui";

const PM_LABEL = { ok: "On schedule", due_soon: "Due soon", overdue: "Overdue" } as const;

export function Plant({ userId }: { userId: string }) {
  const [equipment, setEquipment] = useState<Equipment[]>();
  const [pm, setPm] = useState<PmReport>();
  const [orders, setOrders] = useState<WorkOrder[]>([]);
  const [error, setError] = useState<string>();
  const [code, setCode] = useState<ErrorCodeInfo>();
  const [lookupErr, setLookupErr] = useState<string>();
  const [busyId, setBusyId] = useState<string>();
  const [query, setQuery] = useState("");

  const load = useCallback(() => {
    setError(undefined);
    Promise.all([listEquipment(), getPmDue(14), listWorkOrders()])
      .then(([e, p, w]) => { setEquipment(e); setPm(p); setOrders(w); })
      .catch((e) => setError(errorMessage(e)));
  }, []);
  useEffect(load, [load]);

  async function lookup(c: string, equipmentId?: string) {
    setLookupErr(undefined);
    setCode(undefined);
    try { setCode(await lookupErrorCode(c.trim(), equipmentId)); }
    catch (e) { setLookupErr(errorMessage(e)); }
  }

  async function decide(id: string, decision: "approve" | "reject") {
    setBusyId(id);
    try {
      const wo = await decideWorkOrder(id, decision, userId);
      setOrders((os) => os.map((o) => (o.id === wo.id ? wo : o)));
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusyId(undefined); }
  }

  if (error && !equipment)
    return (
      <div className="pad">
        <Banner tone="error" title="Can't load plant data" action={<button className="btn sm" onClick={load}>Retry</button>}>{error}</Banner>
      </div>
    );
  if (!equipment) return <div className="pad"><Skeleton lines={5} /></div>;

  const pending = orders.filter((o) => o.status === "pending_approval");
  return (
    <div className="plant pad">
      <h2>Plant floor</h2>
      <p className="muted">Live equipment, maintenance and work orders from the backend. Data is synthetic.</p>
      {error && <Banner tone="error" title="Something failed">{error}</Banner>}
      {pm && pm.overdue.length > 0 && (
        <Banner tone="warn" title={`${pm.overdue.length} preventive maintenance task${pm.overdue.length > 1 ? "s" : ""} overdue`}>
          {pm.overdue.map((o) => `${o.id} (${-o.days_until_due} days)`).join(", ")}
        </Banner>
      )}

      <h3 className="plant-h">Equipment</h3>
      <table className="table">
        <thead><tr><th>Machine</th><th>Line</th><th>Status</th><th>Criticality</th><th>Preventive maintenance</th><th>Open faults</th></tr></thead>
        <tbody>
          {equipment.map((e) => (
            <tr key={e.id}>
              <td data-label="Machine"><strong>{e.id}</strong><div className="muted small">{e.name}</div></td>
              <td data-label="Line">{e.line}</td>
              <td data-label="Status"><span className={`plant-tag st-${e.status}`}>{e.status}</span></td>
              <td data-label="Criticality">{e.criticality}</td>
              <td data-label="PM"><span className={`plant-tag pm-${e.pm_status.state}`}>{PM_LABEL[e.pm_status.state]}</span> <span className="muted small">{e.pm_status.due_date}</span></td>
              <td data-label="Faults">
                {e.open_faults.length ? e.open_faults.map((f) => (
                  <button key={f} className="btn sm" onClick={() => lookup(f, e.id)}>{f}</button>
                )) : <span className="muted">none</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3 className="plant-h">Error code lookup</h3>
      <form className="row-wrap" onSubmit={(ev) => { ev.preventDefault(); if (query.trim()) lookup(query); }}>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. E101, P210" aria-label="Error code" maxLength={40} />
        <button className="btn primary sm" type="submit" disabled={!query.trim()}>Look up</button>
      </form>
      {lookupErr && <Banner tone="error" title="Lookup failed">{lookupErr}</Banner>}
      {code && (
        <div className={`plant-card ${code.safety_critical ? "danger" : ""}`}>
          <strong>{code.code} · {code.title}</strong> <span className="plant-tag">{code.severity}</span>
          {code.warnings.map((w) => <p key={w} className="plant-warn">{w}</p>)}
          <p>{code.description}</p>
          <p><b>Do now:</b> {code.immediate_action}</p>
          <p className="muted small">Likely causes: {code.probable_causes.join("; ")}. Procedure: {code.procedure_id}</p>
        </div>
      )}

      <h3 className="plant-h">Work orders {pending.length > 0 && <span className="count">{pending.length} pending</span>}</h3>
      {orders.length === 0 ? <p className="muted">No work orders yet. Ask the assistant to raise one.</p> : (
        <ul className="plant-wo">
          {orders.map((o) => (
            <li key={o.id}>
              <div>
                <strong>{o.id}</strong> · {o.equipment_id} · <span className={`plant-tag pr-${o.priority}`}>{o.priority}</span>
                <div>{o.title}</div>
                <div className="muted small">{o.status.replace("_", " ")}{o.decided_by ? ` by ${o.decided_by}` : ""}{o.notes[0] ? ` · ${o.notes[0]}` : ""}</div>
              </div>
              {o.status === "pending_approval" && (
                <div className="row-wrap">
                  {busyId === o.id ? <Spinner /> : <>
                    <button className="btn sm primary" onClick={() => decide(o.id, "approve")}>Approve</button>
                    <button className="btn sm" onClick={() => decide(o.id, "reject")}>Reject</button>
                  </>}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <button className="btn sm" onClick={load}>Refresh</button>
    </div>
  );
}
