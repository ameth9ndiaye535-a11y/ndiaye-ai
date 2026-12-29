const SUPABASE_URL="https://rrzqbhmrcbwistqykwyi.supabase.co";
const SUPABASE_KEY="sb_publishable_5z4bXXBvYPKjdairsjNiKQ_M66iJg8T";
const API_BASE="https://ndiaye-ai-api.onrender.com";
const state={missions:[],approvals:[],history:[],done:0,selectedAgent:"general",conversationId:null,profile:null};
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const names={overview:"Vue d'ensemble",chat:"Assistant IA",agents:"Mes agents",missions:"Missions",approvals:"Centre d'approbation",history:"Historique",github:"Espace GitHub",lab:"Laboratoire de tests",connections:"Connexions"};
let session=null;
const conversation=[];
function toast(msg){const el=$("#toast");el.textContent=msg;el.classList.add("show");setTimeout(()=>el.classList.remove("show"),2600)}
async function responseJson(response){const raw=await response.text();try{return raw?JSON.parse(raw):{}}catch{return {error:"Réponse serveur illisible (HTTP "+response.status+")."}}}
function authHeaders(extra={}){return {"apikey":SUPABASE_KEY,"Authorization":"Bearer "+(session?.access_token||SUPABASE_KEY),...extra}}
async function authRequest(path,body){let r;try{r=await fetch(SUPABASE_URL+"/auth/v1/"+path,{method:"POST",headers:{"apikey":SUPABASE_KEY,"Content-Type":"application/json"},body:JSON.stringify(body)})}catch(error){throw new Error("Connexion réseau impossible. Vérifiez Internet puis réessayez.")}const d=await responseJson(r);if(!r.ok)throw new Error(d.msg||d.message||d.error_description||d.error||"Authentification impossible (HTTP "+r.status+").");return d}
async function refreshSession(){
  if(!session?.refresh_token)throw new Error("Session expirée. Reconnectez-vous.");
  const refreshed=await authRequest("token?grant_type=refresh_token",{refresh_token:session.refresh_token});
  session=refreshed;
  localStorage.setItem("ndiaye_ai_session",JSON.stringify(session));
  return session;
}
async function db(path,options={},retry=true){
  const r=await fetch(SUPABASE_URL+"/rest/v1/"+path,{...options,headers:authHeaders({"Content-Type":"application/json","Prefer":options.prefer||"return=representation",...(options.headers||{})})});
  const body=await r.text();let data;try{data=body?JSON.parse(body):null}catch{data=body}
  if(!r.ok && retry && r.status===401 && /jwt expired|token has expired/i.test(data?.message||data?.msg||"")){
    await refreshSession();
    return db(path,options,false);
  }
  if(!r.ok)throw new Error(data?.message||data?.hint||"Erreur de base de données.");
  return data;
}
function showAuth(message=""){ $("#agencyLanding").hidden=true;$("#authScreen").hidden=false;$("#appShell").hidden=true;$("#authMessage").textContent=message}
$("#authForm").addEventListener("submit",async e=>{e.preventDefault();const email=$("#authEmail").value.trim(),password=$("#authPassword").value;$("#authSubmit").disabled=true;$("#authMessage").textContent="Connexion sécurisée en cours…";try{const d=await authRequest("token?grant_type=password",{email,password});session=d;localStorage.setItem("ndiaye_ai_session",JSON.stringify(session));await enterApp()}catch(err){$("#authMessage").textContent=err.message||"Connexion impossible. Vérifiez votre réseau et réessayez."}finally{$("#authSubmit").disabled=false}});
$("#logoutBtn").addEventListener("click",async()=>{try{if(session)await fetch(SUPABASE_URL+"/auth/v1/logout",{method:"POST",headers:authHeaders()})}catch{}session=null;conversation.length=0;state.conversationId=null;state.profile=null;state.missions=[];state.approvals=[];state.history=[];state.done=0;$("#messages").innerHTML="";localStorage.removeItem("ndiaye_ai_session");showAuth("Vous êtes déconnecté.")});
async function enterApp(){$("#agencyLanding").hidden=true;if(!session?.access_token)throw new Error("Session invalide.");const u=await fetch(SUPABASE_URL+"/auth/v1/user",{headers:authHeaders()});if(!u.ok)throw new Error("Session expirée. Reconnectez-vous.");const user=await u.json();state.profile=user;$("#authScreen").hidden=true;$("#appShell").hidden=false;const display=user.user_metadata?.name||user.email?.split("@")[0]||"Utilisateur";$("#profileName").textContent=display;$("#profileEmail").textContent=user.email||"";$("#welcomeName").textContent=display+".";navigate("overview");try{await loadWorkspace()}catch(error){console.error("Chargement des données:",error);toast("Espace ouvert. Certaines données n’ont pas pu être chargées.")}}
async function loadWorkspace(){
 const tasks=await Promise.allSettled([
  db("missions?select=*&order=created_at.desc"),
  db("approval_requests?select=*&order=created_at.desc"),
  db("profiles?select=display_name&id=eq."+state.profile.id),
  db("conversations?select=*&order=updated_at.desc&limit=1"),
  db("audit_events?select=*&order=created_at.desc&limit=100")
 ]);
 const value=(i,fallback)=>tasks[i].status==="fulfilled"?tasks[i].value:fallback;
 state.missions=value(0,[])||[];
 state.approvals=value(1,[])||[];
 state.history=value(4,[])||[];
 const profile=value(2,[])||[];
 const conversations=value(3,[])||[];
 if(profile?.[0]?.display_name){
  $("#profileName").textContent=profile[0].display_name;
  $("#welcomeName").textContent=profile[0].display_name+".";
 }
 if(conversations?.length){
  state.conversationId=conversations[0].id;
  try{
   const saved=await db("messages?select=role,content&conversation_id=eq."+state.conversationId+"&order=created_at.asc");
   $("#messages").innerHTML="";
   conversation.length=0;
   (saved||[]).forEach(m=>{
    conversation.push({role:m.role,content:m.content});
    addMessage(m.content,m.role==="user"?"user":"assistant");
   });
  }catch(error){console.warn("Historique non chargé:",error)}
 }
 render();
 if(tasks.some(t=>t.status==="rejected"))toast("Certaines données sont indisponibles. La navigation reste active.");
}
function navigate(view){if(view==="github")loadGitHubWorkspace();if(view==="connections")loadIntegrationStatus();document.querySelectorAll(".view").forEach(v=>v.classList.toggle("active",v.id==="view-"+view));document.querySelectorAll(".nav-item").forEach(b=>b.classList.toggle("active",b.dataset.view===view));$("#crumbName").textContent=names[view]||view;$("#sidebar").classList.remove("open")}
document.addEventListener("click",e=>{const nav=e.target.closest(".nav-item");if(nav){navigate(nav.dataset.view);return}const go=e.target.closest("[data-go]");if(go){navigate(go.dataset.go);return}const menu=e.target.closest("#mobileMenu");if(menu){$("#sidebar").classList.toggle("open");return}const agent=e.target.closest("[data-agent]");if(agent){state.selectedAgent=agent.dataset.agent;navigate("chat");$("#chatInput").value="Je souhaite travailler avec l'agent "+agent.textContent.replace("Choisir cet agent ↗","").trim()+". Aide-moi à définir une mission.";$("#chatInput").focus();return}const suggestion=e.target.closest(".suggestions button");if(suggestion){$("#chatInput").value=suggestion.textContent;$("#chatInput").focus()}});
function addMessage(text,who){
 const wrap=document.createElement("div");wrap.className="message "+who;
 const avatar=document.createElement("div");avatar.className="mini-avatar";avatar.textContent=who==="assistant"?"N":"A";
 const bubble=document.createElement("div");bubble.className="bubble";
 const addInline=(parent,line)=>{
  const parts=line.split(/(\*\*[^*]+\*\*)/g);
  parts.forEach(part=>{if(part.startsWith("**")&&part.endsWith("**")){const strong=document.createElement("strong");strong.textContent=part.slice(2,-2);parent.append(strong)}else parent.append(document.createTextNode(part))});
 };
 let list=null;
 text.split(/\r?\n/).forEach(line=>{
  const trimmed=line.trim();
  if(!trimmed){list=null;return}
  if(/^[-•]\s+/.test(trimmed)){
   if(!list){list=document.createElement("ul");bubble.append(list)}
   const li=document.createElement("li");addInline(li,trimmed.replace(/^[-•]\s+/,""));list.append(li);return;
  }
  list=null;
  if(/^#{1,3}\s+/.test(trimmed)){
   const h=document.createElement("h4");addInline(h,trimmed.replace(/^#{1,3}\s+/,""));bubble.append(h);return;
  }
  const p=document.createElement("p");addInline(p,trimmed);bubble.append(p);
 });
 wrap.append(avatar,bubble);$("#messages").append(wrap);$("#messages").scrollTop=$("#messages").scrollHeight;
}
async function ensureConversation(title){if(state.conversationId)return state.conversationId;const rows=await db("conversations",{method:"POST",body:JSON.stringify({user_id:state.profile.id,title,agent_slug:state.selectedAgent}),prefer:"return=representation"});state.conversationId=rows[0].id;return state.conversationId}
async function saveMessage(role,content){const id=await ensureConversation(content.slice(0,70));await db("messages",{method:"POST",body:JSON.stringify({conversation_id:id,user_id:state.profile.id,role,content}),prefer:"return=minimal"});await db("conversations?id=eq."+id,{method:"PATCH",body:JSON.stringify({updated_at:new Date().toISOString()}),prefer:"return=minimal"})}
async function createMission(prompt){const rows=await db("missions",{method:"POST",body:JSON.stringify({user_id:state.profile.id,title:prompt.length>120?prompt.slice(0,117)+"…":prompt,agent_slug:state.selectedAgent,status:"draft"}),prefer:"return=representation"});state.missions.unshift(rows[0]);await db("audit_events",{method:"POST",body:JSON.stringify({user_id:state.profile.id,event_type:"mission.created",entity_type:"mission",entity_id:rows[0].id,details:{title:rows[0].title}}),prefer:"return=minimal"});render()}
$("#chatForm").addEventListener("submit",async e=>{e.preventDefault();const input=$("#chatInput"),prompt=input.value.trim();if(!prompt)return;addMessage(prompt,"user");input.value="";const send=$("#chatForm button");send.disabled=true;send.textContent="…";try{await saveMessage("user",prompt);await createMission(prompt);conversation.push({role:"user",content:prompt});const response=await fetch(API_BASE+"/api/chat",{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+session.access_token},body:JSON.stringify({messages:conversation,agent:state.selectedAgent})});const data=await responseJson(response);if(!response.ok)throw new Error(data.error||"Le moteur IA n'est pas disponible (HTTP "+response.status+").");const answer=data.reply||"Je n'ai pas reçu de réponse.";conversation.push({role:"assistant",content:answer});await saveMessage("assistant",answer);addMessage(answer,"assistant");await db("audit_events",{method:"POST",body:JSON.stringify({user_id:state.profile.id,event_type:"assistant.replied",entity_type:"conversation",entity_id:state.conversationId,details:{agent:state.selectedAgent}}),prefer:"return=minimal"});toast("Conversation et mission enregistrées.")}catch(error){addMessage("Votre demande a été conservée si l'enregistrement a abouti. Moteur IA : "+(error.message||"connexion impossible"),"assistant");toast("Vérifiez la configuration du moteur IA.")}finally{send.disabled=false;send.textContent="↑";render()}});
function render(){
 const pending=state.approvals.filter(x=>x.status==="pending").length;
 $("#missionStat").textContent=state.missions.length;
 $("#pendingStat").textContent=pending;
 $("#doneStat").textContent=state.missions.filter(m=>m.status==="completed").length;
 $("#approvalCount").textContent=pending;
 const missionList=$("#missionList");missionList.innerHTML="";
 if(!state.missions.length)missionList.innerHTML='<div class="empty-state"><span>▤</span><b>Aucune mission créée</b><small>Commencez une conversation pour définir votre première mission.</small></div>';
 state.missions.forEach(m=>{
  const row=document.createElement("div");row.className="table-row";
  const info=document.createElement("div"),b=document.createElement("b"),sm=document.createElement("small");
  b.textContent=m.title;sm.textContent=(m.agent_slug||"Assistant")+" · "+new Date(m.created_at).toLocaleString("fr-FR");
  info.append(b,document.createElement("br"),sm);
  const status=document.createElement("span");status.textContent=m.status;
  row.append(info,status);missionList.append(row);
 });
 const approvalList=$("#approvalList");approvalList.innerHTML="";
 if(!pending)approvalList.innerHTML='<div class="empty-state"><span>✓</span><b>Aucune demande en attente</b><small>Les validations proposées par les intégrations apparaîtront ici.</small></div>';
 state.approvals.filter(a=>a.status==="pending").forEach(a=>{
  const row=document.createElement("div");row.className="table-row";
  const info=document.createElement("div"),b=document.createElement("b"),sm=document.createElement("small");
  b.textContent=a.title;sm.textContent=a.action_type;
  info.append(b,document.createElement("br"),sm);row.append(info);approvalList.append(row);
 });
 const history=$("#historyList"),recent=$("#recentActivity");
 history.innerHTML="";recent.innerHTML="";
 const entries=[
  ...state.history.map(h=>({
   title:h.event_type||"Événement",
   detail:h.details?.title||h.details?.agent||h.entity_type||"Action enregistrée",
   time:h.created_at
  })),
  ...state.missions.map(m=>({title:"Mission créée",detail:m.title,time:m.created_at}))
 ].sort((a,b)=>new Date(b.time)-new Date(a.time));
 if(!entries.length){
  history.innerHTML='<div class="empty-state"><span>◷</span><b>Historique vide</b><small>Vos activités apparaîtront ici.</small></div>';
  recent.innerHTML='<div class="empty-state"><span>◷</span><b>Aucune activité pour le moment</b><small>Vos missions et validations apparaîtront ici.</small></div>';
 }
 entries.forEach((h,i)=>{
  const row=document.createElement("div");row.className="table-row";
  const left=document.createElement("div"),b=document.createElement("b"),sm=document.createElement("small"),time=document.createElement("span");
  b.textContent=h.title;sm.textContent=h.detail;time.textContent=new Date(h.time).toLocaleString("fr-FR");
  left.append(b,document.createElement("br"),sm);row.append(left,time);
  history.append(row);
  if(i<3)recent.append(row.cloneNode(true));
 });
}

let githubLoaded=false;

async function loadIntegrationStatus(){
 const button=$("#integrationCheckBtn"),status=$("#integrationStatusText"),results=$("#integrationResults"),stamp=$("#integrationCheckedAt");
 if(!session?.access_token){status.textContent="Connectez-vous pour vérifier les intégrations.";return}
 if(button){button.disabled=true;button.textContent="Vérification en cours…"}
 status.textContent="Contrôle réel de Supabase et de l’API Render…";results.innerHTML="";
 try{
  const response=await fetch(API_BASE+"/api/integrations/status",{method:"GET",headers:{"Authorization":"Bearer "+session.access_token}});
  const data=await responseJson(response);
  if(!response.ok)throw new Error(data.error||"Vérification impossible (HTTP "+response.status+").");
  const rows=[
   {name:"Supabase Auth",ok:!!data.supabase?.auth,detail:data.supabase?.auth?"Session administrateur authentifiée.":"Session Supabase non validée."},
   {name:"Supabase Database",ok:!!data.supabase?.database,detail:data.supabase?.detail||"Accès à la base non confirmé."},
   {name:"Render API",ok:!!data.render?.connected,detail:data.render?.detail||"API Render non confirmée."}
  ];
  const agentStatusResponse=await fetch(API_BASE+"/api/agents/status",{method:"GET",headers:{"Authorization":"Bearer "+session.access_token}});
  const agentStatus=await responseJson(agentStatusResponse);
  if(agentStatusResponse.ok){
   const metrics=agentStatus.metrics||{};
   rows.push({
    name:"Moteur d'agents",
    ok:!!metrics.runs,
     detail:(metrics.runs?metrics.runs+" exécution(s), "+(metrics.approved||0)+" approuvée(s), "+(metrics.blocked||0)+" bloquée(s). ":"Aucune exécution d'équipe enregistrée.")+" Persistance serveur : "+(agentStatus.persistence?"active":"clé Supabase manquante."),
   });
  }
  rows.forEach(item=>{
   const card=document.createElement("article");card.className="integration-result";
   const top=document.createElement("div");top.className="integration-result-top";
   const name=document.createElement("b");name.textContent=item.name;
   const pill=document.createElement("span");pill.className="integration-pill "+(item.ok?"is-ok":"is-error");pill.textContent=item.ok?"CONNECTÉ":"À CORRIGER";
   const detail=document.createElement("p");detail.textContent=item.detail;
   top.append(name,pill);card.append(top,detail);results.append(card);
  });
  const allOk=rows.every(item=>item.ok);
  status.textContent=allOk?"Les trois contrôles ont réussi.":"Un ou plusieurs contrôles nécessitent une correction.";
  stamp.textContent="Dernière vérification : "+new Date().toLocaleString("fr-FR");
  toast(allOk?"Toutes les connexions sont opérationnelles.":"Vérification terminée : consultez les détails.");
 }catch(error){
  status.textContent=error.message;
  const card=document.createElement("article");card.className="integration-result";
  const title=document.createElement("b");title.textContent="Contrôle impossible";
  const detail=document.createElement("p");detail.textContent=error.message;
  card.append(title,detail);results.append(card);
  if(stamp)stamp.textContent="Aucune vérification réussie.";
  toast(error.message);
 }finally{if(button){button.disabled=false;button.textContent="Tester les connexions ↻"}}
}
$("#integrationCheckBtn").addEventListener("click",loadIntegrationStatus);

let agentProposal=null;
$("#labRunBtn").addEventListener("click",async()=>{
 const agent=$("#labAgent").value,btn=$("#labRunBtn");
 btn.disabled=true;btn.textContent="Épreuve en cours…";$("#labStatus").textContent="L'agent répond puis sa réponse est évaluée.";
 $("#labResult").hidden=true;
 try{
  const result=await agentApi("/api/agents/test",{agent});
  $("#labScore").textContent=Number.isFinite(result.score)?result.score+"/20":"Non noté";
  $("#labVerdict").textContent=result.verdict;
  $("#labTask").textContent=result.task;
  $("#labAnswer").textContent=result.answer;
  const fill=(selector,items)=>{const list=$(selector);list.innerHTML="";(items||[]).forEach(item=>{const li=document.createElement("li");li.textContent=item;list.append(li)})};
  fill("#labStrengths",result.strengths);fill("#labGaps",result.gaps);
  $("#labAdvice").textContent=result.advice||"";
  $("#labMethod").textContent=result.method;
  $("#labResult").hidden=false;$("#labStatus").textContent="Épreuve terminée.";
 }catch(error){$("#labStatus").textContent=error.message;toast(error.message)}
 finally{btn.disabled=false;btn.textContent="Lancer l'épreuve ↗"}
});

$("#orchestrationRunBtn").addEventListener("click",async()=>{
 const mission=$("#orchestrationMission").value.trim(),btn=$("#orchestrationRunBtn"),status=$("#orchestrationStatus"),output=$("#orchestrationResult");
 if(!mission){toast("Décris la mission avant de lancer l'équipe.");return}
 btn.disabled=true;btn.textContent="Équipe au travail…";status.textContent="Le COO prépare le plan, puis les spécialistes et le QA interviennent.";
 output.hidden=true;output.innerHTML="";
 try{
  const result=await agentApi("/api/agents/orchestrate",{mission});
  try{
   const missionRows=await db("missions",{method:"POST",body:JSON.stringify({
    user_id:state.profile.id,
    title:mission.length>120?mission.slice(0,117)+"…":mission,
    agent_slug:"operations_director",
    status:result.approved?"ready_for_human_review":"blocked_by_qa"
   }),prefer:"return=representation"});
   const missionId=missionRows?.[0]?.id;
   await db("audit_events",{method:"POST",body:JSON.stringify({
    user_id:state.profile.id,
    event_type:"mission.orchestrated",
    entity_type:"mission_run",
    entity_id:result.run_id,
    details:{
     mission_id:missionId,
     approved:result.approved,
     status:result.status,
     duration_ms:result.metrics?.duration_ms,
     model_calls:result.metrics?.model_calls
    }
   }),prefer:"return=minimal"});
  }catch(error){console.warn("Persistance Supabase depuis le navigateur indisponible:",error)}
  const heading=document.createElement("h3");
  heading.textContent=result.approved?"QA validé — prêt pour revue humaine":"Livraison bloquée par le QA";
  const summary=document.createElement("p");
  summary.textContent=result.approved?"Les contrôles IA n'ont pas signalé de défaut bloquant ou majeur. Une validation humaine reste nécessaire.":"Le contrôle qualité a relevé des défauts ou n'a pas autorisé la livraison.";
  const history=document.createElement("ol");
  (result.history||[]).forEach(item=>{const li=document.createElement("li");li.textContent=[item.stage,item.role,item.status].filter(Boolean).join(" — ");history.append(li)});
  const qa=document.createElement("pre");qa.className="github-file-content";qa.textContent=JSON.stringify(result.qa||{},null,2);
  const plan=document.createElement("pre");plan.className="github-file-content";plan.textContent=JSON.stringify(result.plan||{},null,2);
  const work=document.createElement("pre");work.className="github-file-content";work.textContent=JSON.stringify(result.deliverables||[],null,2);
  output.append(heading,summary,document.createElement("h4"),history);
  const qaTitle=document.createElement("h4");qaTitle.textContent="Rapport QA";output.append(qaTitle,qa);
  const planTitle=document.createElement("h4");planTitle.textContent="Plan du COO";output.append(planTitle,plan);
  const workTitle=document.createElement("h4");workTitle.textContent="Livrables des spécialistes";output.append(workTitle,work);
  if(result.correction){const correctionTitle=document.createElement("h4");correctionTitle.textContent="Correction proposée";const correction=document.createElement("pre");correction.className="github-file-content";correction.textContent=typeof result.correction==="string"?result.correction:JSON.stringify(result.correction,null,2);output.append(correctionTitle,correction)}
  const notice=document.createElement("p");notice.textContent=result.notice||"";output.append(notice);
  output.hidden=false;status.textContent=result.approved?"Mission terminée — revue humaine requise.":"Mission terminée — livraison bloquée.";
 }catch(error){status.textContent=error.message;toast(error.message)}
 finally{btn.disabled=false;btn.textContent="Lancer l'équipe supervisée ↗"}
});

async function agentApi(path,body){const response=await fetch(API_BASE+path,{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+session.access_token},body:JSON.stringify(body)});const data=await responseJson(response);if(!response.ok)throw new Error(data.error||"Exécution impossible (HTTP "+response.status+").");return data}
function showAgentPreview(data){
 agentProposal=data;$("#agentProposal").hidden=false;$("#agentBranchResult").hidden=true;
 $("#agentProposalSummary").textContent=data.summary||"Proposition générée.";
 const workers=$("#agentWorkerList");workers.innerHTML="";
 (data.agents||[]).forEach(a=>{const row=document.createElement("p");row.textContent=(a.name||"Agent")+": "+(a.work||"Contribution réalisée.");workers.append(row)});
 const previews=$("#agentFilePreviews");previews.innerHTML="";
 data.files.forEach(file=>{const wrap=document.createElement("details"),summary=document.createElement("summary"),pre=document.createElement("pre");summary.textContent=file.path+" · "+file.content.length+" caractères";pre.textContent=file.content;wrap.append(summary,pre);previews.append(wrap)});
 $("#agentExecutionStatus").textContent="Proposition prête : vérifiez les fichiers avant enregistrement.";
}
$("#agentGenerateBtn").addEventListener("click",async()=>{
 const task=$("#agentTask").value.trim(),repository=$("#githubRepo").value;
 if(!repository){toast("Choisissez d'abord un dépôt GitHub.");return}if(!task){toast("Décrivez la tâche à exécuter.");return}
 const btn=$("#agentGenerateBtn");btn.disabled=true;btn.textContent="Agents au travail…";$("#agentExecutionStatus").textContent="Développeur, designer et testeur mobilisés…";
 try{showAgentPreview(await agentApi("/api/agents/generate-website",{task,repository}));toast("Proposition générée. Vérifiez les fichiers.")}
 catch(error){$("#agentExecutionStatus").textContent=error.message;toast(error.message)}
 finally{btn.disabled=false;btn.textContent="Générer les fichiers ↗"}
});
$("#agentCommitBtn").addEventListener("click",async()=>{
 if(!agentProposal)return;const btn=$("#agentCommitBtn");btn.disabled=true;btn.textContent="Enregistrement…";
 try{
  const result=await agentApi("/api/agents/commit-proposal",{repository:agentProposal.repository,base_branch:agentProposal.base_branch,files:agentProposal.files});
  const panel=$("#agentBranchResult");panel.hidden=false;panel.innerHTML="";
  const msg=document.createElement("p");msg.textContent=result.message;
  const link=document.createElement("a");link.href=result.compare_url;link.target="_blank";link.rel="noopener";link.textContent="Voir les changements sur GitHub ↗";
  const pr=document.createElement("button");pr.className="gold-button";pr.type="button";pr.textContent="Ouvrir une demande de revue (brouillon)";
  pr.addEventListener("click",async()=>{pr.disabled=true;pr.textContent="Ouverture…";try{const data=await agentApi("/api/agents/open-draft-pr",{repository:result.repository,branch:result.branch,base_branch:result.base_branch});const a=document.createElement("a");a.href=data.url;a.target="_blank";a.rel="noopener";a.textContent="Ouvrir la demande de revue #"+data.number+" ↗";panel.append(a);pr.remove()}catch(error){toast(error.message);pr.disabled=false;pr.textContent="Réessayer"}});
  panel.append(msg,link,document.createElement("br"),pr);$("#agentExecutionStatus").textContent="Fichiers enregistrés sur une branche isolée.";toast("Branche créée. Rien n'a été fusionné.");
 }catch(error){$("#agentExecutionStatus").textContent=error.message;toast(error.message)}
 finally{btn.disabled=false;btn.textContent="Créer la branche et enregistrer les fichiers"}
});

async function githubRequest(path){
  const response=await fetch(API_BASE+path,{headers:{"Authorization":"Bearer "+session.access_token}});
  const data=await responseJson(response);
  if(!response.ok)throw new Error(data.error||"Impossible de joindre GitHub (HTTP "+response.status+").");
  return data;
}
function updateGitHubRepoMeta(){
  const select=$("#githubRepo"),option=select?.selectedOptions?.[0],meta=$("#githubRepoMeta");
  if(!option||!option.value){if(meta)meta.textContent="Aucun dépôt sélectionné.";return}
  const branch=option.dataset.defaultBranch||"branche principale inconnue";
  const visibility=option.dataset.private==="true"?"Dépôt privé":"Dépôt public";
  const link=document.createElement("a");link.href=option.dataset.url||("https://github.com/"+option.value);link.target="_blank";link.rel="noopener";link.textContent="Ouvrir sur GitHub ↗";
  meta.textContent=visibility+" · Branche principale : "+branch+" · ";
  meta.append(link);
}
async function loadGitHubWorkspace(force=false){
  if(githubLoaded&&!force)return;
  const refresh=$("#githubRefreshBtn");
  if(refresh){refresh.disabled=true;refresh.textContent="Actualisation…"}
  $("#githubStatusText").textContent="Vérification du jeton puis chargement des dépôts…";
  $("#githubStatusPill").textContent="Vérification";
  try{
    const status=await githubRequest("/api/github/status");
    if(!status.connected)throw new Error(status.message||"Le jeton GitHub n'est pas valide.");
    const result=await githubRequest("/api/github/repos");
    const select=$("#githubRepo"),previous=select.value;
    select.innerHTML="";
    (result.repositories||[]).forEach(repo=>{
      const option=document.createElement("option");option.value=repo.full_name;
      option.textContent=repo.full_name+(repo.private?" · privé":"");
      option.dataset.defaultBranch=repo.default_branch||"";
      option.dataset.private=String(!!repo.private);
      option.dataset.url=repo.html_url||"";
      select.append(option);
    });
    if(!select.options.length)throw new Error("Le jeton est valide, mais aucun dépôt n'est accessible. Vérifiez les droits du jeton GitHub.");
    const preferred="ameth9ndiaye535-a11y/ndiaye-ai";
    const chosen=[...select.options].find(o=>o.value===previous)
      ||[...select.options].find(o=>o.value===preferred)||select.options[0];
    select.value=chosen.value;
    githubLoaded=true;
    $("#githubStatusText").textContent="Compte GitHub "+(status.login?"@"+status.login:"authentifié")+" · "+result.repositories.length+" dépôt(s) chargés. Les écritures sont vérifiées au moment de chaque enregistrement.";
    $("#githubStatusPill").textContent="Authentifié";
    $("#githubFileMeta").textContent=result.repositories.length+" dépôt(s) accessibles"+(result.truncated?" · liste partielle":"")+".";
    updateGitHubRepoMeta();
  }catch(error){
    githubLoaded=false;
    $("#githubStatusText").textContent=error.message;
    $("#githubStatusPill").textContent="À vérifier";
    $("#githubRepo").innerHTML='<option value="">Aucun dépôt disponible</option>';
    $("#githubRepoMeta").textContent="Vérifiez le jeton GitHub et ses autorisations dans Render.";
    $("#githubFileMeta").textContent="Chargement des dépôts impossible.";
    toast(error.message);
  }finally{
    if(refresh){refresh.disabled=false;refresh.textContent="Actualiser ↻"}
  }
}
$("#githubRefreshBtn").addEventListener("click",()=>loadGitHubWorkspace(true));
$("#githubRepo").addEventListener("change",updateGitHubRepoMeta);
$("#githubReadBtn").addEventListener("click",async()=>{
  const repo=$("#githubRepo").value,path=$("#githubPath").value.trim();
  if(!repo||!path){toast("Choisissez un dépôt et un fichier.");return}
  const button=$("#githubReadBtn");button.disabled=true;button.textContent="Lecture…";
  try{
    const selected=$("#githubRepo").selectedOptions[0];const ref=selected?.dataset.defaultBranch||"";
    const data=await githubRequest("/api/github/file?repo="+encodeURIComponent(repo)+"&path="+encodeURIComponent(path)+(ref?"&ref="+encodeURIComponent(ref):""));
    $("#githubFileMeta").textContent=data.repository+" / "+data.path+" · Branche "+(ref||"par défaut")+" · SHA "+data.sha;
    $("#githubFileContent").textContent=data.content;
    toast("Fichier chargé en lecture seule.");
  }catch(error){$("#githubFileMeta").textContent="Lecture impossible";$("#githubFileContent").textContent=error.message;toast(error.message)}
  finally{button.disabled=false;button.textContent="Lire le fichier ↗"}
});

(async function init(){try{const saved=localStorage.getItem("ndiaye_ai_session");if(saved){session=JSON.parse(saved);await enterApp();return}}catch(e){localStorage.removeItem("ndiaye_ai_session");session=null}$("#agencyLanding").hidden=false;$("#authScreen").hidden=true;$("#appShell").hidden=true})();