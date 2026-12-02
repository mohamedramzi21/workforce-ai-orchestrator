export type EventType = "ONBOARDING" | "OFFBOARDING";
export type WorkflowStatus = "NEEDS_APPROVAL" | "SIMULATION_VERIFIED" | "REJECTED" | "FAILED" | string;
export interface WorkflowRequest { employee_id: string; email: string; full_name: string; event_type: EventType; effective_at: string; department: string; job_title: string; }
export interface ApprovalRecord { id: string; workflow_id: string; action_id: string | null; approver_id: string | null; decision: string; comment: string | null; decided_at: string | null; created_at: string; }
export interface WorkflowResult extends WorkflowRequest { workflow_id: string; status: WorkflowStatus; approval_granted?: boolean; approvals: ApprovalRecord[]; discovered_resources: Resource[]; proposed_actions: ProposedAction[]; execution_results: Record<string, unknown>[]; risk_findings: unknown[]; risk_level: string; llm_advisory?: string | null; audit_events: AuditEvent[]; messages: string[]; }
export interface Resource { provider: string; external_id: string; resource_type: string; access_level: string; ownership_type: string; status: string; }
export interface ProposedAction { action: string; provider: string; resource_id: string; resource_type: string; requires_approval: boolean; }
export interface AuditEvent { id: string; workflow_id: string; employee_id: string; event_type: EventType; status: string; execution_mode: string; }
export interface ChatbotDraft { workflow_intent: boolean; employee_id?: string | null; email?: string | null; full_name?: string | null; event_type?: EventType | null; effective_at?: string | null; department?: string | null; job_title?: string | null; approver_id?: string | null; }
export interface ChatbotConversationMessage { role: "user" | "assistant"; content: string; }
export interface ChatbotReadResult { kind: "SUMMARY" | "TABLE" | "AMBIGUOUS" | "NOT_FOUND"; title: string; columns: string[]; rows: (string | number | null)[][]; total: number; }
export interface ChatbotTurnResponse { intent: "QUESTION" | "WORKFLOW" | "LOOKUP"; reply: string; draft: ChatbotDraft; missing_fields: string[]; ready_for_confirmation: boolean; read_result?: ChatbotReadResult | null; read_results?: ChatbotReadResult[]; }
export type SanctionStatus = "SANCTIONED" | "UNSANCTIONED" | "IN_REVIEW";
export interface Application { id: string; name: string; provider: string; category: string; publisher: string | null; sanction_status: SanctionStatus; owner: string | null; created_at: string; }
export interface Subscription { id: string; application_id: string; plan: string; cost_per_seat: string | number; currency: string; billing_cycle: string; renewal_date: string; seats_purchased: number; notice_days: number; status: string; created_at: string; }
export interface LicenseAssignment { id: string; application_id: string; application_name: string; employee_number: string; department: string; last_activity_at: string | null; status: string; created_at: string; }
export interface SpendRecord { id: string; amount: string | number; currency: string; recorded_on: string; source: string; department: string | null; }
export interface ApplicationDetail extends Application { subscriptions: Subscription[]; licenses: LicenseAssignment[]; spend_records: SpendRecord[]; }
export interface Renewal { subscription_id: string; application_id: string; application_name: string; plan: string; cost_per_seat: string | number; currency: string; renewal_date: string; notice_date: string; notice_days: number; seats_purchased: number; days_until_notice: number; }
export interface UnusedLicense { assignment_id: string; application_id: string; application_name: string; employee_number: string; department: string; last_activity_at: string | null; inactive_days: number | null; cost_per_seat: string | number; currency: string; potential_savings: string | number; }
export interface SpendTotal { application?: string; department?: string; currency: string; total: string | number; }
export interface SpendSummary { by_application: SpendTotal[]; by_department: SpendTotal[]; }
export type FindingStatus = "NEW" | "ACCEPTED" | "BLOCKED" | "IN_REVIEW";
export interface ShadowFinding { id: string; scan_id: string; application_id: string | null; application_name: string; provider_key: string; category: string; tool_nature: string; risk_summary: string; source: string; affected_users: string[]; data_scopes: string[]; is_ai_tool: boolean; risk_score: number; risk_band: "LOW" | "MEDIUM" | "HIGH"; status: FindingStatus; decision_by: string | null; decision_at: string | null; detected_at: string; }
export interface ScanResponse { scans: { id: string; source: string; mode: string; created_at: string; status: string; finding_count: number }[]; findings: ShadowFinding[]; }
export interface ApprovalDecisionResponse { approval: ApprovalRecord; workflow_status: string; execution_mode: "simulation"; }

export interface ReviewWorkflowSummary {
  workflow_id: string; employee_id: string; application_name: string; status: string; action: string; requires_approval: boolean;
}
