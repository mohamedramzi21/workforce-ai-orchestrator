import type { ApprovalDecisionResponse, Application, ApplicationDetail, ChatbotConversationMessage, ChatbotDraft, ChatbotTurnResponse, Renewal, ScanResponse, ShadowFinding, SpendSummary, WorkflowRequest, WorkflowResult, UnusedLicense, ReviewWorkflowSummary } from "./types";
export const API_BASE = (import.meta.env.VITE_API_BASE ?? "/api").replace(/\/$/, "");
const devRoleHeaders: Record<string, string> = import.meta.env.DEV ? { "X-WAO-User": "demo.operator", "X-WAO-Roles": "IT,SECURITY,FINANCE,HR" } : {};
async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(API_BASE + path, { ...init, headers: { ...devRoleHeaders, ...(init.headers ?? {}) } });
  if (!response.ok) {
    let detail = response.statusText;
    try { const body = await response.json(); detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body); } catch { /* Corps non JSON. */ }
    throw new Error("Erreur " + response.status + " : " + detail);
  }
  return response.json() as Promise<T>;
}
function json(method: string, body?: unknown): RequestInit { return { method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }; }
export function createWorkflow(request: WorkflowRequest): Promise<WorkflowResult> { return apiRequest("/workflows", json("POST", request)); }
export function sendChatMessage(message: string, draft: ChatbotDraft, history: ChatbotConversationMessage[] = []): Promise<ChatbotTurnResponse> { return apiRequest("/chat", json("POST", { message, draft, history })); }
export function decideWorkflowApproval(id: string, decision: "APPROVE" | "REJECT"): Promise<ApprovalDecisionResponse> { return apiRequest("/approvals/" + id + "/decision", json("POST", { decision })); }
export function fetchApplications(filters: { category?: string; sanctionStatus?: string } = {}): Promise<Application[]> {
  const query = new URLSearchParams(); if (filters.category) query.set("category", filters.category); if (filters.sanctionStatus) query.set("sanction_status", filters.sanctionStatus);
  return apiRequest("/saas/applications" + (query.size ? "?" + query.toString() : ""));
}
export function fetchApplication(id: string): Promise<ApplicationDetail> { return apiRequest("/saas/applications/" + id); }
export function fetchRenewals(days: number): Promise<Renewal[]> { return apiRequest("/saas/renewals?within_days=" + days); }
export function fetchUnusedLicenses(days: number): Promise<UnusedLicense[]> { return apiRequest("/saas/licenses/unused?inactive_days=" + days); }
export function fetchSpendSummary(): Promise<SpendSummary> { return apiRequest("/saas/spend/summary"); }
export function startShadowScan(): Promise<ScanResponse> { return apiRequest("/shadow-it/scans", json("POST")); }
export function fetchShadowFindings(filters: { status?: string; risk?: string; aiTool?: boolean } = {}): Promise<ShadowFinding[]> {
  const query = new URLSearchParams(); if (filters.status) query.set("status", filters.status); if (filters.risk) query.set("risk", filters.risk); if (filters.aiTool !== undefined) query.set("ai_tool", String(filters.aiTool));
  return apiRequest("/shadow-it/findings" + (query.size ? "?" + query.toString() : ""));
}
export function decideShadowFinding(id: string, decision: "ACCEPT" | "BLOCK" | "REVIEW"): Promise<ShadowFinding> { return apiRequest("/shadow-it/findings/" + id + "/decision", json("POST", { decision })); }
const KEY = "wao.history.v1";
export function loadHistory(): WorkflowResult[] { try { return JSON.parse(localStorage.getItem(KEY) ?? "[]") as WorkflowResult[]; } catch { return []; } }
export function saveHistory(items: WorkflowResult[]): void { try { localStorage.setItem(KEY, JSON.stringify(items.slice(0, 50))); } catch { /* Ignore storage errors. */ } }

export function createLicenseReviewWorkflows(days: number): Promise<ReviewWorkflowSummary[]> {
  return apiRequest("/saas/licenses/unused/review-workflows?inactive_days=" + days, json("POST"));
}
