// Thin client for the TrueDate API (src/truedate/api/app.py). Vite proxies /api -> :8000.
export const API = "/api";

export class ApiError extends Error {
  constructor(public status: number, msg: string) { super(msg); }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + path, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail ?? msg; } catch { /* not json */ }
    throw new ApiError(r.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.json() as Promise<T>;
}

export const get = <T,>(p: string) => req<T>(p);
export const post = <T,>(p: string, body?: unknown) =>
  req<T>(p, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

// ---- shapes (subset of what the API returns) --------------------------------------
export type Band = { p10: string; p50: string; p90: string };

export type ItemRow = {
  id: string; type: string; vendor: string; po_number: string; ros_date: string;
  planned_delivery: string | null; vendor_claimed_delivery: string | null; truedate: Band;
  p_miss_ros: number; confidence: string; needs_human: boolean; model_version: string;
  open_actions: number; pending_approvals: number; messages_in: number; security_flags: number;
};

export type Driver = { signal: string; effect_days: number; evidence_ids: string[] };
export type Source = { message_id: string; attachment?: string | null; quote: string };
export type Forecast = {
  item_id: string; as_of: string; vendor_claimed_delivery: string | null; truedate: Band; ros_date: string;
  p_miss_ros: number; confidence: string; needs_human: boolean; drivers: Driver[]; sources: Source[];
  model_version: string;
};

export type Action = {
  id: string; item_id: string | null; kind: string; payload: Record<string, unknown>; idempotency_key: string;
  status: string; reason: string; created_at: string; executed_at: string | null; approval_id: string | null;
  irreversible: boolean; attempts: number; reconciled: boolean; last_error: string | null;
  milestone: string | null; effect: string | null;
};

export type Approval = {
  id: string; action_id: string; state_hash: string; requested_at: string; expires_at: string; status: string;
  decided_by: string | null; note: string | null; action: Action; item_id: string | null; reason: string | null;
  snapshot: Record<string, unknown> | null; diff: Record<string, [unknown, unknown]> | null;
  replaces: string | null; invalidated_at: string | null; decided_at: string | null;
  current_forecast: Band | null; energization: string;
};

export type Milestone = {
  type: string; planned_date: string | null; claimed_date: string | null; proven: boolean; evidence_grade: number;
};

export type ThreadMsg = {
  id: string; direction: "in" | "out"; from?: string; to?: string; subject: string; sim_time: string;
  body: string | null; untrusted?: boolean; duplicate_of?: string | null; attachments?: string[];
  idempotency_key?: string;
};

export type ItemDetail = {
  item: { id: string; type: string; vendor: { name: string; contact_email: string }; po_number: string;
          ros_date: string; planned: Record<string, string> };
  summary: ItemRow; forecast: Forecast;
  forecast_history: { as_of: string; p10: string; p50: string; p90: string; p_miss_ros: number }[];
  ledger: { version: number; source?: string; milestones: Milestone[] };
  thread: ThreadMsg[]; actions: Action[]; approvals: Approval[]; security_flags: Record<string, unknown>[];
};

export type ChaosEntry = {
  wall_time: string; sim_time: string; reason: string; recovery_ms: number;
  recovery: { outbox: { reconciled: number; resent: number; unknown: number }; due_wakes: number;
              events_replayed: number };
};

export type Status = {
  sim_time: string; clock_mode: "external" | "internal"; scenario: string;
  project: { name: string; energization: string }; job_id: string | null; events: number;
  actions_by_status: Record<string, number>; emails_sent: number; reconciled_after_crash: number;
  dedup_hits: number; pending_approvals: number;
  usage: { input_tokens: number; output_tokens: number; cost_usd: number; llm_calls: number; latency_ms: number };
  kills: number; chaos_log: ChaosEntry[]; last_error: string | null; kill_mid_send_armed: boolean;
};

export type EventRow = {
  event_id: string; seq: number; stream: string; type: string; sim_time: string; wall_time: string;
  payload: Record<string, unknown>; causation_id: string | null;
  llm: { model: string; input_tokens: number; output_tokens: number; cost_usd: number; latency_ms: number } | null;
};

export type PlanItem = {
  id: string; type: string; vendor: string; vendor_email: string; po_number: string; ros_date: string;
  milestones: { type: string; planned_date: string | null }[];
};
export type Plan = {
  planner: string; project: { name: string; energization: string }; items: PlanItem[];
  cadence: { high_risk_days: number; low_risk_days: number };
};
