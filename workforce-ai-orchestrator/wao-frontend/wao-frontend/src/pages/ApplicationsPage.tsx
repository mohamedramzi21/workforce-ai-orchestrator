import { useEffect, useState } from "react";
import { fetchApplication, fetchApplications } from "../api";
import type { Application, ApplicationDetail } from "../types";
const statusLabel: Record<string,string> = {SANCTIONED:"Approuvée",UNSANCTIONED:"Non approuvée",IN_REVIEW:"En revue"};
export default function ApplicationsPage(){
 const [items,setItems]=useState<Application[]>([]),[selected,setSelected]=useState<ApplicationDetail|null>(null);
 const [category,setCategory]=useState(""),[sanctionStatus,setSanctionStatus]=useState("");
 const [loading,setLoading]=useState(true),[detailLoading,setDetailLoading]=useState(false),[error,setError]=useState<string|null>(null);
 async function load(){setLoading(true);setError(null);try{setItems(await fetchApplications({category:category||undefined,sanctionStatus:sanctionStatus||undefined}));}catch(e){setError(e instanceof Error?e.message:"Impossible de charger les applications.");}finally{setLoading(false);}}
 useEffect(()=>{void load();},[category,sanctionStatus]);
 async function showDetail(item:Application){setDetailLoading(true);setError(null);try{setSelected(await fetchApplication(item.id));}catch(e){setError(e instanceof Error?e.message:"Impossible de charger le détail.");}finally{setDetailLoading(false);}}
 return <div className="page"><header className="page-header"><div><h1>Applications</h1><p className="muted">Catalogue SaaS, abonnements et licences.</p></div><button onClick={()=>void load()} disabled={loading}>Actualiser</button></header>
 <section className="card"><div className="filters">
 <label>Catégorie<select value={category} onChange={e=>setCategory(e.target.value)}><option value="">Toutes</option><option value="DEVELOPMENT">Développement</option><option value="PRODUCTIVITY">Productivité</option><option value="COLLABORATION">Collaboration</option><option value="AI">Intelligence artificielle</option><option value="OTHER">Autre</option></select></label>
 <label>Statut de gouvernance<select value={sanctionStatus} onChange={e=>setSanctionStatus(e.target.value)}><option value="">Tous</option><option value="SANCTIONED">Approuvée</option><option value="UNSANCTIONED">Non approuvée</option><option value="IN_REVIEW">En revue</option></select></label></div>
 {error&&<p className="error" role="alert">{error}</p>}{loading?<p role="status">Chargement des applications…</p>:items.length===0?<p className="muted empty">Aucune application pour ces filtres.</p>:
 <div className="table-wrap"><table><thead><tr><th>Application</th><th>Catégorie</th><th>Éditeur</th><th>Statut</th><th>Responsable</th></tr></thead><tbody>{items.map(x=><tr key={x.id}><td><button className="text-button" onClick={()=>void showDetail(x)}>{x.name}</button></td><td>{x.category}</td><td>{x.publisher??"—"}</td><td><span className={"badge status-"+x.sanction_status.toLowerCase()}>{statusLabel[x.sanction_status]}</span></td><td>{x.owner??"—"}</td></tr>)}</tbody></table></div>}</section>
 <section className="card"><h2>Détail de l’application</h2>{detailLoading?<p role="status">Chargement du détail…</p>:!selected?<p className="muted">Sélectionne une application pour voir ses contrats et licences.</p>:<>
 <div className="row"><h3>{selected.name}</h3><span className="muted">{selected.publisher??selected.provider}</span></div>
 <h3>Abonnements</h3>{selected.subscriptions.length===0?<p className="muted">Aucun abonnement enregistré.</p>:<div className="table-wrap"><table><thead><tr><th>Offre</th><th>Coût / siège</th><th>Cycle</th><th>Renouvellement</th><th>Sièges</th><th>Préavis</th></tr></thead><tbody>{selected.subscriptions.map(s=><tr key={s.id}><td>{s.plan}</td><td>{s.cost_per_seat} {s.currency}</td><td>{s.billing_cycle}</td><td>{s.renewal_date}</td><td>{s.seats_purchased}</td><td>{s.notice_days} j</td></tr>)}</tbody></table></div>}
 <h3>Licences attribuées</h3>{selected.licenses.length===0?<p className="muted">Aucune licence attribuée.</p>:<div className="table-wrap"><table><thead><tr><th>Employé</th><th>Département</th><th>Dernière activité</th><th>Statut</th></tr></thead><tbody>{selected.licenses.map(l=><tr key={l.id}><td>{l.employee_number}</td><td>{l.department}</td><td>{l.last_activity_at?new Date(l.last_activity_at).toLocaleDateString("fr-FR"):"Inconnue"}</td><td>{l.status}</td></tr>)}</tbody></table></div>}
 </>}</section></div>;
}
