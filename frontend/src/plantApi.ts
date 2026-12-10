/**
 * Client for the plant-data REST API (backend/app/api/routes.py). Added by the backend engineer.
 * Errors are the shared ErrorBody {code, message}; 404 here means "not found", not "endpoint missing".
 */
import { ApiError } from "./api";

export interface PmStatus { state: "ok" | "due_soon" | "overdue"; days_until_due: number; due_date: string }
export interface Equipment {
  id: string; name: string; type: string; line: string; location: string; status: "running" | "idle" | "fault" | "maintenance";
  criticality: string; open_faults: string[]; next_pm_due: string; pm_status: PmStatus;
}
export interface ErrorCodeInfo {
  code: string; equipment_type: string; title: string; severity: string; safety_critical: boolean; description: string;
  probable_causes: string[]; immediate_action: string; procedure_id: string; warnings: string[]; active_on_equipment?: boolean;
}
export interface WorkOrder {
  id: string; equipment_id: string; title: string; description: string; priority: "P1" | "P2" | "P3" | "P4";
  error_code: string | null; requested_by: string; status: "pending_approval" | "approved" | "rejected";
  created_at: string; decided_by: string | null; decided_at: string | null; notes: string[];
}
export interface PmReport {
  as_of: string; within_days: number;
  overdue: { id: string; name: string; criticality: string; due_date: string; days_until_due: number }[];
  due_soon: { id: string; name: string; criticality: string; due_date: string; days_until_due: number }[];
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, init);
  } catch {
    throw new ApiError("Can't reach the assistant API. Is the backend running on :8000?", "network");
  }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(body.message ?? `Request failed (HTTP ${r.status})`, body.code ?? `http_${r.status}`, r.status);
  return body as T;
}

const json = (method: string, data: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

export const listEquipment = () => call<{ count: number; equipment: Equipment[] }>("/api/equipment").then((r) => r.equipment);
export const getPmDue = (withinDays = 14) => call<PmReport>(`/api/maintenance/pm-due?within_days=${withinDays}`);
export const lookupErrorCode = (code: string, equipmentId?: string) =>
  call<ErrorCodeInfo>(`/api/error-codes/${encodeURIComponent(code)}${equipmentId ? `?equipment_id=${encodeURIComponent(equipmentId)}` : ""}`);
export const listWorkOrders = () => call<{ count: number; work_orders: WorkOrder[] }>("/api/work-orders").then((r) => r.work_orders);
export const decideWorkOrder = (id: string, decision: "approve" | "reject", approver: string) =>
  call<WorkOrder>(`/api/work-orders/${encodeURIComponent(id)}/decision`, json("POST", { decision, approver }));
