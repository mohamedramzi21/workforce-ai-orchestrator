import { useState } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import { API_BASE, createWorkflow, decideWorkflowApproval, loadHistory, saveHistory, sendChatMessage } from "./api";
import type { ChatbotConversationMessage, ChatbotDraft, ChatbotReadResult, EventType, WorkflowRequest, WorkflowResult } from "./types";
import ApplicationsPage from "./pages/ApplicationsPage";
import RenewalsPage from "./pages/RenewalsPage";
import ShadowItPage from "./pages/ShadowItPage";

const GRAPH_URL = API_BASE + "/graph";

const emptyForm: WorkflowRequest = {
  employee_id: "",
  email: "",
  full_name: "",
  event_type: "ONBOARDING",
  effective_at: new Date().toISOString().slice(0, 16),
  department: "",
  job_title: "",
};

const STATUS_FR: Record<string, string> = {
  NEEDS_APPROVAL: "Approbation requise",
  PLAN_REJECTED: "Plan rejeté par validation",
  COMPLETED: "Terminé",
  FAILED: "Échec",
};
const EVENT_FR: Record<EventType, string> = { ONBOARDING: "Arrivée", OFFBOARDING: "Départ" };

function Badge({ value, kind }: { value: string; kind?: string }) {
  return <span className={`badge ${kind ?? value.toLowerCase()}`}>{STATUS_FR[value] ?? value}</span>;
}

type ChatMessage = { role: "user" | "assistant"; content: string; readResults?: ChatbotReadResult[] };

function ChatReadResultCard({ result }: { result: ChatbotReadResult }) {
  return (
    <div className="chat-read-result">
      <h3>{result.title}</h3>
      {result.rows.length > 0 ? (
        <div className="chat-read-table-wrap">
          <table className="chat-read-table">
            <thead><tr>{result.columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
            <tbody>
              {result.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell ?? "—"}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="muted">Aucun résultat à afficher.</p>}
      <small>{result.total} résultat(s)</small>
    </div>
  );
}

const emptyChatDraft: ChatbotDraft = { workflow_intent: false };

function WorkflowPage() {
  const [form, setForm] = useState<WorkflowRequest>(emptyForm);
  const [history, setHistory] = useState<WorkflowResult[]>(loadHistory);
  const [current, setCurrent] = useState<WorkflowResult | null>(history[0] ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    { role: "assistant", content: "Bonjour ! Je peux répondre aux questions sur WAO ou préparer une demande d'arrivée/de départ. Je recueille les informations, puis tu confirmes avant l'envoi à l'agent." },
  ]);
  const [chatDraft, setChatDraft] = useState<ChatbotDraft>(emptyChatDraft);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [chatReady, setChatReady] = useState(false);

  const set = <K extends keyof WorkflowRequest>(k: K, v: WorkflowRequest[K]) =>
    setForm((f) => ({ ...f, [k]: v }));

  async function submit(e: React.FormEvent, overrides: Partial<WorkflowRequest> = {}) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const payload = { ...form, ...overrides, effective_at: new Date(form.effective_at).toISOString() };
      const result = await createWorkflow(payload);
      setCurrent(result);
      const next = [result, ...history];
      setHistory(next);
      saveHistory(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function sendChat(e: React.FormEvent) {
    e.preventDefault();
    const message = chatInput.trim();
    if (!message || chatLoading) return;

    setChatInput("");
    setChatError(null);
    setChatMessages((items) => [...items, { role: "user", content: message }]);
    setChatLoading(true);
    try {
      const recentHistory: ChatbotConversationMessage[] = chatMessages
        .filter((_item, index) => index > 0)
        .slice(-10)
        .map(({ role, content }) => ({ role, content }));
      const response = await sendChatMessage(message, chatDraft, recentHistory);
      setChatDraft(response.draft);
      setChatReady(response.ready_for_confirmation);
      setChatMessages((items) => [...items, {
        role: "assistant",
        content: response.reply,
        readResults: response.read_results?.length
          ? response.read_results
          : response.read_result ? [response.read_result] : [],
      }]);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setChatError(message);
      setChatMessages((items) => [...items, { role: "assistant", content: "Je n'ai pas pu traiter ce message. Vérifie la configuration DeepSeek puis réessaie." }]);
    } finally {
      setChatLoading(false);
    }
  }

  async function confirmChatWorkflow() {
    const draft = chatDraft;
    if (!chatReady || !draft.event_type || !draft.effective_at || !draft.employee_id ||
        !draft.full_name || !draft.email || !draft.department || !draft.job_title) return;

    const request: WorkflowRequest = {
      employee_id: draft.employee_id,
      email: draft.email,
      full_name: draft.full_name,
      event_type: draft.event_type,
      effective_at: new Date(draft.effective_at).toISOString(),
      department: draft.department,
      job_title: draft.job_title,
    };

    setLoading(true);
    setChatError(null);
    try {
      const result = await createWorkflow(request);
      setCurrent(result);
      const next = [result, ...history];
      setHistory(next);
      saveHistory(next);
      setChatDraft(emptyChatDraft);
      setChatReady(false);
      setChatMessages((items) => [...items, {
        role: "assistant",
        content: `Demande envoyée à l'agent. Workflow ${result.workflow_id} — statut : ${result.status}. Les actions restent soumises à approbation humaine et en mode simulation.`,
      }]);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setChatError(message);
    } finally {
      setLoading(false);
    }
  }

  async function approve(approvalId: string, decision: "APPROVE" | "REJECT") {
    if (!current) return;
    setLoading(true);
    setError(null);
    try {
      const result = await decideWorkflowApproval(approvalId, decision);
      const updated: WorkflowResult = {
        ...current,
        status: result.workflow_status,
        approvals: (current.approvals ?? []).map((item) => item.id === approvalId ? result.approval : item),
      };
      setCurrent(updated);
      const next = history.map((item) => item.workflow_id === updated.workflow_id ? updated : item);
      setHistory(next);
      saveHistory(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app">
      <header>
        <div>
          <h1>Workforce AI Orchestrator</h1>
          <p className="muted">Cycle de vie des employés — mode simulation</p>
        </div>
        <div className="header-actions">
          <a className="graph-link" href={GRAPH_URL} target="_blank" rel="noreferrer">Voir le graphe</a>
          <span className="badge sim">EXECUTION_MODE : simulation</span>
        </div>
      </header>

      <main>
        <section className="card chat-card">
          <div className="row">
            <h2>Assistant RH</h2>
            <span className="badge sim">DeepSeek · brouillon uniquement</span>
          </div>
          <p className="muted">Pose une question ou demande de préparer l'arrivée/le départ d'un employé.</p>
          <div className="chat-log" role="log" aria-live="polite" aria-label="Conversation avec l'assistant">
            {chatMessages.map((message, index) => (
              <div className={`chat-message ${message.role}`} key={`${message.role}-${index}`}>
                <strong>{message.role === "user" ? "Vous" : "Assistant"}</strong>
                <p>{message.content}</p>
                {message.readResults?.map((result, resultIndex) => (
                  <ChatReadResultCard key={`${result.title}-${resultIndex}`} result={result} />
                ))}
              </div>
            ))}
            {chatLoading && <p className="muted" role="status">L'assistant réfléchit…</p>}
          </div>
          {chatReady && (
            <div className="chat-confirm">
              <h3>Récapitulatif à confirmer</h3>
              <p><strong>{chatDraft.full_name}</strong> · {chatDraft.employee_id} · {chatDraft.email}</p>
              <p>{chatDraft.event_type === "ONBOARDING" ? "Arrivée" : "Départ"} · {chatDraft.department} / {chatDraft.job_title}</p>
              <p>Effet le {chatDraft.effective_at ? new Date(chatDraft.effective_at).toLocaleString("fr-FR") : ""}</p>
              <button className="primary" disabled={loading || chatLoading} onClick={() => void confirmChatWorkflow()}>
                {loading ? "Envoi…" : "Confirmer et envoyer à l'agent"}
              </button>
            </div>
          )}
          {chatError && <p className="error" role="alert">{chatError}</p>}
          <form className="chat-composer" onSubmit={sendChat}>
            <input
              aria-label="Message à l'assistant"
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              placeholder="Ex. Une nouvelle développeuse arrive le 15 décembre…"
              maxLength={2000}
              required
            />
            <button className="primary" disabled={chatLoading || loading || !chatInput.trim()}>
              {chatLoading ? "Envoi…" : "Envoyer"}
            </button>
          </form>
          <p className="chat-privacy">Les 10 derniers messages de la session et le brouillon sont envoyés au modèle DeepSeek. Le chat brut n'est pas enregistré en base. Seules les informations que tu demandes explicitement de retenir sont stockées dans ta mémoire de compte; tu peux demander « Qu'as-tu mémorisé ? » ou « Oublie toutes mes mémoires ». La demande de workflow n'est persistée qu'après confirmation.</p>
        </section>

        <section className="card">
          <h2>Nouveau workflow</h2>
          <form onSubmit={submit}>
            <div className="grid">
              <label>Identifiant employé
                <input required value={form.employee_id} onChange={(e) => set("employee_id", e.target.value)} placeholder="EMP-1024" />
              </label>
              <label>Nom complet
                <input required value={form.full_name} onChange={(e) => set("full_name", e.target.value)} />
              </label>
              <label>E-mail
                <input required type="email" value={form.email} onChange={(e) => set("email", e.target.value)} />
              </label>
              <label>Type d'événement
                <select value={form.event_type} onChange={(e) => set("event_type", e.target.value as EventType)}>
                  <option value="ONBOARDING">Arrivée (onboarding)</option>
                  <option value="OFFBOARDING">Départ (offboarding)</option>
                </select>
              </label>
              <label>Département
                <input required value={form.department} onChange={(e) => set("department", e.target.value)} />
              </label>
              <label>Poste
                <input required value={form.job_title} onChange={(e) => set("job_title", e.target.value)} />
              </label>
              <label>Date d'effet
                <input required type="datetime-local" value={form.effective_at} onChange={(e) => set("effective_at", e.target.value)} />
              </label>

            </div>

            <button className="primary" disabled={loading}>{loading ? "Exécution…" : "Lancer le workflow"}</button>
          </form>
          {error && <p className="error" role="alert">{error}</p>}
        </section>

        {current && (
          <section className="card">
            <div className="row">
              <h2>Résultat</h2>
              <Badge value={current.status} />
            </div>
            <p className="muted">
              {current.full_name} · {EVENT_FR[current.event_type]} · {current.department} / {current.job_title}
              <br /><code>{current.workflow_id}</code>
            </p>
            <p>Niveau de risque : <Badge value={current.risk_level ?? "LOW"} kind={`risk-${(current.risk_level ?? "LOW").toLowerCase()}`} /></p>

            {(current.approvals ?? []).some((item) => item.decision === "PENDING") && (
              <div className="callout approval-list">
                <span>Une approbation humaine est requise. La d?cision est enregistr?e c?t? serveur.</span>
                {(current.approvals ?? []).filter((item) => item.decision === "PENDING").map((item) => (
                  <div className="approval-actions" key={item.id}>
                    <button className="primary" disabled={loading} onClick={() => void approve(item.id, "APPROVE")}>Approuver en simulation</button>
                    <button disabled={loading} onClick={() => void approve(item.id, "REJECT")}>Rejeter</button>
                  </div>
                ))}
              </div>
            )}

            <h3>Actions proposées</h3>
            <table>
              <thead><tr><th>Action</th><th>Fournisseur</th><th>Ressource</th><th>Approbation</th></tr></thead>
              <tbody>
                {current.proposed_actions.map((a) => (
                  <tr key={a.action + a.resource_id}>
                    <td>{a.action}</td><td>{a.provider}</td><td><code>{a.resource_id}</code></td>
                    <td>{a.requires_approval ? "Requise" : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            <h3>Ressources découvertes</h3>
            <table>
              <thead><tr><th>Fournisseur</th><th>Type</th><th>Accès</th><th>Propriété</th><th>Statut</th></tr></thead>
              <tbody>
                {current.discovered_resources.map((r) => (
                  <tr key={r.external_id}>
                    <td>{r.provider}</td><td>{r.resource_type}</td><td>{r.access_level}</td>
                    <td>{r.ownership_type}</td><td>{r.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            {current.llm_advisory && (
              <>
                <h3>Avis du conseiller IA <span className="muted small">(consultatif, sans pouvoir d'exécution)</span></h3>
                <pre className="advisory">{current.llm_advisory}</pre>
              </>
            )}

            <h3>Journal</h3>
            <ul className="log">{current.messages.map((m, i) => <li key={i}>{m}</li>)}</ul>
          </section>
        )}

        <section className="card">
          <h2>Historique <span className="muted small">(ce navigateur)</span></h2>
          {history.length === 0 ? <p className="muted">Aucun workflow pour l'instant.</p> : (
            <table>
              <thead><tr><th>Employé</th><th>Événement</th><th>Statut</th><th>Risque</th><th /></tr></thead>
              <tbody>
                {history.map((h) => (
                  <tr key={h.workflow_id}>
                    <td>{h.full_name}</td><td>{EVENT_FR[h.event_type]}</td>
                    <td><Badge value={h.status} /></td><td>{h.risk_level}</td>
                    <td><button onClick={() => setCurrent(h)}>Voir</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </main>
    </div>
  );
}


export default function App() {
  return (
    <>
      <nav className="top-nav" aria-label="Navigation principale">
        <Link to="/">Workflows</Link>
        <Link to="/applications">Applications</Link>
        <Link to="/renewals">Renouvellements</Link>
        <Link to="/shadow-it">Shadow IT</Link>
      </nav>
      <Routes>
        <Route path="/" element={<WorkflowPage />} />
        <Route path="/applications" element={<ApplicationsPage />} />
        <Route path="/renewals" element={<RenewalsPage />} />
        <Route path="/shadow-it" element={<ShadowItPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}
