import { useEffect,useState } from "react";
import { decideShadowFinding,fetchShadowFindings,startShadowScan } from "../api";
import type { FindingStatus,ShadowFinding } from "../types";
const labels:Record<FindingStatus,string>={NEW:"Nouveau",ACCEPTED:"Accepté",BLOCKED:"Bloqué",IN_REVIEW:"En revue"};
export default function ShadowItPage(){
 const [items,setItems]=useState<ShadowFinding[]>([]),[status,setStatus]=useState(""),[risk,setRisk]=useState(""),[aiOnly,setAiOnly]=useState(false);
 const [loading,setLoading]=useState(true),[scanning,setScanning]=useState(false),[error,setError]=useState<string|null>(null);
 async function load(){setLoading(true);setError(null);try{setItems(await fetchShadowFindings({status:status||undefined,risk:risk||undefined,aiTool:aiOnly?true:undefined}));}catch(e){setError(e instanceof Error?e.message:"Impossible de charger les alertes.");}finally{setLoading(false);}}
 useEffect(()=>{void load();},[status,risk,aiOnly]);
 async function scan(){setScanning(true);setError(null);try{await startShadowScan();await load();}catch(e){setError(e instanceof Error?e.message:"Le scan simulé a échoué.");}finally{setScanning(false);}}
 async function decide(item:ShadowFinding,decision:"ACCEPT"|"BLOCK"|"REVIEW"){
  const action={ACCEPT:"accepter",BLOCK:"bloquer",REVIEW:"mettre en revue"}[decision];
  if(!window.confirm("Confirmer : "+action+" « "+item.application_name+" » ?"))return;
  setError(null);try{await decideShadowFinding(item.id,decision);await load();}catch(e){setError(e instanceof Error?e.message:"La décision n’a pas été enregistrée.");}
 }
 return <div className="page"><header className="page-header"><div><h1>Découverte Shadow IT</h1><p className="muted">Sources simulées, sans appel réseau aux fournisseurs.</p></div><button className="primary" disabled={scanning} onClick={()=>void scan()}>{scanning?"Scan en cours…":"Lancer un scan simulé"}</button></header>
 <section className="card"><div className="filters"><label>Statut<select value={status} onChange={e=>setStatus(e.target.value)}><option value="">Tous</option><option value="NEW">Nouveau</option><option value="ACCEPTED">Accepté</option><option value="BLOCKED">Bloqué</option><option value="IN_REVIEW">En revue</option></select></label>
 <label>Risque<select value={risk} onChange={e=>setRisk(e.target.value)}><option value="">Tous</option><option value="LOW">Faible</option><option value="MEDIUM">Modéré</option><option value="HIGH">Élevé</option></select></label><label className="inline-check"><input type="checkbox" checked={aiOnly} onChange={e=>setAiOnly(e.target.checked)}/> Outils IA uniquement</label></div>
 {error&&<p className="error" role="alert">{error}</p>}{loading?<p role="status">Chargement des findings…</p>:items.length===0?<p className="muted empty">Aucun finding pour ces filtres. Lance un scan pour charger les fixtures.</p>:<div className="table-wrap"><table><thead><tr><th>Application</th><th>Source</th><th>Utilisateurs</th><th>Portées</th><th>Risque</th><th>Statut</th><th>Décision</th></tr></thead><tbody>
 {items.map(x=><tr key={x.id}><td><strong>{x.application_name}</strong>{x.is_ai_tool&&<span className="badge ai-badge">IA</span>}<div className="muted small">{x.tool_nature}</div></td><td>{x.source}</td><td>{x.affected_users.length}</td><td>{x.data_scopes.join(", ")||"—"}</td><td><span className={"badge risk-"+x.risk_band.toLowerCase()}>{x.risk_band} · {x.risk_score}</span></td><td>{labels[x.status]}</td><td>{x.status==="NEW"||x.status==="IN_REVIEW"?<div className="decision-buttons"><button onClick={()=>void decide(x,"ACCEPT")}>Accepter</button><button onClick={()=>void decide(x,"BLOCK")}>Bloquer</button><button onClick={()=>void decide(x,"REVIEW")}>Revoir</button></div>:<span className="muted">{x.decision_by??"—"}</span>}</td></tr>)}
 </tbody></table></div>}</section></div>;
}
