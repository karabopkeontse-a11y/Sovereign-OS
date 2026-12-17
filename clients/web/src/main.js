const el=id=>document.getElementById(id);
function inAppConfirm({title="Approval required",message,confirmLabel="Continue"}){
 return new Promise(resolve=>{
  const overlay=document.createElement("div");overlay.className="so-approval-overlay";overlay.setAttribute("role","presentation");
  const panel=document.createElement("section");panel.className="so-approval-dialog";panel.setAttribute("role","dialog");panel.setAttribute("aria-modal","true");panel.setAttribute("aria-labelledby","so-approval-title");
  const heading=document.createElement("h3");heading.id="so-approval-title";heading.textContent=title;
  const copy=document.createElement("p");copy.textContent=message;
  const actions=document.createElement("div");actions.className="so-approval-actions";
  const cancel=document.createElement("button");cancel.type="button";cancel.textContent="Cancel";
  const approve=document.createElement("button");approve.type="button";approve.className="primary";approve.textContent=confirmLabel;
  actions.append(cancel,approve);panel.append(heading,copy,actions);overlay.append(panel);document.body.append(overlay);
  const finish=value=>{overlay.remove();document.removeEventListener("keydown",onKey);resolve(value);};
  const onKey=event=>{if(event.key==="Escape")finish(false);};
  cancel.onclick=()=>finish(false);approve.onclick=()=>finish(true);overlay.addEventListener("click",event=>{if(event.target===overlay)finish(false);});
  document.addEventListener("keydown",onKey);approve.focus();
 });
}
function fitMessageComposer(){
 const field=el("message");if(!field)return;
 field.style.setProperty("height","auto","important");field.style.setProperty("height",Math.min(120,Math.max(40,field.scrollHeight))+"px","important");
}
let base="",token="",workspaces=[],active="",intelligenceConversation=null,callConversation=null,collaborationConversation=null,routerData=null,callActive=false,voiceBusy=false,apiConnected=false,listenTimer=null,voiceWaitTimer=null,callSession=0,pendingImages=[],cloudSessionApproval="",voiceCapabilities=null;
let requestedWorkspaceFile=null,launchRequestedWorkspaceFile=false;
let micStream=null,micRecorder=null,micAudioContext=null,micAnalyser=null,micFrame=null,micChunks=[],micDiscard=false,micFinalizing=false,micSpeechStartedAt=0,micLastVoiceAt=0,micNoiseFloor=0.003,micCalibrationStartedAt=0,micAboveCount=0,voiceTranscriptionController=null;
const prefs={sound:true,noticeSeconds:10,voiceRate:1.14,voiceLanguage:"en-ZA",voiceName:""};
try{Object.assign(prefs,JSON.parse(localStorage.getItem("sovereign-ui-preferences")||"{}"));}catch(e){}
if([0.96,1.08].includes(Number(prefs.voiceRate)))prefs.voiceRate=1.14;
function savePrefs(){localStorage.setItem("sovereign-ui-preferences",JSON.stringify(prefs));}
function conversationStorageKey(environment,workspaceId=active){return "so-conversation:"+environment+":"+workspaceId;}
function restoreConversationContexts(){
 if(!active)return;
 try{
  intelligenceConversation=localStorage.getItem(conversationStorageKey("intelligence"))||null;
  callConversation=localStorage.getItem(conversationStorageKey("call"))||null;
  collaborationConversation=localStorage.getItem(conversationStorageKey("collaboration"))||null;
 }catch(error){intelligenceConversation=null;callConversation=null;collaborationConversation=null;}
}
function persistConversationContext(environment,id){
 if(!active)return;
 try{
  const key=conversationStorageKey(environment);
  if(id)localStorage.setItem(key,id);else localStorage.removeItem(key);
 }catch(error){/* Conversation remains available in the active API session. */}
}
let audioContext=null;

let activeAudio=null,activeAudioUrl=null,voiceRequestController=null,activeUtterance=null,lastSpokenText="",voiceStreamController=null,activeLiveSpeechStop=null,bargeInMonitoring=false,bargeInTriggered=false;

let liveRecognition=null,liveInterimText="",liveFinalText="",liveSubmitTimer=null,liveRecognitionRestartTimer=null,liveFinalizing=false,voiceCloudConsentSession=0,voiceModelCloudConsentSession=0;

function stopStreamingRecognition(){
 if(liveSubmitTimer){clearTimeout(liveSubmitTimer);liveSubmitTimer=null;}
 if(liveRecognitionRestartTimer){clearTimeout(liveRecognitionRestartTimer);liveRecognitionRestartTimer=null;}
 const recognition=liveRecognition;
 liveRecognition=null;
 liveInterimText="";
 liveFinalText="";
 if(recognition){
  recognition.onresult=null;
  recognition.onerror=null;
  recognition.onend=null;
  recognition.onstart=null;
  try{recognition.stop();}catch(error){}
 }
}

function stopVoicePlayback(){
    if(activeLiveSpeechStop)activeLiveSpeechStop();
    const controller=voiceRequestController;
    voiceRequestController=null;
    if(controller)controller.abort();

    if(activeUtterance){
        activeUtterance.onstart=null;
        activeUtterance.onend=null;
        activeUtterance.onerror=null;
        activeUtterance=null;
    }
    if(window.speechSynthesis)window.speechSynthesis.cancel();

    if(activeAudio){
        const audio=activeAudio;
        activeAudio=null;
        audio.onended=null;
        audio.onerror=null;
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
    }

    if(activeAudioUrl){
        URL.revokeObjectURL(activeAudioUrl);
        activeAudioUrl=null;
    }
}

function notificationSound(){if(!prefs.sound)return;try{const Ctx=window.AudioContext||window.webkitAudioContext;if(!Ctx)return;audioContext=audioContext||new Ctx();if(audioContext.state==="suspended")audioContext.resume();const now=audioContext.currentTime;[660,880].forEach((hz,i)=>{const osc=audioContext.createOscillator(),gain=audioContext.createGain();osc.type="sine";osc.frequency.value=hz;gain.gain.setValueAtTime(0.0001,now+i*.13);gain.gain.exponentialRampToValueAtTime(.075,now+i*.13+.025);gain.gain.exponentialRampToValueAtTime(.0001,now+i*.13+.18);osc.connect(gain);gain.connect(audioContext.destination);osc.start(now+i*.13);osc.stop(now+i*.13+.2);});}catch(e){/* audio is optional */}}
const providers=["Ollama","llama.cpp","LocalAI","vLLM","Groq","OpenRouter Free","Cloudflare Workers AI","Z.AI","SambaNova","NVIDIA NIM","Mistral API (paid opt-in)"];
const titles={briefing:["Morning Intelligence","Evidence-backed workspace activity, outcomes and next actions."],plugins:["Plugin ecosystem","Manage trusted capabilities and workspace-local permissions."],security:["Sovereign Security Centre","Identity, privileges, audit and workspace protection."],agent:["Agent Collaboration","Mission Control, Agent Council, durable tasks and verified progress."],files:["Workspace files","Find, preview and save documents created in this workspace."],"image-studio":["Workspace Image Studio","Preview, prepare and edit workspace media."],tools:["Local tools","Discover and connect trusted local capabilities."],overview:["Command centre","Your intelligence. Your devices. Your control."],chat:["Workspace intelligence","A private intelligence workspace."],call:["Call your agent","Talk naturally. Hear Sovereign respond."],models:["Model health","Know which intelligence is ready and why."],iot:["IoT operations","Observe connected systems safely."],approvals:["Approval centre","Your permission is required for consequential actions."],settings:["Settings","Configure your local intelligence connection."]};
function safeMissionError(value){
 return String(value||"").replace(/(authorization|bearer|token|api[_ -]?key|password|secret)\s*[:=]\s*[^\s,;]+/gi,"$1=[redacted]").replace(/sk-[A-Za-z0-9_-]{12,}/g,"[redacted]").slice(0,360);
}
function notice(msg,kind="info"){const stack=el("notification-stack");if(!stack)return;const card=document.createElement("article");card.className="toast toast-"+(kind==="error"?"error":kind==="warning"?"warning":"info");const icon=document.createElement("span");icon.className="toast-icon";icon.textContent=kind==="error"?"!":kind==="warning"?"△":"✦";const copy=document.createElement("div");copy.className="toast-copy";const title=document.createElement("b");title.textContent=kind==="error"?"Needs attention":kind==="warning"?"System notice":"SovereignOS";const body=document.createElement("p");body.textContent=msg;copy.append(title,body);const close=document.createElement("button");close.className="toast-close";close.type="button";close.setAttribute("aria-label","Dismiss notification");close.textContent="×";close.onclick=()=>card.remove();card.append(icon,copy,close);stack.append(card);notificationSound();const duration=Math.max(6,Number(prefs.noticeSeconds)||10)*1000;if(kind!=="error")window.setTimeout(()=>{card.classList.add("toast-leaving");window.setTimeout(()=>card.remove(),350);},duration);while(stack.children.length>5){const removable=[...stack.children].find(item=>!item.classList.contains("toast-error"));if(!removable)break;removable.remove();}}
function setBusy(button,busy,label){if(!button)return;button.disabled=busy;if(busy){button.dataset.label=button.textContent;button.textContent=label||"Working…";}else if(button.dataset.label){button.textContent=button.dataset.label;delete button.dataset.label;}}
async function api(path,options={}){if(!base||!token)throw Error("The local SovereignOS session has not been established. Restart the desktop launcher and reconnect.");const {timeoutMs=45000,...request}=options;const signal=request.signal||AbortSignal.timeout(timeoutMs);const r=await fetch(base.replace(/\/$/,"")+path,{...request,signal,headers:{"Content-Type":"application/json","Authorization":"Bearer "+token,...request.headers}});const d=await r.json().catch(()=>({detail:"Invalid response"}));if(!r.ok)throw Error(d.detail||("HTTP "+r.status));return d;}
function setCoreState(state){document.body.dataset.coreState=state;document.querySelectorAll(".orb-wrap,.chat-welcome,.call-shell").forEach(node=>{node.dataset.coreState=state;});const indicator=el("chat-state");if(indicator){const labels={idle:"CORE READY",thinking:"PROCESSING",speaking:"RESPONDING",listening:"LISTENING",error:"ATTENTION REQUIRED",connecting:"CONNECTING"};indicator.textContent=labels[state]||"CORE READY";indicator.dataset.state=state;}}
function briefingCard(target,title,body){
 const host=el(target);if(!host)return;
 const isSummary=target==="briefing-summary";
 if(isSummary){
  const card=document.createElement("article");card.className="briefing-stat-card";
  const heading=document.createElement("small");heading.textContent=title;
  const copy=document.createElement("strong");copy.textContent=body;
  card.append(heading,copy);host.append(card);return;
 }
 const card=document.createElement("details");card.className="briefing-story-card";
 const heading=document.createElement("summary");const label=document.createElement("strong");label.textContent=title;
 const hint=document.createElement("span");hint.textContent="OPEN";heading.append(label,hint);
 const copy=document.createElement("p");copy.textContent=body;
 card.append(heading,copy);host.append(card);
}
function renderRecoveryGuidance(card,recovery){
 if(!recovery||typeof recovery!=="object")return;
 const section=document.createElement("div");section.className="briefing-recovery";
 const title=document.createElement("strong");title.textContent="A practical way forward";
 const cause=document.createElement("p");cause.textContent=recovery.cause||"Review the saved evidence before taking action.";
 const list=document.createElement("ol");
 (Array.isArray(recovery.steps)?recovery.steps:[]).slice(0,5).forEach(step=>{const item=document.createElement("li");item.textContent=step;list.append(item);});
 section.append(title,cause,list);
 if(recovery.tip){const tip=document.createElement("p");tip.className="briefing-recovery-tip";tip.textContent="Sovereign tip · "+recovery.tip;section.append(tip);}
 const destinations={agent:"agent",security:"security",files:"files",approvals:"approvals",models:"settings",settings:"settings"};
 const destination=destinations[recovery.destination];
 if(destination){const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Open "+(recovery.destination_label||"relevant workspace");button.addEventListener("click",()=>view(destination));section.append(button);}
 card.append(section);
}
function renderBriefingCards(target,items,empty,format){
 const host=el(target);if(!host)return;
 host.replaceChildren();
 if(!items.length){const note=document.createElement("p");note.className="muted";note.textContent=empty;host.append(note);return;}
 items.forEach(item=>{
  const data=format(item);
  const card=document.createElement("details");card.className="briefing-story-card";
  const heading=document.createElement("summary"),label=document.createElement("strong"),hint=document.createElement("span");
  label.textContent=data.title||"Workspace item";hint.textContent="OPEN";heading.append(label,hint);
  const body=document.createElement("p");body.textContent=data.body||"";
  card.append(heading,body);renderRecoveryGuidance(card,data.recovery);host.append(card);
 });
}
function renderScheduledMissionCards(items){
 const host=el("briefing-schedules");if(!host)return;host.replaceChildren();
 if(!items.length){const note=document.createElement("p");note.className="muted";note.textContent="No scheduled missions in this workspace.";host.append(note);return;}
 items.forEach(item=>{
  const card=document.createElement("article");card.className="panel";
  const heading=document.createElement("h3");heading.textContent=item.title||"Scheduled mission";
  const copy=document.createElement("p");copy.textContent=
   (item.status||"unknown").replaceAll("_"," ").toUpperCase()+
   " · "+String(item.run_at_utc||"time unavailable")+
   " · "+String(item.timezone_name||"timezone unavailable");
  card.append(heading,copy);
  if(item.id){
   const inspect=document.createElement("button");inspect.type="button";inspect.className="secondary";
   inspect.textContent="Inspect schedule";inspect.dataset.scheduleInspectId=String(item.id);
   card.append(inspect);
  }
  if(item.status==="scheduled"){
   const button=document.createElement("button");button.type="button";button.className="secondary";
   button.textContent="Cancel schedule";button.dataset.scheduleId=String(item.id||"");
   button.disabled=!item.id;card.append(button);
  }
  host.append(card);
 });
}
async function inspectScheduledMissionTimeline(scheduleId,button){
 const panel=el("briefing-schedule-timeline");if(!panel||!active||!scheduleId)return;
 panel.classList.remove("hidden");panel.replaceChildren();
 const heading=document.createElement("h3");heading.textContent="Scheduled mission history";
 const loading=document.createElement("p");loading.className="muted";loading.textContent="Loading saved schedule events…";
 panel.append(heading,loading);setBusy(button,true,"Loading…");
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules/"+encodeURIComponent(scheduleId));
  const schedule=data.schedule||{},events=Array.isArray(data.events)?data.events:[];
  panel.replaceChildren();
  const title=document.createElement("h3");title.textContent=schedule.title||"Scheduled mission";
  const summary=document.createElement("p");summary.textContent=
   "Status: "+String(schedule.status||"unknown").replaceAll("_"," ")+
   " · Run at: "+String(schedule.run_at_utc||"time unavailable")+
   " · Timezone: "+String(schedule.timezone_name||"timezone unavailable");
  panel.append(title,summary);
  if(mission.last_error){
   const failure=document.createElement("p");failure.className="muted";
   failure.textContent="Saved failure detail: "+safeMissionError(mission.last_error)+" · Next: correct this cause, then retry or resume the saved mission.";
   panel.append(failure);
  }
  if(!events.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No schedule events have been recorded.";panel.append(empty);}
  else{
   const list=document.createElement("ol");list.className="mission-timeline";
   events.slice(-100).reverse().forEach(event=>{
    const item=document.createElement("li");
    const name=document.createElement("strong");name.textContent=String(event.event_type||"event").replaceAll("_"," ");
    const meta=document.createElement("p");meta.textContent=String(event.created_at||"time unavailable");
    item.append(name,meta);list.append(item);
   });
   panel.append(list);
  }
 }catch(error){
  panel.replaceChildren();const message=document.createElement("p");message.textContent="Schedule history unavailable: "+error.message;panel.append(message);
 }finally{setBusy(button,false);}
}
async function cancelMissionSchedule(scheduleId,button){
 if(!active||!scheduleId)return;
 if(!await inAppConfirm({title:"Cancel scheduled mission?",message:"This cancels the pending schedule in the active workspace. It cannot cancel a mission that has already entered the queue.",confirmLabel:"Cancel schedule"}))return;
 setBusy(button,true,"Cancelling…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules/"+encodeURIComponent(scheduleId)+"/cancel",{method:"POST",body:JSON.stringify({})});
  notice("Scheduled mission cancelled.");
  await loadWorkspaceBriefing();
 }catch(error){notice("Schedule could not be cancelled: "+error.message,"error");}
 finally{setBusy(button,false);}
}
el("briefing-schedules")?.addEventListener("click",event=>{
 const inspect=event.target.closest("button[data-schedule-inspect-id]");
 if(inspect){inspectScheduledMissionTimeline(inspect.dataset.scheduleInspectId,inspect);return;}
 const button=event.target.closest("button[data-schedule-id]");if(!button)return;
 cancelMissionSchedule(button.dataset.scheduleId,button);
});
function renderMissionCards(items){
 const host=el("briefing-missions");if(!host)return;host.replaceChildren();
 if(!items.length){const note=document.createElement("p");note.className="muted";note.textContent="No saved missions in this workspace.";host.append(note);return;}
 items.forEach(item=>{
  const card=document.createElement("article");card.className="panel";
  const heading=document.createElement("h3");heading.textContent=item.title||"Untitled mission";
  const copy=document.createElement("p");copy.textContent=(item.status||"unknown").replaceAll("_"," ").toUpperCase()+" · "+(item.has_error?"Failure recorded ("+(item.failure_category||"unclassified")+")":"No saved error")+" · "+(item.updated_at||"time unavailable");
  card.append(heading,copy);
  if(item.next_action){
   const recovery=document.createElement("details");recovery.className="briefing-story-card";
   const summary=document.createElement("summary"),label=document.createElement("strong"),hint=document.createElement("span");
   label.textContent="How to recover";hint.textContent="OPEN";summary.append(label,hint);recovery.append(summary);
   renderRecoveryGuidance(recovery,item.next_action);card.append(recovery);
  }

  const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Inspect timeline";
  button.dataset.missionId=String(item.id||"");button.disabled=!item.id;
  card.append(button);host.append(card);
 });
}
async function inspectMissionTimeline(missionId,button){
 const panel=el("briefing-mission-timeline");if(!panel||!active||!missionId)return;
 panel.classList.remove("hidden");panel.replaceChildren();
 const heading=document.createElement("h3");heading.textContent="Mission timeline";
 const loading=document.createElement("p");loading.className="muted";loading.textContent="Loading saved mission events…";
 panel.append(heading,loading);setBusy(button,true,"Loading…");
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/missions/"+encodeURIComponent(missionId));
  const mission=data.mission||{},events=Array.isArray(data.events)?data.events:[];
  panel.replaceChildren();
  const title=document.createElement("h3");title.textContent=mission.title||"Mission";
  const summary=document.createElement("p");summary.textContent=
   "Status: "+String(mission.status||"unknown").replaceAll("_"," ")+
   " · Attempts: "+String(mission.attempts??"not recorded")+"/"+String(mission.max_attempts??"not recorded")+
   " · Updated: "+String(mission.updated_at||"time unavailable");
  panel.append(title,summary);
  if(!events.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No lifecycle events have been recorded.";panel.append(empty);}
  else{
   const list=document.createElement("ol");list.className="mission-timeline";
   events.slice(-100).reverse().forEach(event=>{
    const item=document.createElement("li");
    const name=document.createElement("strong");name.textContent=String(event.event_type||"event").replaceAll("_"," ");
    const meta=document.createElement("p");meta.textContent=
     String(event.created_at||"time unavailable")+
     (event.worker_id?" · Worker "+String(event.worker_id).slice(0,80):"");
    item.append(name,meta);list.append(item);
   });
   panel.append(list);
  }
 }catch(error){
  panel.replaceChildren();const message=document.createElement("p");message.textContent="Mission timeline unavailable: "+error.message;panel.append(message);
 }finally{setBusy(button,false);}
}
el("briefing-missions")?.addEventListener("click",event=>{
 const button=event.target.closest("button[data-mission-id]");if(!button)return;
 inspectMissionTimeline(button.dataset.missionId,button);
});
function setAgentTab(name){
 const allowed=["plan","council"],selected=allowed.includes(name)?name:"plan";
 document.querySelectorAll("[data-agent-tab]").forEach(button=>{const activeTab=button.dataset.agentTab===selected;button.classList.toggle("active",activeTab);button.setAttribute("aria-selected",String(activeTab));button.tabIndex=activeTab?0:-1;});
 document.querySelectorAll("[data-agent-panel]").forEach(panel=>panel.classList.toggle("hidden",panel.dataset.agentPanel!==selected));
}
el("view-agent")?.addEventListener("click",event=>{const button=event.target.closest("[data-agent-tab]");if(button)setAgentTab(button.dataset.agentTab);});
el("view-agent")?.addEventListener("keydown",event=>{if(!event.target.matches("[data-agent-tab]"))return;const tabs=[...document.querySelectorAll("[data-agent-tab]")],index=tabs.indexOf(event.target);if(event.key==="ArrowRight"||event.key==="ArrowLeft"){event.preventDefault();const next=tabs[(index+(event.key==="ArrowRight"?1:-1)+tabs.length)%tabs.length];next.focus();next.click();}});
function paintAgentAvatar(avatar,name,role,id,speaker="agent"){
 if(!avatar)return;
 const kind=speaker==="user"?"user":speaker==="leader"?"leader":"agent";
 avatar.className="agent-chat-avatar agent-chat-avatar--"+kind;
 const label=String(name||"Agent").trim();
 avatar.textContent=kind==="user"?"YOU":kind==="leader"?"SL":label.split(/\s+/).filter(Boolean).slice(0,2).map(part=>part[0]).join("").toUpperCase()||"AI";
 const roleText=String(role||"specialist").toLowerCase();
 const roleCode=roleText.includes("strateg")?"STR":roleText.includes("research")?"RES":roleText.includes("engineer")?"ENG":roleText.includes("creative")?"CRE":kind==="leader"?"LEAD":kind==="user"?"USER":"AGT";
 avatar.dataset.role=roleCode;
 let hash=0;for(const char of String(id||label))hash=(hash*31+char.charCodeAt(0))>>>0;
 avatar.style.setProperty("--agent-hue",String(kind==="leader"?38:kind==="user"?190:hash%360));
 avatar.setAttribute("aria-label",label+" · "+(role||kind));
}
function setBriefingTab(name){
 const allowed=["overview","attention","approvals","schedule","missions","activity"];
 const selected=allowed.includes(name)?name:"overview";
 document.querySelectorAll("[data-briefing-tab]").forEach(button=>{
  const activeTab=button.dataset.briefingTab===selected;
  button.classList.toggle("active",activeTab);button.setAttribute("aria-selected",String(activeTab));button.tabIndex=activeTab?0:-1;
 });
 document.querySelectorAll("[data-briefing-panel]").forEach(panel=>panel.classList.toggle("hidden",panel.dataset.briefingPanel!==selected));
}
el("view-briefing")?.addEventListener("click",event=>{
 const button=event.target.closest("[data-briefing-tab]");if(button)setBriefingTab(button.dataset.briefingTab);
});
el("view-briefing")?.addEventListener("keydown",event=>{
 if(!event.target.matches("[data-briefing-tab]"))return;
 const tabs=[...document.querySelectorAll("[data-briefing-tab]")],index=tabs.indexOf(event.target);
 if(event.key==="ArrowRight"||event.key==="ArrowLeft"){event.preventDefault();const next=tabs[(index+(event.key==="ArrowRight"?1:-1)+tabs.length)%tabs.length];next.focus();next.click();}
});
function renderMorningHero(report){
 const host=el("briefing-hero");if(!host)return;
 const summary=report.summary||{},attention=report.attention||[],approvals=report.pending_approvals||[],missions=report.recent_missions||[];
 const failed=Number(summary.failed_checks||0),pending=Number(summary.pending_approvals||0),blocked=attention.length;
 const hour=new Date().getHours(),greeting=hour<11?"Good morning":hour<17?"Good afternoon":"Good evening";
 const headline=failed>0?"A result needs a closer look.":pending>0?"A decision is waiting on you.":blocked>0?"A few things need your attention.":Number(summary.missions_total||0)>0?"Your work is moving.":"A clear view of your workspace.";
 const lead=failed>0?failed+" verification check"+(failed===1?"":"s")+" recorded a failure. Review the evidence before moving on.":pending>0?pending+" approval"+(pending===1?" is":"s are")+" waiting. Your decision keeps consequential work under your control.":blocked>0?blocked+" active item"+(blocked===1?"":"s")+" need attention. Start with the highest-priority item below.":Number(summary.missions_total||0)>0?Number(summary.missions_total)+" saved mission"+(Number(summary.missions_total)===1?"":"s")+" in this workspace. Your latest progress is ready to review.":"No active blockers or pending approvals are recorded. Use the space to decide what deserves your focus next.";
 const priority=attention[0]?.title||approvals[0]?.title||missions[0]?.title||"No urgent item is recorded";
 const date=new Date().toLocaleDateString(undefined,{weekday:"long",day:"numeric",month:"long",year:"numeric"});
 host.replaceChildren();
 const copy=document.createElement("div");copy.className="briefing-hero-copy";
 const kicker=document.createElement("span");kicker.className="briefing-kicker";kicker.textContent=report.workspace_name||"YOUR WORKSPACE";
 const h=document.createElement("h2");h.textContent=greeting+". "+headline;
 const p=document.createElement("p");p.textContent=lead;
 const priorityLine=document.createElement("div");priorityLine.className="briefing-priority";
 const priorityLabel=document.createElement("small");priorityLabel.textContent="START HERE";
 const priorityTitle=document.createElement("strong");priorityTitle.textContent=priority;
 priorityLine.append(priorityLabel,priorityTitle);copy.append(kicker,h,p,priorityLine);
 const side=document.createElement("div");side.className="briefing-hero-side";
 const dateNode=document.createElement("span");dateNode.className="briefing-date";dateNode.textContent=date.toUpperCase();
 const mark=document.createElement("span");mark.className="briefing-hero-mark";mark.setAttribute("aria-hidden","true");mark.textContent="✦";
 const totals=document.createElement("div");totals.className="briefing-hero-totals";
 [[pending,"DECISIONS"],[blocked,"ATTENTION"],[Number(summary.missions_total||0),"MISSIONS"]].forEach(([value,label])=>{const cell=document.createElement("div");const n=document.createElement("b");n.textContent=String(value);const t=document.createElement("small");t.textContent=label;cell.append(n,t);totals.append(cell);});
 side.append(dateNode,mark,totals);host.append(copy,side);
}
async function loadWorkspaceBriefing(){
 const targets=["briefing-hero","briefing-summary","briefing-attention","briefing-approvals","briefing-missions","briefing-activity","briefing-schedules","briefing-schedule-timeline"];
 if(!active){targets.forEach(id=>{const host=el(id);if(host)host.textContent="Select a workspace to load its briefing.";});return;}
 const button=el("refresh-briefing");setBusy(button,true,"Refreshing…");
 try{
  const [report,scheduleReport]=await Promise.all([api("/api/v1/workspaces/"+encodeURIComponent(active)+"/briefing?limit=8"),api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules?limit=20")]);
  renderScheduledMissionCards(scheduleReport.schedules||[]);
  renderMorningHero(report);
  const summary=report.summary||{},summaryHost=el("briefing-summary");
  summaryHost.replaceChildren();
  const metrics=[
   ["Missions",summary.missions_total||0],
   ["Tasks",summary.tasks_total||0],
   ["Pending approvals",summary.pending_approvals||0],
   ["Checks passed",summary.verified_checks||0],
   ["Checks failed",summary.failed_checks||0]
  ];
  metrics.forEach(([label,value])=>briefingCard("briefing-summary",label,String(value)));
  const statusLine=Object.entries(summary.missions_by_status||{}).map(([key,value])=>key.replaceAll("_"," ")+": "+value).join(" · ");
  if(statusLine)briefingCard("briefing-summary","Mission status",statusLine);
  renderBriefingCards("briefing-attention",report.attention||[],"No blocked, failed or approval-waiting tasks.",item=>({
   title:item.title||"Untitled task",
   body:(item.status||"unknown").replaceAll("_"," ").toUpperCase()+" · Updated "+(item.updated_at||"time unavailable"),
   recovery:item.recovery
  }));
  renderBriefingCards("briefing-approvals",report.pending_approvals||[],"No pending approvals.",item=>({
   title:item.title||"Approval required",
   body:(item.type||"approval").replaceAll("_"," ")+" · "+(item.risk_level||"risk unspecified")+" · Expires "+(item.expires_at||"not supplied"),
   recovery:{cause:"This action is paused until you review it.",steps:["Read the exact requested action and its scope.","Check the risk level and workspace permissions.","Approve or reject it in the Approval Centre."],destination:"approvals",destination_label:"Approval Centre",tip:"Approval records your decision; execution still passes through the trusted worker and permission checks."}
  }));
  renderMissionCards(report.recent_missions||[]);
  const timeline=el("briefing-mission-timeline");timeline.classList.add("hidden");timeline.replaceChildren();
  renderBriefingCards("briefing-activity",report.recent_activity||[],"No recent task or mission events.",item=>({
   title:(item.event_type||"activity").replaceAll("_"," "),
   body:(item.source||"record")+" · "+(item.status||"status not applicable")+" · "+(item.created_at||"time unavailable")
  }));
 }catch(error){notice("Morning Intelligence could not be refreshed: "+error.message,"error");}
 finally{setBusy(button,false);}
}
el("refresh-briefing")?.addEventListener("click",loadWorkspaceBriefing);
let selectedWorkspaceFile=null,workspaceImagePreviewUrl=null,workspaceVideoPreviewUrl=null;
function clearWorkspaceImagePreview(){
 if(workspaceImagePreviewUrl){URL.revokeObjectURL(workspaceImagePreviewUrl);workspaceImagePreviewUrl=null;}
 if(workspaceVideoPreviewUrl){URL.revokeObjectURL(workspaceVideoPreviewUrl);workspaceVideoPreviewUrl=null;}
 const image=el("workspace-image-file-preview"),video=el("workspace-video-file-preview");
 if(image){image.hidden=true;image.removeAttribute("src");}
 if(video){video.pause();video.hidden=true;video.removeAttribute("src");video.load();}
 const dialog=el("workspace-media-dialog");if(dialog?.open)dialog.close();
}
async function loadWorkspaceFiles(focusPath=null,launchNative=false){
 const host=el("workspace-files-list"),count=el("workspace-file-count");
 clearWorkspaceImagePreview();
 if(!host)return;
 host.replaceChildren();
 selectedWorkspaceFile=null;
 const download=el("download-workspace-file");if(download)download.disabled=true;
 el("open-workspace-file-libreoffice").disabled=true;el("open-workspace-file-paint").disabled=true;
 el("workspace-file-title").textContent="File preview";
 el("workspace-file-meta").textContent="Choose a text document to preview it here.";
 el("workspace-file-preview").textContent="Workspace files are private to the selected workspace.";
 if(!active){host.textContent="Select a workspace to browse its files.";return;}
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/files");
  const files=Array.isArray(data.files)?data.files:[];
  count.textContent=files.length+" FILE"+(files.length===1?"":"S");
  if(!files.length){host.innerHTML="";const empty=document.createElement("p");empty.className="muted";empty.textContent="No saved workspace files yet. Completed missions can place their deliverables here.";host.append(empty);return;}
  files.forEach(path=>{
   const button=document.createElement("button");button.type="button";button.className="workspace-file-entry";
   button.textContent=path;button.title="Open "+path;button.dataset.path=path;
   button.onclick=()=>openWorkspaceFile(path,button);
   host.append(button);
  });
  if(focusPath){
   const target=[...host.querySelectorAll(".workspace-file-entry")].find(item=>item.dataset.path===focusPath);
   if(target){await openWorkspaceFile(focusPath,target);if(launchNative&&/\.(?:odt|docx|xlsx|pptx)$/i.test(focusPath))el("open-workspace-file-libreoffice").click();else if(launchNative&&/\.(?:bmp|png|jpe?g)$/i.test(focusPath))el("open-workspace-file-paint").click();}else{const missing=document.createElement("p");missing.className="muted";missing.textContent="The requested mission output was not found in this workspace: "+focusPath+". No other file was opened.";host.prepend(missing);}
  }
 }catch(error){
  const message=document.createElement("p");message.className="muted";message.textContent="Workspace files unavailable: "+error.message;host.append(message);
 }
}
function openWorkspaceMediaDialog(path,kind,sourceUrl){
 const dialog=el("workspace-media-dialog"),stage=el("workspace-media-stage");
 if(!dialog||!stage||!sourceUrl)return;
 stage.replaceChildren();
 const media=kind==="video"?document.createElement("video"):document.createElement("img");
 media.className="workspace-media-full";
 media.src=sourceUrl;
 if(kind==="video"){media.controls=true;media.autoplay=true;media.playsInline=true;}
 else{media.alt=path;media.addEventListener("dblclick",()=>{}, {once:true});}
 stage.append(media);
 el("workspace-media-title").textContent=path;
 el("workspace-media-meta").textContent=(kind==="video"?"Video":"Image")+" · private to "+(workspaces.find(item=>item.id===active)?.name||"the active workspace");
 el("workspace-media-action-status").textContent="Original file remains unchanged.";
 el("workspace-media-edit").hidden=kind!=="image"||! /\.(?:png|jpe?g|bmp)$/i.test(path);
 el("workspace-media-edit").textContent="Open in Image Studio";
 el("workspace-media-prompt").value="";
 dialog.showModal();
}
async function openWorkspaceFile(path,button){
 const preview=el("workspace-file-preview"),title=el("workspace-file-title"),meta=el("workspace-file-meta"),imagePreview=el("workspace-image-file-preview"),videoPreview=el("workspace-video-file-preview");
 clearWorkspaceImagePreview();preview.hidden=false;
 document.querySelectorAll(".workspace-file-entry").forEach(item=>item.classList.toggle("active",item===button));
 const isImage=/\.(?:png|jpe?g|bmp|gif|webp|tiff?)$/i.test(path);
 const isVideo=/\.(?:mp4|webm|ogg|ogv|mov|m4v)$/i.test(path);
 if(isImage||isVideo){
  title.textContent=path;meta.textContent=(isImage?"Image":"Video")+" · private to the active workspace.";
  preview.hidden=true;preview.textContent="";
  selectedWorkspaceFile={path,binary:true,mediaType:isVideo?"video":"image"};
  el("download-workspace-file").disabled=true;
  el("open-workspace-file-libreoffice").disabled=true;
  el("open-workspace-file-paint").disabled=!isImage;
  try{
   const encoded=path.split("/").map(encodeURIComponent).join("/");
   const response=await fetch(base.replace(/\/$/,"")+"/api/v1/workspaces/"+encodeURIComponent(active)+"/media/"+encoded,{
    headers:{"Authorization":"Bearer "+token},signal:AbortSignal.timeout(60000)
   });
   if(!response.ok)throw Error("Media preview unavailable (HTTP "+response.status+").");
   const blob=await response.blob();
   if(isImage&&!blob.type.startsWith("image/"))throw Error("The server did not return an image.");
   if(isVideo&&!blob.type.startsWith("video/")&&!["application/ogg"].includes(blob.type))throw Error("The server did not return a supported video.");
   const url=URL.createObjectURL(blob);
   if(isImage){
    workspaceImagePreviewUrl=url;imagePreview.src=url;imagePreview.hidden=false;
    imagePreview.ondblclick=()=>openWorkspaceMediaDialog(path,"image",workspaceImagePreviewUrl);
    meta.textContent=blob.size+" bytes · double-click to open full-screen";
   }else{
    workspaceVideoPreviewUrl=url;videoPreview.src=url;videoPreview.hidden=false;videoPreview.load();
    videoPreview.ondblclick=()=>openWorkspaceMediaDialog(path,"video",workspaceVideoPreviewUrl);
    meta.textContent=blob.size+" bytes · double-click for full-screen playback";
   }
   button.ondblclick=()=>openWorkspaceMediaDialog(path,isVideo?"video":"image",isVideo?workspaceVideoPreviewUrl:workspaceImagePreviewUrl);
  }catch(error){preview.hidden=false;preview.textContent=error.message;meta.textContent="Media preview unavailable";}
  return;
 }
 el("workspace-video-file-preview").hidden=true;
 if(/\.(?:odt|docx|xlsx|pptx)$/i.test(path)){
  title.textContent=path;meta.textContent="Office document · created or saved inside this workspace.";
  preview.textContent="This document is saved in the active workspace. Open it in LibreOffice to read, edit or export it.";
  selectedWorkspaceFile={path,binary:true};el("download-workspace-file").disabled=true;
  el("open-workspace-file-libreoffice").disabled=false;el("open-workspace-file-paint").disabled=true;return;
 }
 el("open-workspace-file-libreoffice").disabled=true;el("open-workspace-file-paint").disabled=true;
 try{
  const encoded=path.split("/").map(encodeURIComponent).join("/");
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/files/"+encoded);
  const file=data.file;
  selectedWorkspaceFile={path,content:file.content};
  title.textContent=path;meta.textContent=file.bytes+" bytes · SHA-256 "+file.sha256;
  preview.textContent=file.content;
  el("download-workspace-file").disabled=false;
 }catch(error){
  selectedWorkspaceFile=null;el("download-workspace-file").disabled=true;
  title.textContent=path;meta.textContent="Preview unavailable";preview.textContent=error.message;
 }
}
el("workspace-media-close")?.addEventListener("click",()=>el("workspace-media-dialog")?.close());
el("workspace-media-dialog")?.addEventListener("click",event=>{if(event.target===el("workspace-media-dialog"))el("workspace-media-dialog").close();});
el("workspace-media-edit")?.addEventListener("click",async()=>{
 const path=selectedWorkspaceFile?.path;if(!path||selectedWorkspaceFile.mediaType!=="image")return;
 el("workspace-media-dialog")?.close();workspaceImageWorkspace=active;workspaceImageMeta={path};
 view("image-studio");
 await refreshSavedWorkspaceImages();
 const select=el("workspace-image-existing");if(select)select.value=path;
 await refreshWorkspaceImageEditors();
});
el("workspace-media-ask")?.addEventListener("click",async()=>{
 const prompt=el("workspace-media-prompt")?.value.trim()||"Please inspect this workspace media.";
 const path=selectedWorkspaceFile?.path||el("workspace-media-title")?.textContent||"";
 const image=el("workspace-media-stage")?.querySelector("img");
 let message=prompt+"\nWorkspace file: "+path;
 if(image){
  const canvas=document.createElement("canvas"),scale=Math.min(1,1600/Math.max(image.naturalWidth,image.naturalHeight));
  canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
  canvas.getContext("2d").drawImage(image,0,0,canvas.width,canvas.height);
  let quality=.82,blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",quality));
  while(blob&&blob.size>4*1024*1024&&quality>.48){quality-=.1;blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",quality));}
  if(blob&&blob.size<=4*1024*1024){
   const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=reject;reader.readAsDataURL(blob);});
   if(pendingImages.length<4)pendingImages.push(data);
   else notice("The chat already has four image attachments. Remove one before adding this image.","warning");
  }else notice("The image could not be prepared within the 4 MB chat attachment limit. You can still edit it in Image Studio.","warning");
 }else if(selectedWorkspaceFile?.mediaType==="video"){
  message+="\nNote: the video remains local and is not attached to this chat request.";
 }
 view("chat");el("message").value=message;renderAttachmentPreview();el("message").focus();el("workspace-media-dialog")?.close();
});
el("refresh-workspace-files")?.addEventListener("click",loadWorkspaceFiles);
el("upload-workspace-media")?.addEventListener("click",()=>el("workspace-media-upload-input")?.click());
el("workspace-media-upload-input")?.addEventListener("change",async event=>{
 const file=event.target.files?.[0];event.target.value="";
 if(!file)return;
 if(!active||!apiConnected){notice("Connect the API and select a workspace first.","warning");return;}
 const isImage=file.type.startsWith("image/")||/\.(?:png|jpe?g|bmp|gif|webp|tiff?|avif|heic|heif|ico|ppm|pgm|pbm)$/i.test(file.name),isVideo=file.type.startsWith("video/")||/\.(?:mp4|webm|ogg|ogv|mov|m4v)$/i.test(file.name);
 if(!isImage&&!isVideo){notice("Choose an image or supported video file.","warning");return;}
 const limit=isImage?25:100;
 if(file.size<1||file.size>limit*1024*1024){notice("The selected "+(isImage?"image":"video")+" exceeds the "+limit+" MB limit.","warning");return;}
 const workspaceAtStart=active,button=el("upload-workspace-media");
 setBusy(button,true,"Uploading…");
 try{
  const route=isImage?"/images":"/media";
  const response=await fetch(base.replace(/\/$/,"")+"/api/v1/workspaces/"+encodeURIComponent(workspaceAtStart)+route,{
   method:"POST",headers:{"Authorization":"Bearer "+token,"Content-Type":file.type||"application/octet-stream","X-File-Name":file.name},
   body:file,signal:AbortSignal.timeout(120000)
  });
  const result=await response.json().catch(()=>({detail:"Invalid upload response"}));
  if(!response.ok)throw Error(result.detail||("HTTP "+response.status));
  if(active!==workspaceAtStart)throw Error("Workspace changed during upload. The file was saved only to its original workspace.");
  notice(isImage?"Image converted to PNG and saved in this workspace.":"Video saved in this workspace.");
  await loadWorkspaceFiles(result.path);
 }catch(error){notice("Workspace media upload failed: "+error.message,"error");}
 finally{setBusy(button,false);}
});
el("download-workspace-file")?.addEventListener("click",()=>{
 if(!selectedWorkspaceFile)return;
 const blob=new Blob([selectedWorkspaceFile.content],{type:"text/plain;charset=utf-8"});
 const url=URL.createObjectURL(blob),link=document.createElement("a");
 link.href=url;link.download=selectedWorkspaceFile.path.split("/").pop();
 document.body.append(link);link.click();link.remove();URL.revokeObjectURL(url);
});
el("open-workspace-file-libreoffice")?.addEventListener("click",async()=>{
 if(!selectedWorkspaceFile||! /\.(?:odt|docx|xlsx|pptx)$/i.test(selectedWorkspaceFile.path))return;
 const button=el("open-workspace-file-libreoffice");setBusy(button,true,"Requesting approval…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/sovereign.documents/request-approval",{
   method:"POST",body:JSON.stringify({capability_id:"documents.open_workspace_odt",payload:{path:selectedWorkspaceFile.path}})
  });
  notice(result.note||"Document opening request submitted for your approval.");
  view("approvals");await approvals();
 }catch(error){notice("Document approval request failed: "+error.message+". Install and enable Sovereign Documents and grant its document-opening permission in Plugins first.","error");}
 finally{setBusy(button,false);}
});
el("open-workspace-file-paint")?.addEventListener("click",async()=>{
 if(!selectedWorkspaceFile||!selectedWorkspaceFile.binary||!/\.(?:bmp|png|jpe?g)$/i.test(selectedWorkspaceFile.path))return;
 const button=el("open-workspace-file-paint");setBusy(button,true,"Requesting approval…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/sovereign.paint/request-approval",{
   method:"POST",body:JSON.stringify({capability_id:"paint.open_workspace_image",payload:{path:selectedWorkspaceFile.path}})
  });
  notice(result.note||"Paint editing request submitted for your approval.");
  view("approvals");await approvals();
 }catch(error){notice("Paint approval request failed: "+error.message+". Install and enable Sovereign Paint and grant its image-editing permission in Plugins first.","error");}
 finally{setBusy(button,false);}
});
async function loadLocalToolRequests(){
 const host=el("local-tool-requests");if(!host)return;
 host.replaceChildren();
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/local-tool-requests");
  const requests=data.requests||[];
  if(!requests.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No integration requests for this workspace yet.";host.append(empty);return;}
  requests.forEach(request=>{
   const card=document.createElement("article");card.className="panel";
   const heading=document.createElement("h3");heading.textContent=request.candidate_name;
   const status=document.createElement("span");status.className="status-tag status-idle";status.textContent=request.status.replaceAll("_"," ").toUpperCase();
   const workflow=document.createElement("p");workflow.textContent=request.requested_workflow;
   const meta=document.createElement("small");meta.className="muted";meta.textContent="Request "+request.id+" · "+new Date(request.created_at).toLocaleString();
   const note=document.createElement("small");note.className="muted";note.textContent="No adapter execution or workspace permission is enabled by this request.";
   card.append(heading,status,workflow,meta,note);host.append(card);
  });
 }catch(error){const note=document.createElement("p");note.className="muted";note.textContent="Integration requests unavailable: "+error.message;host.append(note);}
}
async function loadMailboxConnections(){
 const host=el("mailbox-connection-list"),enable=el("enable-mailbox-agent-access");
 if(!host||!active)return;
 host.replaceChildren();
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/status");
  const connections=result.connections||[];
  let connected=false;
  connections.forEach(item=>{
   connected=connected||!!item.connected;
   const card=document.createElement("article");card.className="mailbox-identity";
   const icon=document.createElement("span");icon.className="mailbox-provider-icon";icon.textContent=item.provider==="gmail"?"G":"M";
   const details=document.createElement("div");details.className="mailbox-identity-details";
   const title=document.createElement("b");title.textContent=item.provider==="gmail"?"Google Gmail":"Microsoft 365";
   const account=document.createElement("small");account.textContent=item.connected?(item.account_email||"Authenticated account"):"Not connected";
   const state=document.createElement("span");state.className="status-tag "+(item.connected?"status-safe":"status-idle");state.textContent=item.connected?"AUTHENTICATED":item.vault_available===false?"VAULT UNAVAILABLE":"DISCONNECTED";
   details.append(title,account);
   card.append(icon,details,state);
   if(item.connected){
    const scopes=document.createElement("small");scopes.className="mailbox-scopes";scopes.textContent="Granted: "+(item.scope||[]).join(" · ");
    card.append(scopes);
    const disconnect=document.createElement("button");disconnect.type="button";disconnect.className="danger";disconnect.textContent="Disconnect";
    disconnect.addEventListener("click",()=>disconnectMailbox(item.provider));card.append(disconnect);
   }
   host.append(card);
  });
  if(!connections.length){const p=document.createElement("p");p.className="muted";p.textContent="No mailbox providers are available.";host.append(p);}
  if(enable){
   const granted=result.agent_access_enabled===true;
   enable.disabled=!connected&&!granted;
   enable.dataset.enabled=granted?"true":"false";
   enable.textContent=granted?"Pause agent access":"Enable read-only access";
   enable.classList.toggle("danger",granted);
   enable.classList.toggle("primary",!granted);
  }
 }catch(error){
  const p=document.createElement("p");p.className="muted";p.textContent="Mailbox connection status unavailable: "+error.message;host.append(p);
  if(enable){enable.disabled=true;enable.dataset.enabled="false";enable.textContent="Access status unavailable";}
 }
}
async function connectMailboxProvider(provider,buttonId){
 const popup=window.open("about:blank","_blank");
 const button=el(buttonId);setBusy(button,true,"Preparing secure sign-in…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/connect",{method:"POST",body:JSON.stringify({provider})});
  if(!popup){throw Error("Allow pop-ups for SovereignOS, then retry provider sign-in.");}
  popup.opener=null;popup.location.replace(result.authorization_url);
  notice("Complete the provider sign-in in the new window. Return here and refresh mailbox status when it finishes.");
 }catch(error){if(popup)popup.close();notice(error.message,"error");}
 finally{setBusy(button,false);}
}
async function enableMailboxAgentAccess(){
 const approved=await inAppConfirm({
  title:"Grant workspace agents inbox access?",
  message:"Agents in "+(workspaces.find(w=>w.id===active)?.name||"this workspace")+" will be able to search the connected inbox and read selected message bodies. They will not be able to send, forward, delete, move messages, download attachments or change mailbox rules. Email content is treated as untrusted data. Message bodies read by agents are retained in this workspace's mission execution receipts/history for recovery; security audit events exclude message content.",
  confirmLabel:"Grant read-only inbox access"
 });
 if(!approved)return;
 const button=el("enable-mailbox-agent-access");setBusy(button,true,"Applying least-privilege grants…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/enable-agent-access",{method:"POST",body:JSON.stringify({confirmed:true})});
  notice("Read-only inbox access is enabled for this workspace. The permission changes are recorded in the audit trail.");
  await loadMailboxConnections();await loadSecurityOverview();
 }catch(error){notice(error.message,"error");}
 finally{setBusy(button,false);}
}
async function disableMailboxAgentAccess(){
 const approved=await inAppConfirm({
  title:"Pause inbox access for workspace agents?",
  message:"This immediately revokes both inbox capabilities for "+(workspaces.find(w=>w.id===active)?.name||"this workspace")+" agents will no longer be able to search or read messages. Your provider account remains connected in the operating-system credential vault, so you can re-enable access later.",
  confirmLabel:"Pause agent access"
 });
 if(!approved)return;
 const button=el("enable-mailbox-agent-access");setBusy(button,true,"Revoking workspace grants…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/disable-agent-access",{method:"POST",body:JSON.stringify({confirmed:true})});
  notice("Inbox access paused. Credentials remain connected; agent capabilities are disabled and audited.");
  await loadMailboxConnections();await loadSecurityOverview();
 }catch(error){notice(error.message,"error");}
 finally{setBusy(button,false);}
}
async function disconnectMailbox(provider){
 const approved=await inAppConfirm({
  title:"Disconnect "+(provider==="gmail"?"Gmail":"Microsoft 365")+"?",
  message:"SovereignOS will delete this workspace's locally stored OAuth credentials and revoke mailbox plugin permissions. Also remove the SovereignOS app grant in your provider account to revoke any remaining provider-side authorization.",
  confirmLabel:"Disconnect and revoke local access"
 });
 if(!approved)return;
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/"+encodeURIComponent(provider),{method:"DELETE"});
  notice("Local mailbox credentials deleted and workspace agent access disabled.");
  await loadMailboxConnections();await loadSecurityOverview();
 }catch(error){notice(error.message,"error");}
}
async function loadSecurityOverview(){
 const posture=el("security-plugin-posture"),audit=el("security-audit-events");
 if(!active)return;
 if(el("security-active-workspace"))el("security-active-workspace").textContent=(workspaces.find(w=>w.id===active)?.name||"ACTIVE").toUpperCase();
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/security/overview");
  if(posture){
   posture.replaceChildren();
   (result.plugins||[]).forEach(plugin=>{
    const card=document.createElement("div");card.className="security-plugin-row";
    const head=document.createElement("div");head.className="security-plugin-head";
    const name=document.createElement("b");name.textContent=plugin.name||plugin.plugin_id;
    const state=document.createElement("span");state.className="status-tag "+(plugin.status==="enabled"?"status-safe":"status-idle");state.textContent=(plugin.status||"unknown").toUpperCase();
    head.append(name,state);card.append(head);
    (plugin.capabilities||[]).forEach(cap=>{
     const line=document.createElement("div");line.className="security-capability";
     const label=document.createElement("span");label.textContent=cap.capability_id+" · "+cap.risk_level;
     const grant=document.createElement("span");const granted=plugin.permissions?.[cap.capability_id]===true;
     grant.className="security-grant "+(granted?"grant-on":"grant-off");grant.textContent=granted?"GRANTED":"NOT GRANTED";
     line.append(label,grant);card.append(line);
    });
    posture.append(card);
   });
   if(!(result.plugins||[]).length){const p=document.createElement("p");p.className="muted";p.textContent="No plugins are installed in this workspace.";posture.append(p);}
  }
  if(audit){
   audit.replaceChildren();
   (result.audit_events||[]).slice(0,20).forEach(event=>{
    const row=document.createElement("div");row.className="security-event";
    const title=document.createElement("b");title.textContent=(event.event_type||"event").replaceAll("_"," ").toUpperCase();
    const detail=document.createElement("span");detail.textContent=(event.plugin_id||"plugin")+" · "+(event.details?.capability_id||event.details?.provider||event.actor||"system");
    const time=document.createElement("small");time.textContent=event.created_at||"";
    row.append(title,detail,time);
    if(event.event_type==="execution_failed"&&event.details?.user_message){
     const explanation=document.createElement("p");explanation.className="security-event-explanation";explanation.textContent=event.details.user_message;row.append(explanation);
     const diagnostic={
      request_id:event.details.request_id||"unavailable",
      plugin_id:event.plugin_id||"plugin",
      capability_id:event.details.capability_id||"unknown",
      diagnostic_code:event.details.diagnostic_code||"execution_failed",
      error_type:event.details.error_type||"Error",
      explanation:event.details.user_message,
      occurred_at:event.created_at||""
     };
     const copy=document.createElement("button");copy.type="button";copy.className="button button-secondary security-diagnostic-copy";copy.textContent="Copy diagnostic details";copy.setAttribute("aria-label","Copy redacted diagnostic details for "+diagnostic.request_id);
     copy.addEventListener("click",()=>copyMessageText(JSON.stringify(diagnostic,null,2)));
     row.append(copy);
    }
    audit.append(row);
   });
   if(!(result.audit_events||[]).length){const p=document.createElement("p");p.className="muted";p.textContent="No plugin security events recorded in this workspace yet.";audit.append(p);}
  }
 }catch(error){
  [posture,audit].filter(Boolean).forEach(host=>{host.replaceChildren();const p=document.createElement("p");p.className="muted";p.textContent="Security telemetry unavailable: "+error.message;host.append(p);});
 }
}
el("connect-gmail")?.addEventListener("click",()=>connectMailboxProvider("gmail","connect-gmail"));
el("connect-microsoft")?.addEventListener("click",()=>connectMailboxProvider("microsoft","connect-microsoft"));
el("refresh-mailbox-connections")?.addEventListener("click",()=>{loadMailboxConnections();loadSecurityOverview();});
el("enable-mailbox-agent-access")?.addEventListener("click",()=>el("enable-mailbox-agent-access")?.dataset.enabled==="true"?disableMailboxAgentAccess():enableMailboxAgentAccess());
async function loadTrustedLocalAdapters(){
 const host=el("trusted-local-adapters");if(!host||!active)return;
 host.replaceChildren();
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/local-tool-adapters");
  (result.adapters||[]).forEach(adapter=>{
   const card=document.createElement("article");card.className="plugin-card";
   const title=document.createElement("h4");title.textContent=adapter.name||adapter.capability_id;
   const status=document.createElement("span");status.className="status-tag "+(adapter.adapter_available?"status-safe":"status-idle");status.textContent=adapter.adapter_available?"ADAPTER SHIPPED":"UNAVAILABLE";
   const detail=document.createElement("p");detail.textContent=adapter.description||"";
   const capability=document.createElement("small");capability.className="muted";capability.textContent=adapter.plugin_id+" · "+adapter.capability_id+" · "+adapter.risk_level+" risk";
   const match=document.createElement("p");match.textContent=adapter.matched_local_apps?.length?"Detected app: "+adapter.matched_local_apps.map(item=>item.name).join(", "):"No exact supported local app match reported.";
   const policy=document.createElement("small");policy.className="muted";policy.textContent=adapter.note||"Workspace installation and capability permissions are separate requirements; elevated actions retain their approval policy.";
   card.append(title,status,detail,capability,match,policy);host.append(card);
  });
  if(!result.adapters?.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No trusted local adapters are currently registered.";host.append(empty);}
 }catch(error){const note=document.createElement("p");note.className="muted";note.textContent="Trusted adapter catalogue unavailable: "+error.message;host.append(note);}
}
async function loadLocalTools(){
 const host=el("local-tool-list"),summary=el("local-tool-summary");if(!host||!summary)return;
 host.replaceChildren();summary.textContent="Scanning local application inventory…";
 try{
  const [inventory,workspacePlugins]=await Promise.all([
   api("/api/v1/local-tools/scan",{method:"POST",body:JSON.stringify({})}),
   api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins").catch(()=>({plugins:[]}))
  ]);
  const installedPlugins=workspacePlugins.plugins||[];
  summary.textContent=(inventory.count||0)+" application candidates detected · "+String(inventory.platform||"platform")+" · matched against this workspace's trusted adapters";
  const tools=inventory.tools||[];
  if(!tools.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No supported local applications were detected. You can still request a trusted integration.";host.append(empty);}
  tools.forEach(item=>{
   const card=document.createElement("article");card.className="panel";
   const heading=document.createElement("h3");heading.textContent=item.name||"Unidentified application";
   const status=document.createElement("span");status.className="status-tag status-idle";status.textContent=item.trust_state==="unknown_unverified"?"UNKNOWN · DISABLED":"DETECTED · UNVERIFIED";
   const category=document.createElement("p");category.textContent="Category: "+(item.category||"unclassified")+" · Risk: "+(item.risk_level||"unknown");
   const path=document.createElement("small");path.className="muted";path.textContent=item.path||"Path unavailable";
   const caps=document.createElement("p");caps.textContent=(item.capabilities||[]).length?"Candidate capabilities: "+item.capabilities.join(", "):"No capabilities assigned.";
   const identity=(String(item.name||"")+" "+String(item.path||"")).toLowerCase();
   const integration=identity.includes("paint")||identity.includes("mspaint")?{plugin:"sovereign.paint",cap:"paint.open_workspace_image",view:"image-studio",label:"Use Paint on a workspace image"}:
    identity.includes("gimp")?{plugin:"sovereign.gimp",cap:"gimp.open_workspace_image",view:"image-studio",label:"Use GIMP on a workspace image"}:
    identity.includes("krita")?{plugin:"sovereign.krita",cap:"krita.open_workspace_image",view:"image-studio",label:"Use Krita on a workspace image"}:
    item.category==="productivity"?{plugin:"sovereign.documents",cap:"documents.open_workspace_odt",view:"files",label:"Open a workspace document"}:null;
   const installed=integration&&installedPlugins.find(value=>value.plugin_id===integration.plugin);
   const capability=installed?.capabilities?.find(value=>value.capability_id===integration.cap);
   const ready=!!installed&&installed.status==="enabled"&&capability?.runtime_available===true&&installed.permissions?.[integration.cap]===true;
   const footer=document.createElement("small");footer.className="muted";
   footer.textContent=!integration?"Inventory only · no trusted adapter is mapped":!installed?"Detected · install the matching trusted plugin in this workspace":installed.status!=="enabled"?"Plugin installed but disabled":!capability?.runtime_available?"No trusted runtime adapter available":!ready?"Plugin enabled · capability permission not granted":"Connected to trusted workspace adapter · individual approval still applies";
   card.append(heading,status,category,path,caps,footer);
   if(ready){
    const workflowButton=document.createElement("button");workflowButton.type="button";workflowButton.className="secondary";
    workflowButton.textContent=integration.label;
    workflowButton.addEventListener("click",()=>view(integration.view));
    card.append(workflowButton);
   }
   if(item.trust_state==="unknown_unverified"){
    const requestButton=document.createElement("button");requestButton.type="button";requestButton.className="secondary";requestButton.textContent="Request integration";
    requestButton.addEventListener("click",async()=>{
     const workflow=window.prompt("Describe what SovereignOS should be able to do with "+(item.name||"this application")+". This request grants no access:");
     if(workflow===null)return;
     if(workflow.trim().length<10){notice("Please describe the requested workflow in at least 10 characters.","warning");return;}
     requestButton.disabled=true;
     try{
      await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/local-tool-requests",{method:"POST",body:JSON.stringify({candidate_id:item.id,requested_workflow:workflow.trim()})});
      requestButton.textContent="Request submitted";footer.textContent="Request pending trusted adapter review · no permissions granted";
      await loadLocalToolRequests();notice("Integration request saved for this workspace. The application remains disabled.");
     }catch(error){notice("Could not save integration request: "+error.message,"error");requestButton.disabled=false;}
    });
    card.append(requestButton);
   }
   host.append(card);
  });
 }catch(error){summary.textContent="Local tool inventory unavailable: "+error.message;const note=document.createElement("p");note.className="muted";note.textContent="Reconnect the local engine and try again.";host.append(note);}
 await loadLocalToolRequests();
 await loadTrustedLocalAdapters();
}
el("refresh-local-tools")?.addEventListener("click",()=>loadLocalTools());
function view(name){document.querySelectorAll(".view").forEach(x=>x.classList.add("hidden"));el("view-"+name).classList.remove("hidden");document.querySelectorAll(".nav").forEach(x=>x.classList.toggle("active",x.dataset.view===name));el("title").textContent=titles[name][0];el("header-sub").textContent=titles[name][1];if(name==="call")updateCallSupport();if(name==="files"){const focusPath=requestedWorkspaceFile,launch=launchRequestedWorkspaceFile;requestedWorkspaceFile=null;launchRequestedWorkspaceFile=false;loadWorkspaceFiles(focusPath,launch);}if(name==="agent"){loadAgentTasks();loadCollaborationHistory();loadAgentCouncil();if(!el("specialist-list").querySelector("input"))loadSpecialists();}if(name==="briefing")loadWorkspaceBriefing();if(name==="plugins")loadPlugins().catch(error=>notice("Plugin catalogue unavailable: "+error.message,"error"));if(name==="security"){loadMailboxConnections();loadSecurityOverview();}if(name==="tools")loadLocalTools();if(name==="image-studio"){refreshSavedWorkspaceImages().catch(error=>notice(error.message,"error"));refreshWorkspaceImageEditors().catch(error=>notice(error.message,"error"));}if(name==="approvals")approvals().catch(error=>notice(error.message,"error"));if(name==="settings")bindPreferences();}
document.querySelectorAll(".nav").forEach(b=>b.onclick=()=>view(b.dataset.view));
document.querySelectorAll("[data-go]").forEach(b=>b.onclick=()=>view(b.dataset.go));
const workspaceProfiles={
 "Opportunity Finder":{subtitle:"Opportunity intelligence · evidence, qualification and decisions",summary:"Find and assess business opportunities with traceable evidence.",items:["Opportunity discovery and research","Evidence corroboration and confidence","Market and feasibility assessment","Human-reviewed opportunity shortlist"]},
 "Social Lead Hunter":{subtitle:"Lead intelligence · prospecting, qualification and pipeline",summary:"Discover, qualify and organise prospects without unauthorised outreach.",items:["Prospect and company discovery","Lead qualification and prioritisation","CRM-ready lead records","Outreach drafts for human review"]},
 "SmartFlow BW":{subtitle:"Thothi · customer experience and workflow intelligence",summary:"Thothi helps coordinate customer conversations and practical business workflows.",items:["Customer question understanding","Support response drafting","Workflow and task coordination","Escalation and follow-up tracking"]},
 "Nikolai Creative Studio":{subtitle:"Creative studio · brand systems and production",summary:"Turn creative briefs into organised, reviewable production deliverables.",items:["Creative briefs and concepts","Brand-consistent copy and assets","Image and document production","Review-ready campaign packages"]},
 "Yard Truths":{subtitle:"Editorial workspace · research, stories and publishing",summary:"Develop evidence-aware editorial work and publication-ready drafts.",items:["Story and topic research","Source checking and fact separation","Editorial drafting","Human-approved publishing packages"]},
 "Hustle Pack BW":{subtitle:"Business operations · practical execution and growth",summary:"Organise business-building work into concrete outputs and next actions.",items:["Business planning and validation","Offer and campaign development","Operational checklists","Trackable execution deliverables"]},
 "SovereignOS":{subtitle:"Platform command · agents, integrations and system control",summary:"Manage the intelligence platform, its workspaces, tools and execution.",items:["Agent Collaboration and mission delivery","Local tools and trusted plugins","System health and model routing","Security, approvals and audit history"]}
};
function renderWorkspaceProfile(workspace){
 const host=el("workspace-focus");if(!host)return;host.replaceChildren();
 const profile=workspaceProfiles[workspace?.name]||{subtitle:"General intelligence · research, planning and creation",summary:workspace?.purpose||"A private workspace for your work.",items:["Research and analysis","Plans and deliverables","Workspace files and memory","Approved tools and integrations"]};
 if(el("header-sub"))el("header-sub").textContent=profile.subtitle;
 const intro=document.createElement("article");intro.className="panel";
 const heading=document.createElement("h3");heading.textContent=workspace?.name||"Choose a workspace";
 const summary=document.createElement("p");summary.textContent=profile.summary;
 intro.append(heading,summary);host.append(intro);
 const outputs=document.createElement("article");outputs.className="panel";
 const title=document.createElement("h3");title.textContent="Specialist capabilities & deliverables";
 const list=document.createElement("ul");list.className="settings-list";
 profile.items.forEach(item=>{const li=document.createElement("li");li.textContent=item;list.append(li);});
 outputs.append(title,list);host.append(outputs);
 const controls=document.createElement("article");controls.className="panel";
 const capTitle=document.createElement("h3");capTitle.textContent="Workspace controls";
 const links=[["Intelligence","chat"],["Agent Collaboration","agent"],["Plugins","plugins"],["Security Centre","security"]];
 controls.append(capTitle);
 links.forEach(([label,target])=>{const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent=label;button.addEventListener("click",()=>view(target));controls.append(button);});
 host.append(controls);
}
function renderWorkspaces(){const s=el("workspace");s.replaceChildren();workspaces.forEach(w=>{const o=document.createElement("option");o.value=w.id;o.textContent=w.name;s.append(o)});s.value=active;const w=workspaces.find(x=>x.id===active);renderWorkspaceProfile(w);el("active").textContent=w?.name||"Not connected";el("chat-title").textContent=w?.name==="SmartFlow BW"?"Thothi · SmartFlow BW":"SovereignOS · "+(w?.name||"Workspace");if(el("intel-presence"))el("intel-presence").textContent=w?w.purpose:"No active workspace selected";el("workspace-list").replaceChildren(...workspaces.map(w=>{const d=document.createElement("div");d.className="workspace-row";const b=document.createElement("b");b.textContent=w.name;const p=document.createElement("small");p.textContent=w.purpose;d.append(b,p);return d;}));}
async function autoConnectLocal(){
 const feedback=el("settings-feedback");
 const preferred=Number(new URLSearchParams(location.search).get("apiPort"))||8765;
 const ports=[...Array(20)].map((_,i)=>preferred+i);
 let lastError="No local SovereignOS API answered the bootstrap request.";
 for(let attempt=0;attempt<4;attempt++){
  for(const port of ports){
   try{
    const response=await fetch("http://127.0.0.1:"+port+"/api/v1/bootstrap",{cache:"no-store",signal:AbortSignal.timeout(900)});
    if(!response.ok){lastError="API port "+port+" returned HTTP "+response.status+" from bootstrap.";continue;}
    const session=await response.json();
    if(!session.api_url||!session.token){lastError="The local API answered without a valid desktop session.";continue;}
    base=session.api_url;token=session.token;
    await connect();
    return;
   }catch(error){lastError=error?.message||String(error);}
  }
  if(feedback)feedback.textContent="Searching for the local intelligence core… (attempt "+(attempt+1)+"/12)";
  await new Promise(resolve=>setTimeout(resolve,500));
 }
 if(feedback)feedback.textContent="Could not discover the local API. "+lastError+" Confirm the desktop engine is running, then select Reconnect local engine. No URL or token entry is needed."; 
}
async function connect(){
 const button=el("save");
 apiConnected=false;updateCallSupport();
 setBusy(button,true,"Connecting…");
 el("settings-feedback").textContent="Checking API and authenticating…";
 try{
  if(!base||!token)throw Error("Automatic local session is missing. Confirm the SovereignOS desktop engine is running.");
  const h=await fetch(base.replace(/\/$/,"")+"/api/v1/health",{cache:"no-store",signal:AbortSignal.timeout(2500)});
  if(!h.ok)throw Error("API health check failed (HTTP "+h.status+")");
  const ws=await api("/api/v1/workspaces");
  workspaces=ws.workspaces;
  active=workspaces.some(w=>w.id===active)?active:(workspaces[0]?.id||"");
  renderWorkspaces();
  apiConnected=true;
  updateCallSupport();
  el("dot").classList.add("online");
  el("connection").textContent="API connected · loading services";
  el("connect").textContent="API connected ✓";
  el("footer").textContent="API authenticated";
  el("mode").textContent="LIVE API";
  el("settings-feedback").textContent="API authenticated successfully. Loading workspace services…";
  notice("SovereignOS API authenticated. Loading workspace services…");
  const results=await Promise.allSettled([models(),devices(),approvals(),conversations(),voiceStatus()]);
  const failed=results.filter(x=>x.status==="rejected");
  el("connection").textContent=routerData?.providers?.length?"API connected · models configured":"API connected · no model configured";
  if(failed.length){
   const msg=failed.length+" optional service panel(s) could not load. The API connection is still active.";
   el("settings-feedback").textContent=msg;
   notice(msg,"error");
  }else{
   el("settings-feedback").textContent="Connected. Workspace, models, devices and approvals loaded.";
   notice("SovereignOS API connected. All panels loaded.");
  }
 }catch(e){
  apiConnected=false;updateCallSupport();
  el("dot").classList.remove("online");
  el("connection").textContent="API disconnected";
  el("connect").textContent="Connect API";
  el("footer").textContent="Connection failed";
  el("mode").textContent="OFFLINE";
  el("settings-feedback").textContent=e.message;
  notice(e.message,"error");
 }finally{setBusy(button,false);}
}
async function voiceStatus(){try{voiceCapabilities=await api("/api/v1/voice/status");}catch(error){voiceCapabilities={available:false,reason:error.message||"Voice readiness could not be checked."};}updateCallSupport();return voiceCapabilities;}
async function conversations(){
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/conversations");
  const box=el("messages");box.replaceChildren();
  if(!data.conversations.length){intelligenceConversation=null;persistConversationContext("intelligence",null);box.textContent="No conversations in this workspace yet. Start a new conversation below.";return;}
  const current=data.conversations.find(item=>item.id===intelligenceConversation);
  const chosen=current||data.conversations[0];
  const showHistory=async item=>{
    intelligenceConversation=item.id;persistConversationContext("intelligence",item.id);box.replaceChildren();
    const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/conversations/"+encodeURIComponent(item.id)+"/messages");
    result.messages.forEach(message=>addBubble(message.role,message.content));
  };
  const rail=document.createElement("div");rail.className="conversation-history-rail";
  data.conversations.forEach(item=>{
    const button=document.createElement("button");button.className="history-item";
    button.textContent=item.title;button.classList.toggle("history-active",item.id===chosen.id);
    button.onclick=()=>showHistory(item).catch(error=>notice(error.message,"error"));rail.append(button);
  });
  box.append(rail);await showHistory(chosen);
}
async function models(){
 try{
  const data=await api("/api/v1/models/health");routerData=data;
  const list=el("model-list");list.replaceChildren();
  const configured=data.providers||[];
  const count=status=>configured.filter(item=>item.status===status).length;
  const ready=count("ready"),configuredCount=count("configured"),stale=count("stale"),offline=count("offline"),cooldown=count("cooldown");
  const activeModel=configured.find(item=>item.active);
  const statusLabel=status=>({
   ready:"READY",configured:"CONFIGURED · NOT YET TESTED",stale:"STALE",offline:"OFFLINE",cooldown:"COOLDOWN"
  }[status]||"UNAVAILABLE");
  el("models-count").textContent=activeModel?"1 ACTIVE":"0 ACTIVE";
  el("overview-model-detail").textContent=activeModel
   ?activeModel.provider+" · "+activeModel.model+" · "+statusLabel(activeModel.status)
   :configured.length+" configured · choose a model to activate";
  el("model-summary").textContent=(activeModel
   ?"Selected: "+activeModel.provider+" · "+activeModel.model
   :"No active selection")+" · "+ready+" ready · "+configuredCount+" configured/not yet tested · "+
   stale+" stale · "+offline+" offline · "+cooldown+" cooling down";
  el("model-badge").textContent=activeModel
   ?activeModel.provider+" · "+activeModel.model+" · "+statusLabel(activeModel.status)
   :"SELECT A MODEL";
  el("model-ready-label").textContent=configured.length
   ?configured.length+" model"+(configured.length===1?"":"s")+" configured"
   :"No model provider configured";
  el("model-ready-detail").textContent=
   "READY = successful request in the last 5 minutes. CONFIGURED · NOT YET TESTED = provider credentials and client are loaded, so the model is available for routing, but it has not completed a successful request yet. This does not mean the model is missing. NOT CONFIGURED = the API process has no credentials for that provider. STALE = last success was more than 5 minutes ago; current connectivity is unknown. OFFLINE = a recent request confirmed a connection failure. COOLDOWN = temporarily unavailable or quota-limited. Startup does not make billable probe requests.";
  const routeStatus=activeModel?.status==="ready"?"SELECTED MODEL VERIFIED":
   ready>0?"VERIFIED FALLBACK AVAILABLE":
   activeModel?.status==="stale"?"SELECTED MODEL STALE · FALLBACK UNVERIFIED":
   configuredCount>0?"CONFIGURED · NOT YET VERIFIED":
   stale>0?"STALE · CURRENT HEALTH UNKNOWN":"FALLBACKS DEGRADED";
  el("router-state").textContent=!configured.length?"AWAITING MODEL":routeStatus;
  el("router-state").className="status-tag "+(ready>0?"status-safe":"status-warn");
  const select=el("model-select");select.replaceChildren();
  configured.forEach(item=>{
   const option=document.createElement("option");
   option.value=JSON.stringify({provider:item.provider,model:item.model});
   option.textContent=item.provider+" · "+item.model+(item.active?" · SELECTED":"");
   if(item.active)option.selected=true;select.append(option);
  });
  providers.forEach(name=>{
   const matches=configured.filter(candidate=>
    candidate.provider.toLowerCase().includes(name.toLowerCase().split(" ")[0])
   );
   const item=matches[0];
   const card=document.createElement("article");
   card.className="model-card "+(!item||["offline","cooldown"].includes(item.status)?"model-off":item.status==="ready"?"model-ready":"model-unverified");
   const top=document.createElement("div");top.className="model-card-top";
   const heading=document.createElement("b");heading.textContent=name;
   const badge=document.createElement("span");badge.className="status-tag "+
    (item?.status==="ready"?"status-safe":
     ["offline","cooldown"].includes(item?.status)?"status-warn":"status-idle");
   badge.textContent=item?statusLabel(item.status):"NOT CONFIGURED";
   top.append(heading,badge);
   const detail=document.createElement("p");
   detail.textContent=matches.length
    ?matches.map(candidate=>candidate.model+" · "+statusLabel(candidate.status)).join("  |  ")
    :"No provider credentials loaded by the API";
   const stats=document.createElement("div");stats.className="model-stats";
   stats.textContent=matches.length
    ?matches.length+" model candidate(s) · "+matches.reduce((sum,candidate)=>sum+candidate.successes,0)+" successful · "+matches.reduce((sum,candidate)=>sum+candidate.failures,0)+" failed"+
     (item?.offline_seconds_remaining?" · offline check "+item.offline_seconds_remaining+"s remaining":"")+
     (matches.some(candidate=>candidate.active)?" · selected":"")
    :"Add provider credentials to the API environment, then restart SovereignOS.";
   card.append(top,detail,stats);list.append(card);
  });
  el("model-activate").disabled=!configured.length;
  updateCallSupport();await loadSpecialists();
  const warning=el("model-warnings");
  if(data.warnings?.length){warning.textContent=data.warnings.join(" ");warning.classList.remove("hidden");}
  else warning.classList.add("hidden");
  return data;
 }catch(error){notice("Could not read model health: "+error.message,"error");throw error;}
}
async function loadAgentCouncil(){
 const list=el("agent-council-roster");if(!list||!active)return;
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agents");
  list.replaceChildren();
  if(!data.agents?.length){
   const empty=document.createElement("small");empty.className="muted";
   empty.textContent="No saved agent identities yet. The first coordinated mission will establish the workspace Agent Council.";
   list.append(empty);return;
  }
  data.agents.forEach(agent=>{
   const item=document.createElement("article");item.className="specialist-option";
   const copy=document.createElement("span");const name=document.createElement("b");
   name.textContent=agent.name||"Unnamed agent";
   const detail=document.createElement("small");
   detail.textContent=[agent.role,agent.provider,agent.model].filter(Boolean).join(" · ");
   copy.append(name,detail);item.append(copy);list.append(item);
  });
 }catch(error){
  list.textContent="Saved Agent Council unavailable: "+error.message;
 }
}
async function loadSpecialists(){
 const list=el("specialist-list"),run=el("run-group-chat");if(!list||!run)return;
 try{
  const data=await api("/api/v1/models/specialists");list.replaceChildren();
  if(!data.specialists.length){const empty=document.createElement("p");empty.textContent="No configured model candidates yet. Add provider credentials in the local API environment and restart SovereignOS.";list.append(empty);run.disabled=true;return;}
  let saved=null;
  try{saved=JSON.parse(sessionStorage.getItem("so-collab-pending:"+active)||"null");}catch(error){}
  if(saved?.mission)el("group-mission").value=saved.mission;
  const healthRank={ready:0,configured:1,stale:2,cooldown:3,offline:4};
  const preferredSpecialists=[...data.specialists].sort((a,b)=>(healthRank[a.status]??5)-(healthRank[b.status]??5));
  const defaultSpecialistIds=preferredSpecialists.slice(0,Math.min(1,data.specialists.length)).map(item=>item.id);
  data.specialists.forEach((sp,index)=>{const label=document.createElement("label");label.className="specialist-option";const input=document.createElement("input");input.type="checkbox";input.value=sp.id;input.dataset.runtime=sp.runtime||"unknown";input.dataset.provider=sp.provider||"";input.dataset.model=sp.model||"";input.dataset.status=sp.status||"unknown";input.checked=saved?.selected?.length?saved.selected.includes(sp.id):defaultSpecialistIds.includes(sp.id);const copy=document.createElement("span");const name=document.createElement("b");name.textContent=sp.title;const detail=document.createElement("small");detail.textContent=sp.provider+" · "+sp.model+" · "+String(sp.runtime||"unknown").toUpperCase()+" · "+sp.status;copy.append(name,detail);label.append(input,copy);list.append(label);input.onchange=()=>{const checked=list.querySelectorAll("input:checked");if(checked.length>4){input.checked=false;notice("A group can include up to four Specialists.","warning");}run.disabled=list.querySelectorAll("input:checked").length<1;};});
  run.disabled=list.querySelectorAll("input:checked").length<1;
  if(saved?.mission)notice("An unfinished collaboration was restored. Select Run Specialists to reconnect to its saved run without creating a duplicate.");
 }catch(error){list.textContent="Specialist roster unavailable: "+error.message;run.disabled=true;}
}
async function requestOutcomeIntake(goal){
 if(!routerData?.providers?.length)throw Error("No configured model is available for outcome discovery.");
 const eligibleCloud=(routerData.providers||[]).filter(provider=>provider.runtime==="cloud");
 const eligibleLocal=(routerData.providers||[]).filter(provider=>provider.runtime==="local");
 const cloudRequired=eligibleCloud.length>0&&eligibleLocal.length===0;
 const approvalKey=active+"|agent-planner|"+eligibleCloud.map(provider=>provider.provider+"|"+provider.model).sort().join(";");
 if(cloudRequired&&cloudSessionApproval!==approvalKey){
  if(!await inAppConfirm({
   title:"External AI outcome interview",
   message:"Sovereign can ask the outcome questions using configured cloud models: "+eligibleCloud.map(provider=>provider.provider+" · "+provider.model).join(", ")+". Your mission and answers may be sent to these providers. Allow cloud processing for this workspace session?",
   confirmLabel:"Allow cloud outcome interview"
  }))throw Error("Cloud outcome interview was not approved. Choose a local model or explicitly allow cloud processing.");
  cloudSessionApproval=approvalKey;
 }
 const allowCloudProcessing=cloudRequired&&cloudSessionApproval===approvalKey;
 return api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent/plan",{
  method:"POST",
  body:JSON.stringify({goal,allow_cloud_processing:allowCloudProcessing,intake_only:true}),
  timeoutMs:90000
 });
}
function showCollaborationOutcomeQuestions(goal,questions){
 const host=el("collaboration-intake-questions");if(!host)return;
 host.replaceChildren();host.classList.remove("hidden");
 const heading=document.createElement("h3");heading.textContent="Let's define the outcome first";
 const intro=document.createElement("p");intro.textContent="Sovereign is clarifying the intended result and any essential constraints. No mission has been queued yet.";
 host.append(heading,intro);
 const fields=[];
 questions.forEach(question=>{
  const label=document.createElement("label");label.className="agent-intake-question";
  const title=document.createElement("span");title.textContent=question;
  const input=document.createElement("textarea");input.rows=2;input.maxLength=800;input.placeholder="Your answer…";
  label.append(title,input);host.append(label);fields.push(input);
 });
 const actions=document.createElement("div");actions.className="agent-intake-actions";
 const submit=document.createElement("button");submit.type="button";submit.className="primary";submit.textContent="Continue with my answers ↗";
 submit.onclick=()=>{
  const answers=fields.map((field,index)=>({question:questions[index],answer:field.value.trim()}));
  if(answers.some(item=>!item.answer)){notice("Please answer each essential outcome question before continuing.","error");return;}
  const additions=answers.map(item=>"Sovereign asked: "+item.question+"\nMy answer: "+item.answer).join("\n\n");
  el("group-mission").value=goal+"\n\nOutcome interview:\n"+additions;
  host.classList.add("hidden");runSpecialistGroup();
 };
 actions.append(submit);host.append(actions);
 host.scrollIntoView({behavior:"smooth",block:"nearest"});
}
async function runSpecialistGroup(){
 const mission=el("group-mission").value.trim();
 const selected=[...el("specialist-list").querySelectorAll("input:checked")].map(x=>x.value);
const el=id=>document.getElementById(id);
function inAppConfirm({title="Approval required",message,confirmLabel="Continue"}){
 return new Promise(resolve=>{
  const overlay=document.createElement("div");overlay.className="so-approval-overlay";overlay.setAttribute("role","presentation");
  const panel=document.createElement("section");panel.className="so-approval-dialog";panel.setAttribute("role","dialog");panel.setAttribute("aria-modal","true");panel.setAttribute("aria-labelledby","so-approval-title");
  const heading=document.createElement("h3");heading.id="so-approval-title";heading.textContent=title;
  const copy=document.createElement("p");copy.textContent=message;
  const actions=document.createElement("div");actions.className="so-approval-actions";
  const cancel=document.createElement("button");cancel.type="button";cancel.textContent="Cancel";
  const approve=document.createElement("button");approve.type="button";approve.className="primary";approve.textContent=confirmLabel;
  actions.append(cancel,approve);panel.append(heading,copy,actions);overlay.append(panel);document.body.append(overlay);
  const finish=value=>{overlay.remove();document.removeEventListener("keydown",onKey);resolve(value);};
  const onKey=event=>{if(event.key==="Escape")finish(false);};
  cancel.onclick=()=>finish(false);approve.onclick=()=>finish(true);overlay.addEventListener("click",event=>{if(event.target===overlay)finish(false);});
  document.addEventListener("keydown",onKey);approve.focus();
 });
}
function fitMessageComposer(){
 const field=el("message");if(!field)return;
 field.style.setProperty("height","auto","important");field.style.setProperty("height",Math.min(120,Math.max(40,field.scrollHeight))+"px","important");
}
let base="",token="",workspaces=[],active="",intelligenceConversation=null,callConversation=null,collaborationConversation=null,routerData=null,callActive=false,voiceBusy=false,apiConnected=false,listenTimer=null,voiceWaitTimer=null,callSession=0,pendingImages=[],cloudSessionApproval="",voiceCapabilities=null;
let requestedWorkspaceFile=null,launchRequestedWorkspaceFile=false;
let micStream=null,micRecorder=null,micAudioContext=null,micAnalyser=null,micFrame=null,micChunks=[],micDiscard=false,micFinalizing=false,micSpeechStartedAt=0,micLastVoiceAt=0,micNoiseFloor=0.003,micCalibrationStartedAt=0,micAboveCount=0,voiceTranscriptionController=null;
const prefs={sound:true,noticeSeconds:10,voiceRate:1.14,voiceLanguage:"en-ZA",voiceName:""};
try{Object.assign(prefs,JSON.parse(localStorage.getItem("sovereign-ui-preferences")||"{}"));}catch(e){}
if([0.96,1.08].includes(Number(prefs.voiceRate)))prefs.voiceRate=1.14;
function savePrefs(){localStorage.setItem("sovereign-ui-preferences",JSON.stringify(prefs));}
function conversationStorageKey(environment,workspaceId=active){return "so-conversation:"+environment+":"+workspaceId;}
function restoreConversationContexts(){
 if(!active)return;
 try{
  intelligenceConversation=localStorage.getItem(conversationStorageKey("intelligence"))||null;
  callConversation=localStorage.getItem(conversationStorageKey("call"))||null;
  collaborationConversation=localStorage.getItem(conversationStorageKey("collaboration"))||null;
 }catch(error){intelligenceConversation=null;callConversation=null;collaborationConversation=null;}
}
function persistConversationContext(environment,id){
 if(!active)return;
 try{
  const key=conversationStorageKey(environment);
  if(id)localStorage.setItem(key,id);else localStorage.removeItem(key);
 }catch(error){/* Conversation remains available in the active API session. */}
}
let audioContext=null;

let activeAudio=null,activeAudioUrl=null,voiceRequestController=null,activeUtterance=null,lastSpokenText="",voiceStreamController=null,activeLiveSpeechStop=null,bargeInMonitoring=false,bargeInTriggered=false;

let liveRecognition=null,liveInterimText="",liveFinalText="",liveSubmitTimer=null,liveRecognitionRestartTimer=null,liveFinalizing=false,voiceCloudConsentSession=0,voiceModelCloudConsentSession=0;

function stopStreamingRecognition(){
 if(liveSubmitTimer){clearTimeout(liveSubmitTimer);liveSubmitTimer=null;}
 if(liveRecognitionRestartTimer){clearTimeout(liveRecognitionRestartTimer);liveRecognitionRestartTimer=null;}
 const recognition=liveRecognition;
 liveRecognition=null;
 liveInterimText="";
 liveFinalText="";
 if(recognition){
  recognition.onresult=null;
  recognition.onerror=null;
  recognition.onend=null;
  recognition.onstart=null;
  try{recognition.stop();}catch(error){}
 }
}

function stopVoicePlayback(){
    if(activeLiveSpeechStop)activeLiveSpeechStop();
    const controller=voiceRequestController;
    voiceRequestController=null;
    if(controller)controller.abort();

    if(activeUtterance){
        activeUtterance.onstart=null;
        activeUtterance.onend=null;
        activeUtterance.onerror=null;
        activeUtterance=null;
    }
    if(window.speechSynthesis)window.speechSynthesis.cancel();

    if(activeAudio){
        const audio=activeAudio;
        activeAudio=null;
        audio.onended=null;
        audio.onerror=null;
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
    }

    if(activeAudioUrl){
        URL.revokeObjectURL(activeAudioUrl);
        activeAudioUrl=null;
    }
}

function notificationSound(){if(!prefs.sound)return;try{const Ctx=window.AudioContext||window.webkitAudioContext;if(!Ctx)return;audioContext=audioContext||new Ctx();if(audioContext.state==="suspended")audioContext.resume();const now=audioContext.currentTime;[660,880].forEach((hz,i)=>{const osc=audioContext.createOscillator(),gain=audioContext.createGain();osc.type="sine";osc.frequency.value=hz;gain.gain.setValueAtTime(0.0001,now+i*.13);gain.gain.exponentialRampToValueAtTime(.075,now+i*.13+.025);gain.gain.exponentialRampToValueAtTime(.0001,now+i*.13+.18);osc.connect(gain);gain.connect(audioContext.destination);osc.start(now+i*.13);osc.stop(now+i*.13+.2);});}catch(e){/* audio is optional */}}
const providers=["Ollama","llama.cpp","LocalAI","vLLM","Groq","OpenRouter Free","Cloudflare Workers AI","Z.AI","SambaNova","NVIDIA NIM","Mistral API (paid opt-in)"];
const titles={briefing:["Morning Intelligence","Evidence-backed workspace activity, outcomes and next actions."],plugins:["Plugin ecosystem","Manage trusted capabilities and workspace-local permissions."],security:["Sovereign Security Centre","Identity, privileges, audit and workspace protection."],agent:["Agent Collaboration","Mission Control, Agent Council, durable tasks and verified progress."],files:["Workspace files","Find, preview and save documents created in this workspace."],"image-studio":["Workspace Image Studio","Preview, prepare and edit workspace media."],tools:["Local tools","Discover and connect trusted local capabilities."],overview:["Command centre","Your intelligence. Your devices. Your control."],chat:["Workspace intelligence","A private intelligence workspace."],call:["Call your agent","Talk naturally. Hear Sovereign respond."],models:["Model health","Know which intelligence is ready and why."],iot:["IoT operations","Observe connected systems safely."],approvals:["Approval centre","Your permission is required for consequential actions."],settings:["Settings","Configure your local intelligence connection."]};
function safeMissionError(value){
 return String(value||"").replace(/(authorization|bearer|token|api[_ -]?key|password|secret)\s*[:=]\s*[^\s,;]+/gi,"$1=[redacted]").replace(/sk-[A-Za-z0-9_-]{12,}/g,"[redacted]").slice(0,360);
}
function notice(msg,kind="info"){const stack=el("notification-stack");if(!stack)return;const card=document.createElement("article");card.className="toast toast-"+(kind==="error"?"error":kind==="warning"?"warning":"info");const icon=document.createElement("span");icon.className="toast-icon";icon.textContent=kind==="error"?"!":kind==="warning"?"△":"✦";const copy=document.createElement("div");copy.className="toast-copy";const title=document.createElement("b");title.textContent=kind==="error"?"Needs attention":kind==="warning"?"System notice":"SovereignOS";const body=document.createElement("p");body.textContent=msg;copy.append(title,body);const close=document.createElement("button");close.className="toast-close";close.type="button";close.setAttribute("aria-label","Dismiss notification");close.textContent="×";close.onclick=()=>card.remove();card.append(icon,copy,close);stack.append(card);notificationSound();const duration=Math.max(6,Number(prefs.noticeSeconds)||10)*1000;if(kind!=="error")window.setTimeout(()=>{card.classList.add("toast-leaving");window.setTimeout(()=>card.remove(),350);},duration);while(stack.children.length>5){const removable=[...stack.children].find(item=>!item.classList.contains("toast-error"));if(!removable)break;removable.remove();}}
function setBusy(button,busy,label){if(!button)return;button.disabled=busy;if(busy){button.dataset.label=button.textContent;button.textContent=label||"Working…";}else if(button.dataset.label){button.textContent=button.dataset.label;delete button.dataset.label;}}
async function api(path,options={}){if(!base||!token)throw Error("The local SovereignOS session has not been established. Restart the desktop launcher and reconnect.");const {timeoutMs=45000,...request}=options;const signal=request.signal||AbortSignal.timeout(timeoutMs);const r=await fetch(base.replace(/\/$/,"")+path,{...request,signal,headers:{"Content-Type":"application/json","Authorization":"Bearer "+token,...request.headers}});const d=await r.json().catch(()=>({detail:"Invalid response"}));if(!r.ok)throw Error(d.detail||("HTTP "+r.status));return d;}
function setCoreState(state){document.body.dataset.coreState=state;document.querySelectorAll(".orb-wrap,.chat-welcome,.call-shell").forEach(node=>{node.dataset.coreState=state;});const indicator=el("chat-state");if(indicator){const labels={idle:"CORE READY",thinking:"PROCESSING",speaking:"RESPONDING",listening:"LISTENING",error:"ATTENTION REQUIRED",connecting:"CONNECTING"};indicator.textContent=labels[state]||"CORE READY";indicator.dataset.state=state;}}
function briefingCard(target,title,body){
 const host=el(target);if(!host)return;
 const isSummary=target==="briefing-summary";
 if(isSummary){
  const card=document.createElement("article");card.className="briefing-stat-card";
  const heading=document.createElement("small");heading.textContent=title;
  const copy=document.createElement("strong");copy.textContent=body;
  card.append(heading,copy);host.append(card);return;
 }
 const card=document.createElement("details");card.className="briefing-story-card";
 const heading=document.createElement("summary");const label=document.createElement("strong");label.textContent=title;
 const hint=document.createElement("span");hint.textContent="OPEN";heading.append(label,hint);
 const copy=document.createElement("p");copy.textContent=body;
 card.append(heading,copy);host.append(card);
}
function renderRecoveryGuidance(card,recovery){
 if(!recovery||typeof recovery!=="object")return;
 const section=document.createElement("div");section.className="briefing-recovery";
 const title=document.createElement("strong");title.textContent="A practical way forward";
 const cause=document.createElement("p");cause.textContent=recovery.cause||"Review the saved evidence before taking action.";
 const list=document.createElement("ol");
 (Array.isArray(recovery.steps)?recovery.steps:[]).slice(0,5).forEach(step=>{const item=document.createElement("li");item.textContent=step;list.append(item);});
 section.append(title,cause,list);
 if(recovery.tip){const tip=document.createElement("p");tip.className="briefing-recovery-tip";tip.textContent="Sovereign tip · "+recovery.tip;section.append(tip);}
 const destinations={agent:"agent",security:"security",files:"files",approvals:"approvals",models:"settings",settings:"settings"};
 const destination=destinations[recovery.destination];
 if(destination){const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Open "+(recovery.destination_label||"relevant workspace");button.addEventListener("click",()=>view(destination));section.append(button);}
 card.append(section);
}
function renderBriefingCards(target,items,empty,format){
 const host=el(target);if(!host)return;
 host.replaceChildren();
 if(!items.length){const note=document.createElement("p");note.className="muted";note.textContent=empty;host.append(note);return;}
 items.forEach(item=>{
  const data=format(item);
  const card=document.createElement("details");card.className="briefing-story-card";
  const heading=document.createElement("summary"),label=document.createElement("strong"),hint=document.createElement("span");
  label.textContent=data.title||"Workspace item";hint.textContent="OPEN";heading.append(label,hint);
  const body=document.createElement("p");body.textContent=data.body||"";
  card.append(heading,body);renderRecoveryGuidance(card,data.recovery);host.append(card);
 });
}
function renderScheduledMissionCards(items){
 const host=el("briefing-schedules");if(!host)return;host.replaceChildren();
 if(!items.length){const note=document.createElement("p");note.className="muted";note.textContent="No scheduled missions in this workspace.";host.append(note);return;}
 items.forEach(item=>{
  const card=document.createElement("article");card.className="panel";
  const heading=document.createElement("h3");heading.textContent=item.title||"Scheduled mission";
  const copy=document.createElement("p");copy.textContent=
   (item.status||"unknown").replaceAll("_"," ").toUpperCase()+
   " · "+String(item.run_at_utc||"time unavailable")+
   " · "+String(item.timezone_name||"timezone unavailable");
  card.append(heading,copy);
  if(item.id){
   const inspect=document.createElement("button");inspect.type="button";inspect.className="secondary";
   inspect.textContent="Inspect schedule";inspect.dataset.scheduleInspectId=String(item.id);
   card.append(inspect);
  }
  if(item.status==="scheduled"){
   const button=document.createElement("button");button.type="button";button.className="secondary";
   button.textContent="Cancel schedule";button.dataset.scheduleId=String(item.id||"");
   button.disabled=!item.id;card.append(button);
  }
  host.append(card);
 });
}
async function inspectScheduledMissionTimeline(scheduleId,button){
 const panel=el("briefing-schedule-timeline");if(!panel||!active||!scheduleId)return;
 panel.classList.remove("hidden");panel.replaceChildren();
 const heading=document.createElement("h3");heading.textContent="Scheduled mission history";
 const loading=document.createElement("p");loading.className="muted";loading.textContent="Loading saved schedule events…";
 panel.append(heading,loading);setBusy(button,true,"Loading…");
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules/"+encodeURIComponent(scheduleId));
  const schedule=data.schedule||{},events=Array.isArray(data.events)?data.events:[];
  panel.replaceChildren();
  const title=document.createElement("h3");title.textContent=schedule.title||"Scheduled mission";
  const summary=document.createElement("p");summary.textContent=
   "Status: "+String(schedule.status||"unknown").replaceAll("_"," ")+
   " · Run at: "+String(schedule.run_at_utc||"time unavailable")+
   " · Timezone: "+String(schedule.timezone_name||"timezone unavailable");
  panel.append(title,summary);
  if(mission.last_error){
   const failure=document.createElement("p");failure.className="muted";
   failure.textContent="Saved failure detail: "+safeMissionError(mission.last_error)+" · Next: correct this cause, then retry or resume the saved mission.";
   panel.append(failure);
  }
  if(!events.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No schedule events have been recorded.";panel.append(empty);}
  else{
   const list=document.createElement("ol");list.className="mission-timeline";
   events.slice(-100).reverse().forEach(event=>{
    const item=document.createElement("li");
    const name=document.createElement("strong");name.textContent=String(event.event_type||"event").replaceAll("_"," ");
    const meta=document.createElement("p");meta.textContent=String(event.created_at||"time unavailable");
    item.append(name,meta);list.append(item);
   });
   panel.append(list);
  }
 }catch(error){
  panel.replaceChildren();const message=document.createElement("p");message.textContent="Schedule history unavailable: "+error.message;panel.append(message);
 }finally{setBusy(button,false);}
}
async function cancelMissionSchedule(scheduleId,button){
 if(!active||!scheduleId)return;
 if(!await inAppConfirm({title:"Cancel scheduled mission?",message:"This cancels the pending schedule in the active workspace. It cannot cancel a mission that has already entered the queue.",confirmLabel:"Cancel schedule"}))return;
 setBusy(button,true,"Cancelling…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules/"+encodeURIComponent(scheduleId)+"/cancel",{method:"POST",body:JSON.stringify({})});
  notice("Scheduled mission cancelled.");
  await loadWorkspaceBriefing();
 }catch(error){notice("Schedule could not be cancelled: "+error.message,"error");}
 finally{setBusy(button,false);}
}
el("briefing-schedules")?.addEventListener("click",event=>{
 const inspect=event.target.closest("button[data-schedule-inspect-id]");
 if(inspect){inspectScheduledMissionTimeline(inspect.dataset.scheduleInspectId,inspect);return;}
 const button=event.target.closest("button[data-schedule-id]");if(!button)return;
 cancelMissionSchedule(button.dataset.scheduleId,button);
});
function renderMissionCards(items){
 const host=el("briefing-missions");if(!host)return;host.replaceChildren();
 if(!items.length){const note=document.createElement("p");note.className="muted";note.textContent="No saved missions in this workspace.";host.append(note);return;}
 items.forEach(item=>{
  const card=document.createElement("article");card.className="panel";
  const heading=document.createElement("h3");heading.textContent=item.title||"Untitled mission";
  const copy=document.createElement("p");copy.textContent=(item.status||"unknown").replaceAll("_"," ").toUpperCase()+" · "+(item.has_error?"Failure recorded ("+(item.failure_category||"unclassified")+")":"No saved error")+" · "+(item.updated_at||"time unavailable");
  card.append(heading,copy);
  if(item.next_action){
   const recovery=document.createElement("details");recovery.className="briefing-story-card";
   const summary=document.createElement("summary"),label=document.createElement("strong"),hint=document.createElement("span");
   label.textContent="How to recover";hint.textContent="OPEN";summary.append(label,hint);recovery.append(summary);
   renderRecoveryGuidance(recovery,item.next_action);card.append(recovery);
  }

  const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Inspect timeline";
  button.dataset.missionId=String(item.id||"");button.disabled=!item.id;
  card.append(button);host.append(card);
 });
}
async function inspectMissionTimeline(missionId,button){
 const panel=el("briefing-mission-timeline");if(!panel||!active||!missionId)return;
 panel.classList.remove("hidden");panel.replaceChildren();
 const heading=document.createElement("h3");heading.textContent="Mission timeline";
 const loading=document.createElement("p");loading.className="muted";loading.textContent="Loading saved mission events…";
 panel.append(heading,loading);setBusy(button,true,"Loading…");
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/missions/"+encodeURIComponent(missionId));
  const mission=data.mission||{},events=Array.isArray(data.events)?data.events:[];
  panel.replaceChildren();
  const title=document.createElement("h3");title.textContent=mission.title||"Mission";
  const summary=document.createElement("p");summary.textContent=
   "Status: "+String(mission.status||"unknown").replaceAll("_"," ")+
   " · Attempts: "+String(mission.attempts??"not recorded")+"/"+String(mission.max_attempts??"not recorded")+
   " · Updated: "+String(mission.updated_at||"time unavailable");
  panel.append(title,summary);
  if(!events.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No lifecycle events have been recorded.";panel.append(empty);}
  else{
   const list=document.createElement("ol");list.className="mission-timeline";
   events.slice(-100).reverse().forEach(event=>{
    const item=document.createElement("li");
    const name=document.createElement("strong");name.textContent=String(event.event_type||"event").replaceAll("_"," ");
    const meta=document.createElement("p");meta.textContent=
     String(event.created_at||"time unavailable")+
     (event.worker_id?" · Worker "+String(event.worker_id).slice(0,80):"");
    item.append(name,meta);list.append(item);
   });
   panel.append(list);
  }
 }catch(error){
  panel.replaceChildren();const message=document.createElement("p");message.textContent="Mission timeline unavailable: "+error.message;panel.append(message);
 }finally{setBusy(button,false);}
}
el("briefing-missions")?.addEventListener("click",event=>{
 const button=event.target.closest("button[data-mission-id]");if(!button)return;
 inspectMissionTimeline(button.dataset.missionId,button);
});
function setAgentTab(name){
 const allowed=["plan","council"],selected=allowed.includes(name)?name:"plan";
 document.querySelectorAll("[data-agent-tab]").forEach(button=>{const activeTab=button.dataset.agentTab===selected;button.classList.toggle("active",activeTab);button.setAttribute("aria-selected",String(activeTab));button.tabIndex=activeTab?0:-1;});
 document.querySelectorAll("[data-agent-panel]").forEach(panel=>panel.classList.toggle("hidden",panel.dataset.agentPanel!==selected));
}
el("view-agent")?.addEventListener("click",event=>{const button=event.target.closest("[data-agent-tab]");if(button)setAgentTab(button.dataset.agentTab);});
el("view-agent")?.addEventListener("keydown",event=>{if(!event.target.matches("[data-agent-tab]"))return;const tabs=[...document.querySelectorAll("[data-agent-tab]")],index=tabs.indexOf(event.target);if(event.key==="ArrowRight"||event.key==="ArrowLeft"){event.preventDefault();const next=tabs[(index+(event.key==="ArrowRight"?1:-1)+tabs.length)%tabs.length];next.focus();next.click();}});
function paintAgentAvatar(avatar,name,role,id,speaker="agent"){
 if(!avatar)return;
 const kind=speaker==="user"?"user":speaker==="leader"?"leader":"agent";
 avatar.className="agent-chat-avatar agent-chat-avatar--"+kind;
 const label=String(name||"Agent").trim();
 avatar.textContent=kind==="user"?"YOU":kind==="leader"?"SL":label.split(/\s+/).filter(Boolean).slice(0,2).map(part=>part[0]).join("").toUpperCase()||"AI";
 const roleText=String(role||"specialist").toLowerCase();
 const roleCode=roleText.includes("strateg")?"STR":roleText.includes("research")?"RES":roleText.includes("engineer")?"ENG":roleText.includes("creative")?"CRE":kind==="leader"?"LEAD":kind==="user"?"USER":"AGT";
 avatar.dataset.role=roleCode;
 let hash=0;for(const char of String(id||label))hash=(hash*31+char.charCodeAt(0))>>>0;
 avatar.style.setProperty("--agent-hue",String(kind==="leader"?38:kind==="user"?190:hash%360));
 avatar.setAttribute("aria-label",label+" · "+(role||kind));
}
function setBriefingTab(name){
 const allowed=["overview","attention","approvals","schedule","missions","activity"];
 const selected=allowed.includes(name)?name:"overview";
 document.querySelectorAll("[data-briefing-tab]").forEach(button=>{
  const activeTab=button.dataset.briefingTab===selected;
  button.classList.toggle("active",activeTab);button.setAttribute("aria-selected",String(activeTab));button.tabIndex=activeTab?0:-1;
 });
 document.querySelectorAll("[data-briefing-panel]").forEach(panel=>panel.classList.toggle("hidden",panel.dataset.briefingPanel!==selected));
}
el("view-briefing")?.addEventListener("click",event=>{
 const button=event.target.closest("[data-briefing-tab]");if(button)setBriefingTab(button.dataset.briefingTab);
});
el("view-briefing")?.addEventListener("keydown",event=>{
 if(!event.target.matches("[data-briefing-tab]"))return;
 const tabs=[...document.querySelectorAll("[data-briefing-tab]")],index=tabs.indexOf(event.target);
 if(event.key==="ArrowRight"||event.key==="ArrowLeft"){event.preventDefault();const next=tabs[(index+(event.key==="ArrowRight"?1:-1)+tabs.length)%tabs.length];next.focus();next.click();}
});
function renderMorningHero(report){
 const host=el("briefing-hero");if(!host)return;
 const summary=report.summary||{},attention=report.attention||[],approvals=report.pending_approvals||[],missions=report.recent_missions||[];
 const failed=Number(summary.failed_checks||0),pending=Number(summary.pending_approvals||0),blocked=attention.length;
 const hour=new Date().getHours(),greeting=hour<11?"Good morning":hour<17?"Good afternoon":"Good evening";
 const headline=failed>0?"A result needs a closer look.":pending>0?"A decision is waiting on you.":blocked>0?"A few things need your attention.":Number(summary.missions_total||0)>0?"Your work is moving.":"A clear view of your workspace.";
 const lead=failed>0?failed+" verification check"+(failed===1?"":"s")+" recorded a failure. Review the evidence before moving on.":pending>0?pending+" approval"+(pending===1?" is":"s are")+" waiting. Your decision keeps consequential work under your control.":blocked>0?blocked+" active item"+(blocked===1?"":"s")+" need attention. Start with the highest-priority item below.":Number(summary.missions_total||0)>0?Number(summary.missions_total)+" saved mission"+(Number(summary.missions_total)===1?"":"s")+" in this workspace. Your latest progress is ready to review.":"No active blockers or pending approvals are recorded. Use the space to decide what deserves your focus next.";
 const priority=attention[0]?.title||approvals[0]?.title||missions[0]?.title||"No urgent item is recorded";
 const date=new Date().toLocaleDateString(undefined,{weekday:"long",day:"numeric",month:"long",year:"numeric"});
 host.replaceChildren();
 const copy=document.createElement("div");copy.className="briefing-hero-copy";
 const kicker=document.createElement("span");kicker.className="briefing-kicker";kicker.textContent=report.workspace_name||"YOUR WORKSPACE";
 const h=document.createElement("h2");h.textContent=greeting+". "+headline;
 const p=document.createElement("p");p.textContent=lead;
 const priorityLine=document.createElement("div");priorityLine.className="briefing-priority";
 const priorityLabel=document.createElement("small");priorityLabel.textContent="START HERE";
 const priorityTitle=document.createElement("strong");priorityTitle.textContent=priority;
 priorityLine.append(priorityLabel,priorityTitle);copy.append(kicker,h,p,priorityLine);
 const side=document.createElement("div");side.className="briefing-hero-side";
 const dateNode=document.createElement("span");dateNode.className="briefing-date";dateNode.textContent=date.toUpperCase();
 const mark=document.createElement("span");mark.className="briefing-hero-mark";mark.setAttribute("aria-hidden","true");mark.textContent="✦";
 const totals=document.createElement("div");totals.className="briefing-hero-totals";
 [[pending,"DECISIONS"],[blocked,"ATTENTION"],[Number(summary.missions_total||0),"MISSIONS"]].forEach(([value,label])=>{const cell=document.createElement("div");const n=document.createElement("b");n.textContent=String(value);const t=document.createElement("small");t.textContent=label;cell.append(n,t);totals.append(cell);});
 side.append(dateNode,mark,totals);host.append(copy,side);
}
async function loadWorkspaceBriefing(){
 const targets=["briefing-hero","briefing-summary","briefing-attention","briefing-approvals","briefing-missions","briefing-activity","briefing-schedules","briefing-schedule-timeline"];
 if(!active){targets.forEach(id=>{const host=el(id);if(host)host.textContent="Select a workspace to load its briefing.";});return;}
 const button=el("refresh-briefing");setBusy(button,true,"Refreshing…");
 try{
  const [report,scheduleReport]=await Promise.all([api("/api/v1/workspaces/"+encodeURIComponent(active)+"/briefing?limit=8"),api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules?limit=20")]);
  renderScheduledMissionCards(scheduleReport.schedules||[]);
  renderMorningHero(report);
  const summary=report.summary||{},summaryHost=el("briefing-summary");
  summaryHost.replaceChildren();
  const metrics=[
   ["Missions",summary.missions_total||0],
   ["Tasks",summary.tasks_total||0],
   ["Pending approvals",summary.pending_approvals||0],
   ["Checks passed",summary.verified_checks||0],
   ["Checks failed",summary.failed_checks||0]
  ];
  metrics.forEach(([label,value])=>briefingCard("briefing-summary",label,String(value)));
  const statusLine=Object.entries(summary.missions_by_status||{}).map(([key,value])=>key.replaceAll("_"," ")+": "+value).join(" · ");
  if(statusLine)briefingCard("briefing-summary","Mission status",statusLine);
  renderBriefingCards("briefing-attention",report.attention||[],"No blocked, failed or approval-waiting tasks.",item=>({
   title:item.title||"Untitled task",
   body:(item.status||"unknown").replaceAll("_"," ").toUpperCase()+" · Updated "+(item.updated_at||"time unavailable"),
   recovery:item.recovery
  }));
  renderBriefingCards("briefing-approvals",report.pending_approvals||[],"No pending approvals.",item=>({
   title:item.title||"Approval required",
   body:(item.type||"approval").replaceAll("_"," ")+" · "+(item.risk_level||"risk unspecified")+" · Expires "+(item.expires_at||"not supplied"),
   recovery:{cause:"This action is paused until you review it.",steps:["Read the exact requested action and its scope.","Check the risk level and workspace permissions.","Approve or reject it in the Approval Centre."],destination:"approvals",destination_label:"Approval Centre",tip:"Approval records your decision; execution still passes through the trusted worker and permission checks."}
  }));
  renderMissionCards(report.recent_missions||[]);
  const timeline=el("briefing-mission-timeline");timeline.classList.add("hidden");timeline.replaceChildren();
  renderBriefingCards("briefing-activity",report.recent_activity||[],"No recent task or mission events.",item=>({
   title:(item.event_type||"activity").replaceAll("_"," "),
   body:(item.source||"record")+" · "+(item.status||"status not applicable")+" · "+(item.created_at||"time unavailable")
  }));
 }catch(error){notice("Morning Intelligence could not be refreshed: "+error.message,"error");}
 finally{setBusy(button,false);}
}
el("refresh-briefing")?.addEventListener("click",loadWorkspaceBriefing);
let selectedWorkspaceFile=null,workspaceImagePreviewUrl=null,workspaceVideoPreviewUrl=null;
function clearWorkspaceImagePreview(){
 if(workspaceImagePreviewUrl){URL.revokeObjectURL(workspaceImagePreviewUrl);workspaceImagePreviewUrl=null;}
 if(workspaceVideoPreviewUrl){URL.revokeObjectURL(workspaceVideoPreviewUrl);workspaceVideoPreviewUrl=null;}
 const image=el("workspace-image-file-preview"),video=el("workspace-video-file-preview");
 if(image){image.hidden=true;image.removeAttribute("src");}
 if(video){video.pause();video.hidden=true;video.removeAttribute("src");video.load();}
 const dialog=el("workspace-media-dialog");if(dialog?.open)dialog.close();
}
async function loadWorkspaceFiles(focusPath=null,launchNative=false){
 const host=el("workspace-files-list"),count=el("workspace-file-count");
 clearWorkspaceImagePreview();
 if(!host)return;
 host.replaceChildren();
 selectedWorkspaceFile=null;
 const download=el("download-workspace-file");if(download)download.disabled=true;
 el("open-workspace-file-libreoffice").disabled=true;el("open-workspace-file-paint").disabled=true;
 el("workspace-file-title").textContent="File preview";
 el("workspace-file-meta").textContent="Choose a text document to preview it here.";
 el("workspace-file-preview").textContent="Workspace files are private to the selected workspace.";
 if(!active){host.textContent="Select a workspace to browse its files.";return;}
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/files");
  const files=Array.isArray(data.files)?data.files:[];
  count.textContent=files.length+" FILE"+(files.length===1?"":"S");
  if(!files.length){host.innerHTML="";const empty=document.createElement("p");empty.className="muted";empty.textContent="No saved workspace files yet. Completed missions can place their deliverables here.";host.append(empty);return;}
  files.forEach(path=>{
   const button=document.createElement("button");button.type="button";button.className="workspace-file-entry";
   button.textContent=path;button.title="Open "+path;button.dataset.path=path;
   button.onclick=()=>openWorkspaceFile(path,button);
   host.append(button);
  });
  if(focusPath){
   const target=[...host.querySelectorAll(".workspace-file-entry")].find(item=>item.dataset.path===focusPath);
   if(target){await openWorkspaceFile(focusPath,target);if(launchNative&&/\.(?:odt|docx|xlsx|pptx)$/i.test(focusPath))el("open-workspace-file-libreoffice").click();else if(launchNative&&/\.(?:bmp|png|jpe?g)$/i.test(focusPath))el("open-workspace-file-paint").click();}else{const missing=document.createElement("p");missing.className="muted";missing.textContent="The requested mission output was not found in this workspace: "+focusPath+". No other file was opened.";host.prepend(missing);}
  }
 }catch(error){
  const message=document.createElement("p");message.className="muted";message.textContent="Workspace files unavailable: "+error.message;host.append(message);
 }
}
function openWorkspaceMediaDialog(path,kind,sourceUrl){
 const dialog=el("workspace-media-dialog"),stage=el("workspace-media-stage");
 if(!dialog||!stage||!sourceUrl)return;
 stage.replaceChildren();
 const media=kind==="video"?document.createElement("video"):document.createElement("img");
 media.className="workspace-media-full";
 media.src=sourceUrl;
 if(kind==="video"){media.controls=true;media.autoplay=true;media.playsInline=true;}
 else{media.alt=path;media.addEventListener("dblclick",()=>{}, {once:true});}
 stage.append(media);
 el("workspace-media-title").textContent=path;
 el("workspace-media-meta").textContent=(kind==="video"?"Video":"Image")+" · private to "+(workspaces.find(item=>item.id===active)?.name||"the active workspace");
 el("workspace-media-action-status").textContent="Original file remains unchanged.";
 el("workspace-media-edit").hidden=kind!=="image"||! /\.(?:png|jpe?g|bmp)$/i.test(path);
 el("workspace-media-edit").textContent="Open in Image Studio";
 el("workspace-media-prompt").value="";
 dialog.showModal();
}
async function openWorkspaceFile(path,button){
 const preview=el("workspace-file-preview"),title=el("workspace-file-title"),meta=el("workspace-file-meta"),imagePreview=el("workspace-image-file-preview"),videoPreview=el("workspace-video-file-preview");
 clearWorkspaceImagePreview();preview.hidden=false;
 document.querySelectorAll(".workspace-file-entry").forEach(item=>item.classList.toggle("active",item===button));
 const isImage=/\.(?:png|jpe?g|bmp|gif|webp|tiff?)$/i.test(path);
 const isVideo=/\.(?:mp4|webm|ogg|ogv|mov|m4v)$/i.test(path);
 if(isImage||isVideo){
  title.textContent=path;meta.textContent=(isImage?"Image":"Video")+" · private to the active workspace.";
  preview.hidden=true;preview.textContent="";
  selectedWorkspaceFile={path,binary:true,mediaType:isVideo?"video":"image"};
  el("download-workspace-file").disabled=true;
  el("open-workspace-file-libreoffice").disabled=true;
  el("open-workspace-file-paint").disabled=!isImage;
  try{
   const encoded=path.split("/").map(encodeURIComponent).join("/");
   const response=await fetch(base.replace(/\/$/,"")+"/api/v1/workspaces/"+encodeURIComponent(active)+"/media/"+encoded,{
    headers:{"Authorization":"Bearer "+token},signal:AbortSignal.timeout(60000)
   });
   if(!response.ok)throw Error("Media preview unavailable (HTTP "+response.status+").");
   const blob=await response.blob();
   if(isImage&&!blob.type.startsWith("image/"))throw Error("The server did not return an image.");
   if(isVideo&&!blob.type.startsWith("video/")&&!["application/ogg"].includes(blob.type))throw Error("The server did not return a supported video.");
   const url=URL.createObjectURL(blob);
   if(isImage){
    workspaceImagePreviewUrl=url;imagePreview.src=url;imagePreview.hidden=false;
    imagePreview.ondblclick=()=>openWorkspaceMediaDialog(path,"image",workspaceImagePreviewUrl);
    meta.textContent=blob.size+" bytes · double-click to open full-screen";
   }else{
    workspaceVideoPreviewUrl=url;videoPreview.src=url;videoPreview.hidden=false;videoPreview.load();
    videoPreview.ondblclick=()=>openWorkspaceMediaDialog(path,"video",workspaceVideoPreviewUrl);
    meta.textContent=blob.size+" bytes · double-click for full-screen playback";
   }
   button.ondblclick=()=>openWorkspaceMediaDialog(path,isVideo?"video":"image",isVideo?workspaceVideoPreviewUrl:workspaceImagePreviewUrl);
  }catch(error){preview.hidden=false;preview.textContent=error.message;meta.textContent="Media preview unavailable";}
  return;
 }
 el("workspace-video-file-preview").hidden=true;
 if(/\.(?:odt|docx|xlsx|pptx)$/i.test(path)){
  title.textContent=path;meta.textContent="Office document · created or saved inside this workspace.";
  preview.textContent="This document is saved in the active workspace. Open it in LibreOffice to read, edit or export it.";
  selectedWorkspaceFile={path,binary:true};el("download-workspace-file").disabled=true;
  el("open-workspace-file-libreoffice").disabled=false;el("open-workspace-file-paint").disabled=true;return;
 }
 el("open-workspace-file-libreoffice").disabled=true;el("open-workspace-file-paint").disabled=true;
 try{
  const encoded=path.split("/").map(encodeURIComponent).join("/");
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/files/"+encoded);
  const file=data.file;
  selectedWorkspaceFile={path,content:file.content};
  title.textContent=path;meta.textContent=file.bytes+" bytes · SHA-256 "+file.sha256;
  preview.textContent=file.content;
  el("download-workspace-file").disabled=false;
 }catch(error){
  selectedWorkspaceFile=null;el("download-workspace-file").disabled=true;
  title.textContent=path;meta.textContent="Preview unavailable";preview.textContent=error.message;
 }
}
el("workspace-media-close")?.addEventListener("click",()=>el("workspace-media-dialog")?.close());
el("workspace-media-dialog")?.addEventListener("click",event=>{if(event.target===el("workspace-media-dialog"))el("workspace-media-dialog").close();});
el("workspace-media-edit")?.addEventListener("click",async()=>{
 const path=selectedWorkspaceFile?.path;if(!path||selectedWorkspaceFile.mediaType!=="image")return;
 el("workspace-media-dialog")?.close();workspaceImageWorkspace=active;workspaceImageMeta={path};
 view("image-studio");
 await refreshSavedWorkspaceImages();
 const select=el("workspace-image-existing");if(select)select.value=path;
 await refreshWorkspaceImageEditors();
});
el("workspace-media-ask")?.addEventListener("click",async()=>{
 const prompt=el("workspace-media-prompt")?.value.trim()||"Please inspect this workspace media.";
 const path=selectedWorkspaceFile?.path||el("workspace-media-title")?.textContent||"";
 const image=el("workspace-media-stage")?.querySelector("img");
 let message=prompt+"\nWorkspace file: "+path;
 if(image){
  const canvas=document.createElement("canvas"),scale=Math.min(1,1600/Math.max(image.naturalWidth,image.naturalHeight));
  canvas.width=Math.max(1,Math.round(image.naturalWidth*scale));canvas.height=Math.max(1,Math.round(image.naturalHeight*scale));
  canvas.getContext("2d").drawImage(image,0,0,canvas.width,canvas.height);
  let quality=.82,blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",quality));
  while(blob&&blob.size>4*1024*1024&&quality>.48){quality-=.1;blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",quality));}
  if(blob&&blob.size<=4*1024*1024){
   const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=reject;reader.readAsDataURL(blob);});
   if(pendingImages.length<4)pendingImages.push(data);
   else notice("The chat already has four image attachments. Remove one before adding this image.","warning");
  }else notice("The image could not be prepared within the 4 MB chat attachment limit. You can still edit it in Image Studio.","warning");
 }else if(selectedWorkspaceFile?.mediaType==="video"){
  message+="\nNote: the video remains local and is not attached to this chat request.";
 }
 view("chat");el("message").value=message;renderAttachmentPreview();el("message").focus();el("workspace-media-dialog")?.close();
});
el("refresh-workspace-files")?.addEventListener("click",loadWorkspaceFiles);
el("upload-workspace-media")?.addEventListener("click",()=>el("workspace-media-upload-input")?.click());
el("workspace-media-upload-input")?.addEventListener("change",async event=>{
 const file=event.target.files?.[0];event.target.value="";
 if(!file)return;
 if(!active||!apiConnected){notice("Connect the API and select a workspace first.","warning");return;}
 const isImage=file.type.startsWith("image/")||/\.(?:png|jpe?g|bmp|gif|webp|tiff?|avif|heic|heif|ico|ppm|pgm|pbm)$/i.test(file.name),isVideo=file.type.startsWith("video/")||/\.(?:mp4|webm|ogg|ogv|mov|m4v)$/i.test(file.name);
 if(!isImage&&!isVideo){notice("Choose an image or supported video file.","warning");return;}
 const limit=isImage?25:100;
 if(file.size<1||file.size>limit*1024*1024){notice("The selected "+(isImage?"image":"video")+" exceeds the "+limit+" MB limit.","warning");return;}
 const workspaceAtStart=active,button=el("upload-workspace-media");
 setBusy(button,true,"Uploading…");
 try{
  const route=isImage?"/images":"/media";
  const response=await fetch(base.replace(/\/$/,"")+"/api/v1/workspaces/"+encodeURIComponent(workspaceAtStart)+route,{
   method:"POST",headers:{"Authorization":"Bearer "+token,"Content-Type":file.type||"application/octet-stream","X-File-Name":file.name},
   body:file,signal:AbortSignal.timeout(120000)
  });
  const result=await response.json().catch(()=>({detail:"Invalid upload response"}));
  if(!response.ok)throw Error(result.detail||("HTTP "+response.status));
  if(active!==workspaceAtStart)throw Error("Workspace changed during upload. The file was saved only to its original workspace.");
  notice(isImage?"Image converted to PNG and saved in this workspace.":"Video saved in this workspace.");
  await loadWorkspaceFiles(result.path);
 }catch(error){notice("Workspace media upload failed: "+error.message,"error");}
 finally{setBusy(button,false);}
});
el("download-workspace-file")?.addEventListener("click",()=>{
 if(!selectedWorkspaceFile)return;
 const blob=new Blob([selectedWorkspaceFile.content],{type:"text/plain;charset=utf-8"});
 const url=URL.createObjectURL(blob),link=document.createElement("a");
 link.href=url;link.download=selectedWorkspaceFile.path.split("/").pop();
 document.body.append(link);link.click();link.remove();URL.revokeObjectURL(url);
});
el("open-workspace-file-libreoffice")?.addEventListener("click",async()=>{
 if(!selectedWorkspaceFile||! /\.(?:odt|docx|xlsx|pptx)$/i.test(selectedWorkspaceFile.path))return;
 const button=el("open-workspace-file-libreoffice");setBusy(button,true,"Requesting approval…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/sovereign.documents/request-approval",{
   method:"POST",body:JSON.stringify({capability_id:"documents.open_workspace_odt",payload:{path:selectedWorkspaceFile.path}})
  });
  notice(result.note||"Document opening request submitted for your approval.");
  view("approvals");await approvals();
 }catch(error){notice("Document approval request failed: "+error.message+". Install and enable Sovereign Documents and grant its document-opening permission in Plugins first.","error");}
 finally{setBusy(button,false);}
});
el("open-workspace-file-paint")?.addEventListener("click",async()=>{
 if(!selectedWorkspaceFile||!selectedWorkspaceFile.binary||!/\.(?:bmp|png|jpe?g)$/i.test(selectedWorkspaceFile.path))return;
 const button=el("open-workspace-file-paint");setBusy(button,true,"Requesting approval…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/sovereign.paint/request-approval",{
   method:"POST",body:JSON.stringify({capability_id:"paint.open_workspace_image",payload:{path:selectedWorkspaceFile.path}})
  });
  notice(result.note||"Paint editing request submitted for your approval.");
  view("approvals");await approvals();
 }catch(error){notice("Paint approval request failed: "+error.message+". Install and enable Sovereign Paint and grant its image-editing permission in Plugins first.","error");}
 finally{setBusy(button,false);}
});
async function loadLocalToolRequests(){
 const host=el("local-tool-requests");if(!host)return;
 host.replaceChildren();
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/local-tool-requests");
  const requests=data.requests||[];
  if(!requests.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No integration requests for this workspace yet.";host.append(empty);return;}
  requests.forEach(request=>{
   const card=document.createElement("article");card.className="panel";
   const heading=document.createElement("h3");heading.textContent=request.candidate_name;
   const status=document.createElement("span");status.className="status-tag status-idle";status.textContent=request.status.replaceAll("_"," ").toUpperCase();
   const workflow=document.createElement("p");workflow.textContent=request.requested_workflow;
   const meta=document.createElement("small");meta.className="muted";meta.textContent="Request "+request.id+" · "+new Date(request.created_at).toLocaleString();
   const note=document.createElement("small");note.className="muted";note.textContent="No adapter execution or workspace permission is enabled by this request.";
   card.append(heading,status,workflow,meta,note);host.append(card);
  });
 }catch(error){const note=document.createElement("p");note.className="muted";note.textContent="Integration requests unavailable: "+error.message;host.append(note);}
}
async function loadMailboxConnections(){
 const host=el("mailbox-connection-list"),enable=el("enable-mailbox-agent-access");
 if(!host||!active)return;
 host.replaceChildren();
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/status");
  const connections=result.connections||[];
  let connected=false;
  connections.forEach(item=>{
   connected=connected||!!item.connected;
   const card=document.createElement("article");card.className="mailbox-identity";
   const icon=document.createElement("span");icon.className="mailbox-provider-icon";icon.textContent=item.provider==="gmail"?"G":"M";
   const details=document.createElement("div");details.className="mailbox-identity-details";
   const title=document.createElement("b");title.textContent=item.provider==="gmail"?"Google Gmail":"Microsoft 365";
   const account=document.createElement("small");account.textContent=item.connected?(item.account_email||"Authenticated account"):"Not connected";
   const state=document.createElement("span");state.className="status-tag "+(item.connected?"status-safe":"status-idle");state.textContent=item.connected?"AUTHENTICATED":item.vault_available===false?"VAULT UNAVAILABLE":"DISCONNECTED";
   details.append(title,account);
   card.append(icon,details,state);
   if(item.connected){
    const scopes=document.createElement("small");scopes.className="mailbox-scopes";scopes.textContent="Granted: "+(item.scope||[]).join(" · ");
    card.append(scopes);
    const disconnect=document.createElement("button");disconnect.type="button";disconnect.className="danger";disconnect.textContent="Disconnect";
    disconnect.addEventListener("click",()=>disconnectMailbox(item.provider));card.append(disconnect);
   }
   host.append(card);
  });
  if(!connections.length){const p=document.createElement("p");p.className="muted";p.textContent="No mailbox providers are available.";host.append(p);}
  if(enable){
   const granted=result.agent_access_enabled===true;
   enable.disabled=!connected&&!granted;
   enable.dataset.enabled=granted?"true":"false";
   enable.textContent=granted?"Pause agent access":"Enable read-only access";
   enable.classList.toggle("danger",granted);
   enable.classList.toggle("primary",!granted);
  }
 }catch(error){
  const p=document.createElement("p");p.className="muted";p.textContent="Mailbox connection status unavailable: "+error.message;host.append(p);
  if(enable){enable.disabled=true;enable.dataset.enabled="false";enable.textContent="Access status unavailable";}
 }
}
async function connectMailboxProvider(provider,buttonId){
 const popup=window.open("about:blank","_blank");
 const button=el(buttonId);setBusy(button,true,"Preparing secure sign-in…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/connect",{method:"POST",body:JSON.stringify({provider})});
  if(!popup){throw Error("Allow pop-ups for SovereignOS, then retry provider sign-in.");}
  popup.opener=null;popup.location.replace(result.authorization_url);
  notice("Complete the provider sign-in in the new window. Return here and refresh mailbox status when it finishes.");
 }catch(error){if(popup)popup.close();notice(error.message,"error");}
 finally{setBusy(button,false);}
}
async function enableMailboxAgentAccess(){
 const approved=await inAppConfirm({
  title:"Grant workspace agents inbox access?",
  message:"Agents in "+(workspaces.find(w=>w.id===active)?.name||"this workspace")+" will be able to search the connected inbox and read selected message bodies. They will not be able to send, forward, delete, move messages, download attachments or change mailbox rules. Email content is treated as untrusted data. Message bodies read by agents are retained in this workspace's mission execution receipts/history for recovery; security audit events exclude message content.",
  confirmLabel:"Grant read-only inbox access"
 });
 if(!approved)return;
 const button=el("enable-mailbox-agent-access");setBusy(button,true,"Applying least-privilege grants…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/enable-agent-access",{method:"POST",body:JSON.stringify({confirmed:true})});
  notice("Read-only inbox access is enabled for this workspace. The permission changes are recorded in the audit trail.");
  await loadMailboxConnections();await loadSecurityOverview();
 }catch(error){notice(error.message,"error");}
 finally{setBusy(button,false);}
}
async function disableMailboxAgentAccess(){
 const approved=await inAppConfirm({
  title:"Pause inbox access for workspace agents?",
  message:"This immediately revokes both inbox capabilities for "+(workspaces.find(w=>w.id===active)?.name||"this workspace")+" agents will no longer be able to search or read messages. Your provider account remains connected in the operating-system credential vault, so you can re-enable access later.",
  confirmLabel:"Pause agent access"
 });
 if(!approved)return;
 const button=el("enable-mailbox-agent-access");setBusy(button,true,"Revoking workspace grants…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/disable-agent-access",{method:"POST",body:JSON.stringify({confirmed:true})});
  notice("Inbox access paused. Credentials remain connected; agent capabilities are disabled and audited.");
  await loadMailboxConnections();await loadSecurityOverview();
 }catch(error){notice(error.message,"error");}
 finally{setBusy(button,false);}
}
async function disconnectMailbox(provider){
 const approved=await inAppConfirm({
  title:"Disconnect "+(provider==="gmail"?"Gmail":"Microsoft 365")+"?",
  message:"SovereignOS will delete this workspace's locally stored OAuth credentials and revoke mailbox plugin permissions. Also remove the SovereignOS app grant in your provider account to revoke any remaining provider-side authorization.",
  confirmLabel:"Disconnect and revoke local access"
 });
 if(!approved)return;
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mailbox/"+encodeURIComponent(provider),{method:"DELETE"});
  notice("Local mailbox credentials deleted and workspace agent access disabled.");
  await loadMailboxConnections();await loadSecurityOverview();
 }catch(error){notice(error.message,"error");}
}
async function loadSecurityOverview(){
 const posture=el("security-plugin-posture"),audit=el("security-audit-events");
 if(!active)return;
 if(el("security-active-workspace"))el("security-active-workspace").textContent=(workspaces.find(w=>w.id===active)?.name||"ACTIVE").toUpperCase();
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/security/overview");
  if(posture){
   posture.replaceChildren();
   (result.plugins||[]).forEach(plugin=>{
    const card=document.createElement("div");card.className="security-plugin-row";
    const head=document.createElement("div");head.className="security-plugin-head";
    const name=document.createElement("b");name.textContent=plugin.name||plugin.plugin_id;
    const state=document.createElement("span");state.className="status-tag "+(plugin.status==="enabled"?"status-safe":"status-idle");state.textContent=(plugin.status||"unknown").toUpperCase();
    head.append(name,state);card.append(head);
    (plugin.capabilities||[]).forEach(cap=>{
     const line=document.createElement("div");line.className="security-capability";
     const label=document.createElement("span");label.textContent=cap.capability_id+" · "+cap.risk_level;
     const grant=document.createElement("span");const granted=plugin.permissions?.[cap.capability_id]===true;
     grant.className="security-grant "+(granted?"grant-on":"grant-off");grant.textContent=granted?"GRANTED":"NOT GRANTED";
     line.append(label,grant);card.append(line);
    });
    posture.append(card);
   });
   if(!(result.plugins||[]).length){const p=document.createElement("p");p.className="muted";p.textContent="No plugins are installed in this workspace.";posture.append(p);}
  }
  if(audit){
   audit.replaceChildren();
   (result.audit_events||[]).slice(0,20).forEach(event=>{
    const row=document.createElement("div");row.className="security-event";
    const title=document.createElement("b");title.textContent=(event.event_type||"event").replaceAll("_"," ").toUpperCase();
    const detail=document.createElement("span");detail.textContent=(event.plugin_id||"plugin")+" · "+(event.details?.capability_id||event.details?.provider||event.actor||"system");
    const time=document.createElement("small");time.textContent=event.created_at||"";
    row.append(title,detail,time);
    if(event.event_type==="execution_failed"&&event.details?.user_message){
     const explanation=document.createElement("p");explanation.className="security-event-explanation";explanation.textContent=event.details.user_message;row.append(explanation);
     const diagnostic={
      request_id:event.details.request_id||"unavailable",
      plugin_id:event.plugin_id||"plugin",
      capability_id:event.details.capability_id||"unknown",
      diagnostic_code:event.details.diagnostic_code||"execution_failed",
      error_type:event.details.error_type||"Error",
      explanation:event.details.user_message,
      occurred_at:event.created_at||""
     };
     const copy=document.createElement("button");copy.type="button";copy.className="button button-secondary security-diagnostic-copy";copy.textContent="Copy diagnostic details";copy.setAttribute("aria-label","Copy redacted diagnostic details for "+diagnostic.request_id);
     copy.addEventListener("click",()=>copyMessageText(JSON.stringify(diagnostic,null,2)));
     row.append(copy);
    }
    audit.append(row);
   });
   if(!(result.audit_events||[]).length){const p=document.createElement("p");p.className="muted";p.textContent="No plugin security events recorded in this workspace yet.";audit.append(p);}
  }
 }catch(error){
  [posture,audit].filter(Boolean).forEach(host=>{host.replaceChildren();const p=document.createElement("p");p.className="muted";p.textContent="Security telemetry unavailable: "+error.message;host.append(p);});
 }
}
el("connect-gmail")?.addEventListener("click",()=>connectMailboxProvider("gmail","connect-gmail"));
el("connect-microsoft")?.addEventListener("click",()=>connectMailboxProvider("microsoft","connect-microsoft"));
el("refresh-mailbox-connections")?.addEventListener("click",()=>{loadMailboxConnections();loadSecurityOverview();});
el("enable-mailbox-agent-access")?.addEventListener("click",()=>el("enable-mailbox-agent-access")?.dataset.enabled==="true"?disableMailboxAgentAccess():enableMailboxAgentAccess());
async function loadTrustedLocalAdapters(){
 const host=el("trusted-local-adapters");if(!host||!active)return;
 host.replaceChildren();
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/local-tool-adapters");
  (result.adapters||[]).forEach(adapter=>{
   const card=document.createElement("article");card.className="plugin-card";
   const title=document.createElement("h4");title.textContent=adapter.name||adapter.capability_id;
   const status=document.createElement("span");status.className="status-tag "+(adapter.adapter_available?"status-safe":"status-idle");status.textContent=adapter.adapter_available?"ADAPTER SHIPPED":"UNAVAILABLE";
   const detail=document.createElement("p");detail.textContent=adapter.description||"";
   const capability=document.createElement("small");capability.className="muted";capability.textContent=adapter.plugin_id+" · "+adapter.capability_id+" · "+adapter.risk_level+" risk";
   const match=document.createElement("p");match.textContent=adapter.matched_local_apps?.length?"Detected app: "+adapter.matched_local_apps.map(item=>item.name).join(", "):"No exact supported local app match reported.";
   const policy=document.createElement("small");policy.className="muted";policy.textContent=adapter.note||"Workspace installation and capability permissions are separate requirements; elevated actions retain their approval policy.";
   card.append(title,status,detail,capability,match,policy);host.append(card);
  });
  if(!result.adapters?.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No trusted local adapters are currently registered.";host.append(empty);}
 }catch(error){const note=document.createElement("p");note.className="muted";note.textContent="Trusted adapter catalogue unavailable: "+error.message;host.append(note);}
}
async function loadLocalTools(){
 const host=el("local-tool-list"),summary=el("local-tool-summary");if(!host||!summary)return;
 host.replaceChildren();summary.textContent="Scanning local application inventory…";
 try{
  const [inventory,workspacePlugins]=await Promise.all([
   api("/api/v1/local-tools/scan",{method:"POST",body:JSON.stringify({})}),
   api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins").catch(()=>({plugins:[]}))
  ]);
  const installedPlugins=workspacePlugins.plugins||[];
  summary.textContent=(inventory.count||0)+" application candidates detected · "+String(inventory.platform||"platform")+" · matched against this workspace's trusted adapters";
  const tools=inventory.tools||[];
  if(!tools.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No supported local applications were detected. You can still request a trusted integration.";host.append(empty);}
  tools.forEach(item=>{
   const card=document.createElement("article");card.className="panel";
   const heading=document.createElement("h3");heading.textContent=item.name||"Unidentified application";
   const status=document.createElement("span");status.className="status-tag status-idle";status.textContent=item.trust_state==="unknown_unverified"?"UNKNOWN · DISABLED":"DETECTED · UNVERIFIED";
   const category=document.createElement("p");category.textContent="Category: "+(item.category||"unclassified")+" · Risk: "+(item.risk_level||"unknown");
   const path=document.createElement("small");path.className="muted";path.textContent=item.path||"Path unavailable";
   const caps=document.createElement("p");caps.textContent=(item.capabilities||[]).length?"Candidate capabilities: "+item.capabilities.join(", "):"No capabilities assigned.";
   const identity=(String(item.name||"")+" "+String(item.path||"")).toLowerCase();
   const integration=identity.includes("paint")||identity.includes("mspaint")?{plugin:"sovereign.paint",cap:"paint.open_workspace_image",view:"image-studio",label:"Use Paint on a workspace image"}:
    identity.includes("gimp")?{plugin:"sovereign.gimp",cap:"gimp.open_workspace_image",view:"image-studio",label:"Use GIMP on a workspace image"}:
    identity.includes("krita")?{plugin:"sovereign.krita",cap:"krita.open_workspace_image",view:"image-studio",label:"Use Krita on a workspace image"}:
    item.category==="productivity"?{plugin:"sovereign.documents",cap:"documents.open_workspace_odt",view:"files",label:"Open a workspace document"}:null;
   const installed=integration&&installedPlugins.find(value=>value.plugin_id===integration.plugin);
   const capability=installed?.capabilities?.find(value=>value.capability_id===integration.cap);
   const ready=!!installed&&installed.status==="enabled"&&capability?.runtime_available===true&&installed.permissions?.[integration.cap]===true;
   const footer=document.createElement("small");footer.className="muted";
   footer.textContent=!integration?"Inventory only · no trusted adapter is mapped":!installed?"Detected · install the matching trusted plugin in this workspace":installed.status!=="enabled"?"Plugin installed but disabled":!capability?.runtime_available?"No trusted runtime adapter available":!ready?"Plugin enabled · capability permission not granted":"Connected to trusted workspace adapter · individual approval still applies";
   card.append(heading,status,category,path,caps,footer);
   if(ready){
    const workflowButton=document.createElement("button");workflowButton.type="button";workflowButton.className="secondary";
    workflowButton.textContent=integration.label;
    workflowButton.addEventListener("click",()=>view(integration.view));
    card.append(workflowButton);
   }
   if(item.trust_state==="unknown_unverified"){
    const requestButton=document.createElement("button");requestButton.type="button";requestButton.className="secondary";requestButton.textContent="Request integration";
    requestButton.addEventListener("click",async()=>{
     const workflow=window.prompt("Describe what SovereignOS should be able to do with "+(item.name||"this application")+". This request grants no access:");
     if(workflow===null)return;
     if(workflow.trim().length<10){notice("Please describe the requested workflow in at least 10 characters.","warning");return;}
     requestButton.disabled=true;
     try{
      await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/local-tool-requests",{method:"POST",body:JSON.stringify({candidate_id:item.id,requested_workflow:workflow.trim()})});
      requestButton.textContent="Request submitted";footer.textContent="Request pending trusted adapter review · no permissions granted";
      await loadLocalToolRequests();notice("Integration request saved for this workspace. The application remains disabled.");
     }catch(error){notice("Could not save integration request: "+error.message,"error");requestButton.disabled=false;}
    });
    card.append(requestButton);
   }
   host.append(card);
  });
 }catch(error){summary.textContent="Local tool inventory unavailable: "+error.message;const note=document.createElement("p");note.className="muted";note.textContent="Reconnect the local engine and try again.";host.append(note);}
 await loadLocalToolRequests();
 await loadTrustedLocalAdapters();
}
el("refresh-local-tools")?.addEventListener("click",()=>loadLocalTools());
function view(name){document.querySelectorAll(".view").forEach(x=>x.classList.add("hidden"));el("view-"+name).classList.remove("hidden");document.querySelectorAll(".nav").forEach(x=>x.classList.toggle("active",x.dataset.view===name));el("title").textContent=titles[name][0];el("header-sub").textContent=titles[name][1];if(name==="call")updateCallSupport();if(name==="files"){const focusPath=requestedWorkspaceFile,launch=launchRequestedWorkspaceFile;requestedWorkspaceFile=null;launchRequestedWorkspaceFile=false;loadWorkspaceFiles(focusPath,launch);}if(name==="agent"){loadAgentTasks();loadCollaborationHistory();loadAgentCouncil();if(!el("specialist-list").querySelector("input"))loadSpecialists();}if(name==="briefing")loadWorkspaceBriefing();if(name==="plugins")loadPlugins().catch(error=>notice("Plugin catalogue unavailable: "+error.message,"error"));if(name==="security"){loadMailboxConnections();loadSecurityOverview();}if(name==="tools")loadLocalTools();if(name==="image-studio"){refreshSavedWorkspaceImages().catch(error=>notice(error.message,"error"));refreshWorkspaceImageEditors().catch(error=>notice(error.message,"error"));}if(name==="approvals")approvals().catch(error=>notice(error.message,"error"));if(name==="settings")bindPreferences();}
document.querySelectorAll(".nav").forEach(b=>b.onclick=()=>view(b.dataset.view));
document.querySelectorAll("[data-go]").forEach(b=>b.onclick=()=>view(b.dataset.go));
const workspaceProfiles={
 "Opportunity Finder":{subtitle:"Opportunity intelligence · evidence, qualification and decisions",summary:"Find and assess business opportunities with traceable evidence.",items:["Opportunity discovery and research","Evidence corroboration and confidence","Market and feasibility assessment","Human-reviewed opportunity shortlist"]},
 "Social Lead Hunter":{subtitle:"Lead intelligence · prospecting, qualification and pipeline",summary:"Discover, qualify and organise prospects without unauthorised outreach.",items:["Prospect and company discovery","Lead qualification and prioritisation","CRM-ready lead records","Outreach drafts for human review"]},
 "SmartFlow BW":{subtitle:"Thothi · customer experience and workflow intelligence",summary:"Thothi helps coordinate customer conversations and practical business workflows.",items:["Customer question understanding","Support response drafting","Workflow and task coordination","Escalation and follow-up tracking"]},
 "Nikolai Creative Studio":{subtitle:"Creative studio · brand systems and production",summary:"Turn creative briefs into organised, reviewable production deliverables.",items:["Creative briefs and concepts","Brand-consistent copy and assets","Image and document production","Review-ready campaign packages"]},
 "Yard Truths":{subtitle:"Editorial workspace · research, stories and publishing",summary:"Develop evidence-aware editorial work and publication-ready drafts.",items:["Story and topic research","Source checking and fact separation","Editorial drafting","Human-approved publishing packages"]},
 "Hustle Pack BW":{subtitle:"Business operations · practical execution and growth",summary:"Organise business-building work into concrete outputs and next actions.",items:["Business planning and validation","Offer and campaign development","Operational checklists","Trackable execution deliverables"]},
 "SovereignOS":{subtitle:"Platform command · agents, integrations and system control",summary:"Manage the intelligence platform, its workspaces, tools and execution.",items:["Agent Collaboration and mission delivery","Local tools and trusted plugins","System health and model routing","Security, approvals and audit history"]}
};
function renderWorkspaceProfile(workspace){
 const host=el("workspace-focus");if(!host)return;host.replaceChildren();
 const profile=workspaceProfiles[workspace?.name]||{subtitle:"General intelligence · research, planning and creation",summary:workspace?.purpose||"A private workspace for your work.",items:["Research and analysis","Plans and deliverables","Workspace files and memory","Approved tools and integrations"]};
 if(el("header-sub"))el("header-sub").textContent=profile.subtitle;
 const intro=document.createElement("article");intro.className="panel";
 const heading=document.createElement("h3");heading.textContent=workspace?.name||"Choose a workspace";
 const summary=document.createElement("p");summary.textContent=profile.summary;
 intro.append(heading,summary);host.append(intro);
 const outputs=document.createElement("article");outputs.className="panel";
 const title=document.createElement("h3");title.textContent="Specialist capabilities & deliverables";
 const list=document.createElement("ul");list.className="settings-list";
 profile.items.forEach(item=>{const li=document.createElement("li");li.textContent=item;list.append(li);});
 outputs.append(title,list);host.append(outputs);
 const controls=document.createElement("article");controls.className="panel";
 const capTitle=document.createElement("h3");capTitle.textContent="Workspace controls";
 const links=[["Intelligence","chat"],["Agent Collaboration","agent"],["Plugins","plugins"],["Security Centre","security"]];
 controls.append(capTitle);
 links.forEach(([label,target])=>{const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent=label;button.addEventListener("click",()=>view(target));controls.append(button);});
 host.append(controls);
}
function renderWorkspaces(){const s=el("workspace");s.replaceChildren();workspaces.forEach(w=>{const o=document.createElement("option");o.value=w.id;o.textContent=w.name;s.append(o)});s.value=active;const w=workspaces.find(x=>x.id===active);renderWorkspaceProfile(w);el("active").textContent=w?.name||"Not connected";el("chat-title").textContent=w?.name==="SmartFlow BW"?"Thothi · SmartFlow BW":"SovereignOS · "+(w?.name||"Workspace");if(el("intel-presence"))el("intel-presence").textContent=w?w.purpose:"No active workspace selected";el("workspace-list").replaceChildren(...workspaces.map(w=>{const d=document.createElement("div");d.className="workspace-row";const b=document.createElement("b");b.textContent=w.name;const p=document.createElement("small");p.textContent=w.purpose;d.append(b,p);return d;}));}
async function autoConnectLocal(){
 const feedback=el("settings-feedback");
 const preferred=Number(new URLSearchParams(location.search).get("apiPort"))||8765;
 const ports=[...Array(20)].map((_,i)=>preferred+i);
 let lastError="No local SovereignOS API answered the bootstrap request.";
 for(let attempt=0;attempt<4;attempt++){
  for(const port of ports){
   try{
    const response=await fetch("http://127.0.0.1:"+port+"/api/v1/bootstrap",{cache:"no-store",signal:AbortSignal.timeout(900)});
    if(!response.ok){lastError="API port "+port+" returned HTTP "+response.status+" from bootstrap.";continue;}
    const session=await response.json();
    if(!session.api_url||!session.token){lastError="The local API answered without a valid desktop session.";continue;}
    base=session.api_url;token=session.token;
    await connect();
    return;
   }catch(error){lastError=error?.message||String(error);}
  }
  if(feedback)feedback.textContent="Searching for the local intelligence core… (attempt "+(attempt+1)+"/12)";
  await new Promise(resolve=>setTimeout(resolve,500));
 }
 if(feedback)feedback.textContent="Could not discover the local API. "+lastError+" Confirm the desktop engine is running, then select Reconnect local engine. No URL or token entry is needed."; 
}
async function connect(){
 const button=el("save");
 apiConnected=false;updateCallSupport();
 setBusy(button,true,"Connecting…");
 el("settings-feedback").textContent="Checking API and authenticating…";
 try{
  if(!base||!token)throw Error("Automatic local session is missing. Confirm the SovereignOS desktop engine is running.");
  const h=await fetch(base.replace(/\/$/,"")+"/api/v1/health",{cache:"no-store",signal:AbortSignal.timeout(2500)});
  if(!h.ok)throw Error("API health check failed (HTTP "+h.status+")");
  const ws=await api("/api/v1/workspaces");
  workspaces=ws.workspaces;
  active=workspaces.some(w=>w.id===active)?active:(workspaces[0]?.id||"");
  renderWorkspaces();
  apiConnected=true;
  updateCallSupport();
  el("dot").classList.add("online");
  el("connection").textContent="API connected · loading services";
  el("connect").textContent="API connected ✓";
  el("footer").textContent="API authenticated";
  el("mode").textContent="LIVE API";
  el("settings-feedback").textContent="API authenticated successfully. Loading workspace services…";
  notice("SovereignOS API authenticated. Loading workspace services…");
  const results=await Promise.allSettled([models(),devices(),approvals(),conversations(),voiceStatus()]);
  const failed=results.filter(x=>x.status==="rejected");
  el("connection").textContent=routerData?.providers?.length?"API connected · models configured":"API connected · no model configured";
  if(failed.length){
   const msg=failed.length+" optional service panel(s) could not load. The API connection is still active.";
   el("settings-feedback").textContent=msg;
   notice(msg,"error");
  }else{
   el("settings-feedback").textContent="Connected. Workspace, models, devices and approvals loaded.";
   notice("SovereignOS API connected. All panels loaded.");
  }
 }catch(e){
  apiConnected=false;updateCallSupport();
  el("dot").classList.remove("online");
  el("connection").textContent="API disconnected";
  el("connect").textContent="Connect API";
  el("footer").textContent="Connection failed";
  el("mode").textContent="OFFLINE";
  el("settings-feedback").textContent=e.message;
  notice(e.message,"error");
 }finally{setBusy(button,false);}
}
async function voiceStatus(){try{voiceCapabilities=await api("/api/v1/voice/status");}catch(error){voiceCapabilities={available:false,reason:error.message||"Voice readiness could not be checked."};}updateCallSupport();return voiceCapabilities;}
async function conversations(){
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/conversations");
  const box=el("messages");box.replaceChildren();
  if(!data.conversations.length){intelligenceConversation=null;persistConversationContext("intelligence",null);box.textContent="No conversations in this workspace yet. Start a new conversation below.";return;}
  const current=data.conversations.find(item=>item.id===intelligenceConversation);
  const chosen=current||data.conversations[0];
  const showHistory=async item=>{
    intelligenceConversation=item.id;persistConversationContext("intelligence",item.id);box.replaceChildren();
    const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/conversations/"+encodeURIComponent(item.id)+"/messages");
    result.messages.forEach(message=>addBubble(message.role,message.content));
  };
  const rail=document.createElement("div");rail.className="conversation-history-rail";
  data.conversations.forEach(item=>{
    const button=document.createElement("button");button.className="history-item";
    button.textContent=item.title;button.classList.toggle("history-active",item.id===chosen.id);
    button.onclick=()=>showHistory(item).catch(error=>notice(error.message,"error"));rail.append(button);
  });
  box.append(rail);await showHistory(chosen);
}
async function models(){
 try{
  const data=await api("/api/v1/models/health");routerData=data;
  const list=el("model-list");list.replaceChildren();
  const configured=data.providers||[];
  const count=status=>configured.filter(item=>item.status===status).length;
  const ready=count("ready"),configuredCount=count("configured"),stale=count("stale"),offline=count("offline"),cooldown=count("cooldown");
  const activeModel=configured.find(item=>item.active);
  const statusLabel=status=>({
   ready:"READY",configured:"CONFIGURED · NOT YET TESTED",stale:"STALE",offline:"OFFLINE",cooldown:"COOLDOWN"
  }[status]||"UNAVAILABLE");
  el("models-count").textContent=activeModel?"1 ACTIVE":"0 ACTIVE";
  el("overview-model-detail").textContent=activeModel
   ?activeModel.provider+" · "+activeModel.model+" · "+statusLabel(activeModel.status)
   :configured.length+" configured · choose a model to activate";
  el("model-summary").textContent=(activeModel
   ?"Selected: "+activeModel.provider+" · "+activeModel.model
   :"No active selection")+" · "+ready+" ready · "+configuredCount+" configured/not yet tested · "+
   stale+" stale · "+offline+" offline · "+cooldown+" cooling down";
  el("model-badge").textContent=activeModel
   ?activeModel.provider+" · "+activeModel.model+" · "+statusLabel(activeModel.status)
   :"SELECT A MODEL";
  el("model-ready-label").textContent=configured.length
   ?configured.length+" model"+(configured.length===1?"":"s")+" configured"
   :"No model provider configured";
  el("model-ready-detail").textContent=
   "READY = successful request in the last 5 minutes. CONFIGURED · NOT YET TESTED = provider credentials and client are loaded, so the model is available for routing, but it has not completed a successful request yet. This does not mean the model is missing. NOT CONFIGURED = the API process has no credentials for that provider. STALE = last success was more than 5 minutes ago; current connectivity is unknown. OFFLINE = a recent request confirmed a connection failure. COOLDOWN = temporarily unavailable or quota-limited. Startup does not make billable probe requests.";
  const routeStatus=activeModel?.status==="ready"?"SELECTED MODEL VERIFIED":
   ready>0?"VERIFIED FALLBACK AVAILABLE":
   activeModel?.status==="stale"?"SELECTED MODEL STALE · FALLBACK UNVERIFIED":
   configuredCount>0?"CONFIGURED · NOT YET VERIFIED":
   stale>0?"STALE · CURRENT HEALTH UNKNOWN":"FALLBACKS DEGRADED";
  el("router-state").textContent=!configured.length?"AWAITING MODEL":routeStatus;
  el("router-state").className="status-tag "+(ready>0?"status-safe":"status-warn");
  const select=el("model-select");select.replaceChildren();
  configured.forEach(item=>{
   const option=document.createElement("option");
   option.value=JSON.stringify({provider:item.provider,model:item.model});
   option.textContent=item.provider+" · "+item.model+(item.active?" · SELECTED":"");
   if(item.active)option.selected=true;select.append(option);
  });
  providers.forEach(name=>{
   const matches=configured.filter(candidate=>
    candidate.provider.toLowerCase().includes(name.toLowerCase().split(" ")[0])
   );
   const item=matches[0];
   const card=document.createElement("article");
   card.className="model-card "+(!item||["offline","cooldown"].includes(item.status)?"model-off":item.status==="ready"?"model-ready":"model-unverified");
   const top=document.createElement("div");top.className="model-card-top";
   const heading=document.createElement("b");heading.textContent=name;
   const badge=document.createElement("span");badge.className="status-tag "+
    (item?.status==="ready"?"status-safe":
     ["offline","cooldown"].includes(item?.status)?"status-warn":"status-idle");
   badge.textContent=item?statusLabel(item.status):"NOT CONFIGURED";
   top.append(heading,badge);
   const detail=document.createElement("p");
   detail.textContent=matches.length
    ?matches.map(candidate=>candidate.model+" · "+statusLabel(candidate.status)).join("  |  ")
    :"No provider credentials loaded by the API";
   const stats=document.createElement("div");stats.className="model-stats";
   stats.textContent=matches.length
    ?matches.length+" model candidate(s) · "+matches.reduce((sum,candidate)=>sum+candidate.successes,0)+" successful · "+matches.reduce((sum,candidate)=>sum+candidate.failures,0)+" failed"+
     (item?.offline_seconds_remaining?" · offline check "+item.offline_seconds_remaining+"s remaining":"")+
     (matches.some(candidate=>candidate.active)?" · selected":"")
    :"Add provider credentials to the API environment, then restart SovereignOS.";
   card.append(top,detail,stats);list.append(card);
  });
  el("model-activate").disabled=!configured.length;
  updateCallSupport();await loadSpecialists();
  const warning=el("model-warnings");
  if(data.warnings?.length){warning.textContent=data.warnings.join(" ");warning.classList.remove("hidden");}
  else warning.classList.add("hidden");
  return data;
 }catch(error){notice("Could not read model health: "+error.message,"error");throw error;}
}
async function loadAgentCouncil(){
 const list=el("agent-council-roster");if(!list||!active)return;
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agents");
  list.replaceChildren();
  if(!data.agents?.length){
   const empty=document.createElement("small");empty.className="muted";
   empty.textContent="No saved agent identities yet. The first coordinated mission will establish the workspace Agent Council.";
   list.append(empty);return;
  }
  data.agents.forEach(agent=>{
   const item=document.createElement("article");item.className="specialist-option";
   const copy=document.createElement("span");const name=document.createElement("b");
   name.textContent=agent.name||"Unnamed agent";
   const detail=document.createElement("small");
   detail.textContent=[agent.role,agent.provider,agent.model].filter(Boolean).join(" · ");
   copy.append(name,detail);item.append(copy);list.append(item);
  });
 }catch(error){
  list.textContent="Saved Agent Council unavailable: "+error.message;
 }
}
async function loadSpecialists(){
 const list=el("specialist-list"),run=el("run-group-chat");if(!list||!run)return;
 try{
  const data=await api("/api/v1/models/specialists");list.replaceChildren();
  if(!data.specialists.length){const empty=document.createElement("p");empty.textContent="No configured model candidates yet. Add provider credentials in the local API environment and restart SovereignOS.";list.append(empty);run.disabled=true;return;}
  let saved=null;
  try{saved=JSON.parse(sessionStorage.getItem("so-collab-pending:"+active)||"null");}catch(error){}
  if(saved?.mission)el("group-mission").value=saved.mission;
  const healthRank={ready:0,configured:1,stale:2,cooldown:3,offline:4};
  const preferredSpecialists=[...data.specialists].sort((a,b)=>(healthRank[a.status]??5)-(healthRank[b.status]??5));
  const defaultSpecialistIds=preferredSpecialists.slice(0,Math.min(1,data.specialists.length)).map(item=>item.id);
  data.specialists.forEach((sp,index)=>{const label=document.createElement("label");label.className="specialist-option";const input=document.createElement("input");input.type="checkbox";input.value=sp.id;input.dataset.runtime=sp.runtime||"unknown";input.dataset.provider=sp.provider||"";input.dataset.model=sp.model||"";input.dataset.status=sp.status||"unknown";input.checked=saved?.selected?.length?saved.selected.includes(sp.id):defaultSpecialistIds.includes(sp.id);const copy=document.createElement("span");const name=document.createElement("b");name.textContent=sp.title;const detail=document.createElement("small");detail.textContent=sp.provider+" · "+sp.model+" · "+String(sp.runtime||"unknown").toUpperCase()+" · "+sp.status;copy.append(name,detail);label.append(input,copy);list.append(label);input.onchange=()=>{const checked=list.querySelectorAll("input:checked");if(checked.length>4){input.checked=false;notice("A group can include up to four Specialists.","warning");}run.disabled=list.querySelectorAll("input:checked").length<1;};});
  run.disabled=list.querySelectorAll("input:checked").length<1;
  if(saved?.mission)notice("An unfinished collaboration was restored. Select Run Specialists to reconnect to its saved run without creating a duplicate.");
 }catch(error){list.textContent="Specialist roster unavailable: "+error.message;run.disabled=true;}
}
async function requestOutcomeIntake(goal){
 if(!routerData?.providers?.length)throw Error("No configured model is available for outcome discovery.");
 const eligibleCloud=(routerData.providers||[]).filter(provider=>provider.runtime==="cloud");
 const eligibleLocal=(routerData.providers||[]).filter(provider=>provider.runtime==="local");
 const cloudRequired=eligibleCloud.length>0&&eligibleLocal.length===0;
 const approvalKey=active+"|agent-planner|"+eligibleCloud.map(provider=>provider.provider+"|"+provider.model).sort().join(";");
 if(cloudRequired&&cloudSessionApproval!==approvalKey){
  if(!await inAppConfirm({
   title:"External AI outcome interview",
   message:"Sovereign can ask the outcome questions using configured cloud models: "+eligibleCloud.map(provider=>provider.provider+" · "+provider.model).join(", ")+". Your mission and answers may be sent to these providers. Allow cloud processing for this workspace session?",
   confirmLabel:"Allow cloud outcome interview"
  }))throw Error("Cloud outcome interview was not approved. Choose a local model or explicitly allow cloud processing.");
  cloudSessionApproval=approvalKey;
 }
 const allowCloudProcessing=cloudRequired&&cloudSessionApproval===approvalKey;
 return api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent/plan",{
  method:"POST",
  body:JSON.stringify({goal,allow_cloud_processing:allowCloudProcessing,intake_only:true}),
  timeoutMs:90000
 });
}
function showCollaborationOutcomeQuestions(goal,questions){
 const host=el("collaboration-intake-questions");if(!host)return;
 host.replaceChildren();host.classList.remove("hidden");
 const heading=document.createElement("h3");heading.textContent="Let's define the outcome first";
 const intro=document.createElement("p");intro.textContent="Sovereign is clarifying the intended result and any essential constraints. No mission has been queued yet.";
 host.append(heading,intro);
 const fields=[];
 questions.forEach(question=>{
  const label=document.createElement("label");label.className="agent-intake-question";
  const title=document.createElement("span");title.textContent=question;
  const input=document.createElement("textarea");input.rows=2;input.maxLength=800;input.placeholder="Your answer…";
  label.append(title,input);host.append(label);fields.push(input);
 });
 const actions=document.createElement("div");actions.className="agent-intake-actions";
 const submit=document.createElement("button");submit.type="button";submit.className="primary";submit.textContent="Continue with my answers ↗";
 submit.onclick=()=>{
  const answers=fields.map((field,index)=>({question:questions[index],answer:field.value.trim()}));
  if(answers.some(item=>!item.answer)){notice("Please answer each essential outcome question before continuing.","error");return;}
  const additions=answers.map(item=>"Sovereign asked: "+item.question+"\nMy answer: "+item.answer).join("\n\n");
  el("group-mission").value=goal+"\n\nOutcome interview:\n"+additions;
  host.classList.add("hidden");runSpecialistGroup();
 };
 actions.append(submit);host.append(actions);
 host.scrollIntoView({behavior:"smooth",block:"nearest"});
}
async function runSpecialistGroup(){
 const mission=el("group-mission").value.trim();
 const selected=[...el("specialist-list").querySelectorAll("input:checked")].map(x=>x.value);
 const button=el("run-group-chat"),output=el("group-chat-output");
 const liveDetails=output.closest("details");if(liveDetails)liveDetails.open=true;
 if(!mission||selected.length<1)return;
 output.replaceChildren();
 const activeWorkspace=workspaces.find(workspace=>workspace.id===active);
 const selectedInputs=[...el("specialist-list").querySelectorAll("input:checked")];
 const cloudInputs=selectedInputs.filter(input=>input.dataset.runtime==="cloud");
 let allowCloudProcessing=false;
 if(cloudInputs.length){
  const approvalKey=active+"|collaboration|"+cloudInputs.map(input=>input.dataset.provider+"|"+input.dataset.model).sort().join(";");
  if(cloudSessionApproval!==approvalKey){
   if(!await inAppConfirm({
    title:"Cloud model collaboration",
    message:"The selected Specialist models run in the cloud: "+cloudInputs.map(input=>input.dataset.provider+" · "+input.dataset.model).join(", ")+". Your mission, workspace context and agent discussion may be sent to these providers. Allow cloud processing for this workspace session?",
    confirmLabel:"Allow cloud collaboration"
   }))return;
   cloudSessionApproval=approvalKey;
  }
  allowCloudProcessing=cloudSessionApproval===approvalKey;
 }
 if(activeWorkspace&&!/outcome interview:/i.test(mission)){
  setBusy(button,true,"Understanding the outcome…");
  try{
   const intake=await requestOutcomeIntake(mission);
   if(intake.status==="needs_clarification"){
    showCollaborationOutcomeQuestions(mission,intake.questions||[]);
    return;
   }
   if(intake.status!=="ready")throw Error("Outcome discovery did not return a ready state.");
   el("collaboration-intake-questions")?.classList.add("hidden");
  }catch(error){
   notice("Sovereign could not complete the outcome interview, so the mission was not queued: "+error.message,"error");
   return;
  }finally{setBusy(button,false);}
 }
 setBusy(button,true,"Queueing mission...");
 output.replaceChildren();
 const status=document.createElement("p");
 status.textContent="Submitting your mission to the durable Agent Collaboration queue...";
 output.append(status);
 const section=(headingText)=>{
  const node=document.createElement("section");node.className="specialist-report-section";
  const heading=document.createElement("h3");heading.textContent=headingText;node.append(heading);output.append(node);return node;
 };
 const soloMission=selected.length===1;
 const stageTitles={
  proposals:soloMission?"Selected agent · Initial analysis":"Independent specialist proposals",
  reviews:soloMission?"Selected agent · Critical self-review":"Peer reviews and challenges",
  responses:soloMission?"Selected agent · Refined response":"Direct agent-to-agent replies",
  leader_synthesis:"Sovereign Lead · Final synthesis"
 };
 const stageSections=new Map(),checkpointCards=new Map();
 const liveSection=section(soloMission?"LIVE SINGLE-AGENT SESSION":"LIVE AI GROUP CHAT");
 const liveChatStatus=document.createElement("small");
 liveChatStatus.className="agent-live-chat-status";
 liveChatStatus.textContent="Live transcript · waiting for the first agent turn";
 const liveChatFeed=document.createElement("div");
 liveChatFeed.className="agent-live-chat";
 liveSection.append(liveChatStatus,liveChatFeed);
 const liveMessageCards=new Map();
 const renderLiveMessages=(messages,identities)=>{
  (messages||[]).forEach(message=>{
   const key=message.id||[message.speaker_type,message.agent_id,message.created_at].join(":");
   let view=liveMessageCards.get(key);
   if(!view){
    const turn=document.createElement("article");
    const avatar=document.createElement("div");avatar.className="agent-chat-avatar";
    const bubble=document.createElement("div");bubble.className="agent-chat-bubble";
    const header=document.createElement("div");header.className="agent-chat-header";
    const name=document.createElement("b"),role=document.createElement("span");
    header.append(name,role);
    const meta=document.createElement("small");meta.className="agent-chat-meta";
    const body=document.createElement("div");body.className="agent-chat-body";
    bubble.append(header,meta,body);turn.append(avatar,bubble);liveChatFeed.append(turn);
    view={turn,avatar,name,role,meta,body,lastContent:null};liveMessageCards.set(key,view);
   }
   const speaker=String(message.speaker_type||"agent");
   const identity=identities[message.agent_id]||{};
   const name=speaker==="user"?"You":speaker==="leader"?"Sovereign Lead":identity.name||"Specialist";
   const role=speaker==="user"?"MISSION":speaker==="leader"?"LEADER":identity.role||"SPECIALIST";
   const raw=String(message.content||"");
   const label=raw.match(/^\[([^\]]+)\]\s*\n/);
   const bodyText=label?raw.slice(label[0].length):raw;
   const timestamp=message.created_at?new Date(message.created_at).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"}):"";
   const kind=speaker==="user"?"user":speaker==="leader"?"leader":"agent";
   view.turn.className="agent-chat-turn agent-chat-turn--"+kind;
   paintAgentAvatar(view.avatar,name,role,message.agent_id,kind);
   view.name.textContent=name;
   view.role.textContent=role;
   view.meta.textContent=[label?label[1]:"Mission brief",timestamp].filter(Boolean).join(" · ");
   if(view.lastContent!==bodyText){renderAssistantMarkdown(view.body,bodyText);view.lastContent=bodyText;}
  });
  if(messages&&messages.length){
   liveChatStatus.textContent="LIVE TRANSCRIPT · "+messages.length+" persisted turns · "+(soloMission?"single-agent session":"distinct agent identities");
   const nearBottom=liveChatFeed.scrollHeight-liveChatFeed.scrollTop-liveChatFeed.clientHeight<72;
   if(nearBottom)liveChatFeed.scrollTop=liveChatFeed.scrollHeight;
  }
 };
 const renderCheckpointFeed=(checkpoints,identities)=>{
  (checkpoints||[]).forEach(item=>{
   const stage=item.stage||"other";
   let parent=stageSections.get(stage);
   if(!parent){parent=section(stageTitles[stage]||stage.replaceAll("_"," "));stageSections.set(stage,parent);}
   const key=item.id||stage+":"+String(item.agent_id||"unknown");
   let view=checkpointCards.get(key);
   if(!view){
    const card=document.createElement("article");card.className="specialist-response";
    const heading=document.createElement("b"),meta=document.createElement("small"),body=document.createElement("p");
    card.append(heading,meta,body);parent.append(card);
    view={card,heading,meta,body};checkpointCards.set(key,view);
   }
   const identity=identities[item.agent_id]||{};
   const name=stage==="leader_synthesis"?"Sovereign Lead":identity.name||item.agent_id||"Specialist";
   const role=stage==="leader_synthesis"?"Leader":identity.role||"Specialist";
   const state=String(item.status||"pending").replaceAll("_"," ").toUpperCase();
   view.heading.textContent=name+" · "+role;
   view.meta.textContent=[stageTitles[stage]||stage,item.provider,item.model,state].filter(Boolean).join(" · ");
   view.card.dataset.status=item.status||"pending";
   view.body.textContent=item.status==="completed"
    ?(item.result||"No content returned.")
    :item.status==="failed"
     ?"This stage could not complete. "+(item.last_error||"Resume after checking model health.")
     :"Working on this stage…";
  });
 };
 const wait=ms=>new Promise(resolve=>window.setTimeout(resolve,ms));
 const pendingKey="so-collab-pending:"+active;
 let pending=null;
 try{pending=JSON.parse(sessionStorage.getItem(pendingKey)||"null");}catch(error){}
 if(!pending||pending.mission!==mission||JSON.stringify(pending.selected)!==JSON.stringify(selected)){
  pending={mission,selected,key:(crypto.randomUUID?crypto.randomUUID():Date.now()+"-"+Math.random())};
  sessionStorage.setItem(pendingKey,JSON.stringify(pending));
 }
 let runId=null;
 try{
  const queued=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/orchestrate",{
   method:"POST",
   headers:{"Idempotency-Key":pending.key},
   body:JSON.stringify({message:mission,conversation_id:collaborationConversation,specialist_ids:selected,max_agents:selected.length,allow_cloud_processing:allowCloudProcessing}),
   timeoutMs:20000
  });
  runId=queued.run_id;
  if(!runId)throw Error("The API did not return a durable run ID.");
  sessionStorage.setItem("so-collab-active:"+active,JSON.stringify({runId,mission,key:pending.key}));
  status.textContent="Mission "+runId.slice(0,8)+" queued. Sovereign is saving each completed stage as it works...";
  const roster=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agents");
  let identities=Object.fromEntries((roster.agents||[]).map(agent=>[agent.id,agent]));
  let identitiesRefreshed=false;
  let snapshot=null;
  for(let attempt=0;attempt<900;attempt++){
   snapshot=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent-collaboration-runs/"+encodeURIComponent(runId),{timeoutMs:15000});
   const run=snapshot.run;
   status.textContent="Mission "+runId.slice(0,8)+" · "+(run.current_stage||run.status).replaceAll("_"," ")+" · attempt "+(run.attempts||0);
   renderCheckpointFeed(snapshot.checkpoints||[],identities);
   // The API queues the worker before specialist identities are created. Refresh
   // once checkpoints appear so the persisted agent IDs resolve to real names/roles.
   if(!identitiesRefreshed&&(snapshot.checkpoints||[]).length){
    const updatedRoster=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agents");
    identities=Object.fromEntries((updatedRoster.agents||[]).map(agent=>[agent.id,agent]));
    identitiesRefreshed=true;
    renderCheckpointFeed(snapshot.checkpoints||[],identities);
   }
   if(run.discussion_id){
    try{
     const discussion=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent-discussions/"+encodeURIComponent(run.discussion_id)+"/messages",{timeoutMs:8000});
     renderLiveMessages(discussion.messages||[],identities);
    }catch(error){liveChatStatus.textContent="Live transcript reconnecting · saved mission checkpoints remain available";}
   }
    if(run.status==="completed")break;
   if(run.status==="cancelled"){
    status.textContent="Mission was cancelled. Its saved checkpoints remain available for review.";
    return;
   }
   if(["retryable","failed"].includes(run.status)){
    status.textContent="Mission paused ("+run.status+"). Completed checkpoints are saved. "+collaborationFailureMessage(run.last_error);
    const retry=document.createElement("button");retry.type="button";retry.className="primary";retry.textContent="Resume unfinished stages";
    retry.onclick=async()=>{retry.disabled=true;try{await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent-collaboration-runs/"+encodeURIComponent(runId)+"/retry",{method:"POST",body:"{}"});status.textContent="Resuming from the last completed checkpoint...";await wait(1200);button.click();}catch(error){status.textContent="Retry could not be queued: "+error.message;retry.disabled=false;}};
    output.append(retry);return;
   }
   await wait(1500);
  }
  if(!snapshot||snapshot.run.status!=="completed"){
   status.textContent="The mission is still running. Its run ID is "+runId+". Reopen Agent Collaboration and resume/check this run; do not submit a new mission.";
   return;
  }
  renderCheckpointFeed(snapshot.checkpoints||[],identities);
  if(snapshot.run.discussion_id){
   try{
    const discussion=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent-discussions/"+encodeURIComponent(snapshot.run.discussion_id)+"/messages",{timeoutMs:8000});
    renderLiveMessages(discussion.messages||[],identities);
    liveChatStatus.textContent="COMPLETED · "+(discussion.messages||[]).length+" persisted speaker turns";
   }catch(error){liveChatStatus.textContent="Mission completed · transcript can be reopened from discussion history";}
  }
  collaborationConversation=snapshot.run.conversation_id||collaborationConversation;persistConversationContext("collaboration",collaborationConversation);
  if(snapshot.run.deliverable?.path){
   const deliverablePath=snapshot.run.deliverable.path;
   status.textContent="Mission completed. Saved deliverable: "+deliverablePath+" · "+snapshot.run.deliverable.bytes+" bytes.";
   const openFiles=document.createElement("button");openFiles.type="button";openFiles.className="secondary";
   openFiles.textContent="Open saved deliverable ↗";
   openFiles.onclick=async()=>{
    view("files");await loadWorkspaceFiles();
    const entry=[...document.querySelectorAll(".workspace-file-entry")].find(item=>item.textContent===deliverablePath);
    await openWorkspaceFile(deliverablePath,entry||null);
   };
   output.append(openFiles);
  }
  sessionStorage.removeItem(pendingKey);
  notice(snapshot.run.deliverable
   ?"The Leader completed the mission and saved a deliverable inside this workspace."
   :"The Leader completed the mission. Its discussion and checkpoints are persisted in this workspace.");
  loadCollaborationHistory();loadAgentCouncil();
 }catch(error){
  status.textContent="Mission submission or status check was interrupted: "+error.message+". The same idempotency key is retained so you can safely retry without creating a duplicate mission.";
  notice(error.message,"error");
 }finally{
  setBusy(button,false);
 }
}

async function activateModel(){try{const choice=JSON.parse(el("model-select").value);await api("/api/v1/models/select",{method:"POST",body:JSON.stringify(choice)});await models();notice("Manual model selection updated: "+choice.provider+" · "+choice.model+".");}catch(e){notice("Model switch failed: "+e.message,"error");}}
async function devices(){const d=await api("/api/v1/iot/devices");el("devices-count").textContent=d.simulation?d.devices.length+" simulated":"Connected";const list=el("device-list");list.replaceChildren();d.devices.forEach(x=>{const c=document.createElement("article");c.className="device-card";const b=document.createElement("b");b.textContent=x.name;const s=document.createElement("span");s.className="status-tag status-warn";s.textContent="SIMULATION";const p=document.createElement("p");p.textContent=x.value+" "+x.unit+" · "+x.kind;c.append(b,s,p);list.append(c);});}
function pluginElement(tag,className,text){
 const node=document.createElement(tag);if(className)node.className=className;if(text!==undefined)node.textContent=String(text);return node;
}
function pluginAction(label,handler,options={}){
 const button=pluginElement("button",options.className||"",label);button.type="button";button.disabled=!!options.disabled;button.onclick=()=>handler(button);return button;
}
async function pluginMutation(button,action,success){
 setBusy(button,true,"Saving…");
 try{await action();notice(success);await loadPlugins();}
 catch(error){notice("Plugin change failed: "+error.message,"error");}
 finally{setBusy(button,false);}
}
async function populateWorkspaceImageSelect(select){
 const workspaceAtStart=active;
 select.replaceChildren();
 const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Loading workspace images…";select.append(placeholder);
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(workspaceAtStart)+"/files");
  if(active!==workspaceAtStart)return;
  const images=(data.files||[]).filter(path=>/\.(?:bmp|dib|png|apng|jpe?g|jpe|jfif|gif|tif|tiff|ico|cur|webp|heic|heif|hif|avif|avifs|blp|bufr|dcx|dds|fit|fits|flc|fli|ftc|ftu|gbr|grib|h5|hdf|icns|iim|im|j2c|j2k|jp2|jpc|jpf|jpx|msp|pbm|pfm|pgm|pnm|ppm|psd|pxr|qoi|ras|rgb|rgba|sgi|tga|vda|vst|xbm|xpm)$/i.test(path));
  select.replaceChildren();
  const empty=document.createElement("option");empty.value="";empty.textContent=images.length?"Choose an image from this workspace…":"No supported raster images found in this workspace";select.append(empty);
  images.forEach(path=>{const option=document.createElement("option");option.value=path;option.textContent=path;select.append(option);});
 }catch(error){placeholder.textContent="Workspace images unavailable";select.title=error.message;}
}
function renderPluginCapabilities(container,plugin,installed,allowRun=true){
 const list=pluginElement("div","plugin-capability-list");
 (plugin.capabilities||[]).forEach(cap=>{
  const row=pluginElement("div","plugin-capability-row");
  const copy=pluginElement("div","plugin-capability-copy");
  const name=pluginElement("strong","",cap.capability_id);
  const detail=pluginElement("small","",cap.risk_level.toUpperCase()+" · "+cap.execution_target.toUpperCase()+(cap.enabled===false?" · DISABLED IN REGISTRY":"")+(cap.runtime_available?" · TRUSTED ADAPTER READY":" · NO TRUSTED ADAPTER"));
  copy.append(name,detail);row.append(copy);
  if(installed){
   const granted=installed.permissions?.[cap.capability_id]===true;
   row.append(pluginAction(granted?"Revoke":"Grant",button=>pluginMutation(
    button,
    ()=>api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(plugin.plugin_id)+"/permissions/"+encodeURIComponent(cap.capability_id),{method:"PUT",body:JSON.stringify({granted:!granted,note:"Changed by workspace owner in SovereignOS Plugins."})}),
    cap.capability_id+(granted?" permission revoked.":" permission granted.")
   ),{className:granted?"plugin-permission granted":"plugin-permission",disabled:!granted&&cap.enabled===false}));
   const runnable=installed.status==="enabled"&&granted&&cap.enabled!==false&&cap.runtime_available&&["low","medium"].includes(cap.risk_level);
   if(runnable&&allowRun){
    let pathInput=null;
    if(cap.capability_id==="workspace.read_file"){
     pathInput=pluginElement("input","plugin-path-input");
     pathInput.type="text";pathInput.placeholder="Workspace-relative file path";pathInput.setAttribute("aria-label","Workspace-relative file path");
     row.append(pathInput);
    }else if(cap.capability_id==="email.compose_draft"){
     const toInput=pluginElement("input","plugin-path-input");toInput.type="text";toInput.placeholder="Recipient email address";toInput.setAttribute("aria-label","Email recipient");
     const subjectInput=pluginElement("input","plugin-path-input");subjectInput.type="text";subjectInput.placeholder="Email subject";subjectInput.setAttribute("aria-label","Email subject");
     const bodyInput=pluginElement("textarea","plugin-path-input");bodyInput.rows=3;bodyInput.placeholder="Draft message (will not be sent automatically)";bodyInput.setAttribute("aria-label","Email draft body");
     pathInput={emailTo:toInput,emailSubject:subjectInput,emailBody:bodyInput};
     row.append(toInput,subjectInput,bodyInput);
    }else if(cap.capability_id==="browser.open_url"){
     pathInput=pluginElement("input","plugin-path-input");
     pathInput.type="url";pathInput.placeholder="https://example.com";pathInput.setAttribute("aria-label","Approved website URL");
     const browserMode=pluginElement("select","plugin-path-input");
     browserMode.setAttribute("aria-label","Browser action");
     [["open","Open in browser"],["read_only","Read page text (read-only)"]].forEach(([value,label])=>{const option=document.createElement("option");option.value=value;option.textContent=label;browserMode.append(option);});
     pathInput.browserModeSelect=browserMode;
     row.append(pathInput,browserMode);
    }else if(cap.capability_id==="browser.read_public_page"){
     pathInput=pluginElement("input","plugin-path-input");
     pathInput.type="url";pathInput.placeholder="https://public.example/page";
     pathInput.setAttribute("aria-label","Public page URL for read-only text extraction");
     row.append(pathInput);
    }else if(cap.capability_id==="paint.open_workspace_image"){
     pathInput=pluginElement("select","plugin-path-input");
     pathInput.setAttribute("aria-label","Choose a workspace image to open in Paint");
     populateWorkspaceImageSelect(pathInput);
     row.append(pathInput);
    }else if(cap.capability_id==="documents.open_workspace_odt"){
     pathInput=pluginElement("input","plugin-path-input");
     pathInput.type="text";pathInput.placeholder="documents/report.odt · .docx/.xlsx/.pptx also supported";pathInput.setAttribute("aria-label","Workspace ODT document path");
     row.append(pathInput);
    }
    const actionLabel=cap.risk_level==="medium"?(cap.capability_id==="email.compose_draft"?"Request approval & create draft":cap.capability_id==="browser.open_url"?(pathInput?.browserModeSelect?.value==="read_only"?"Request approval & read page":"Request approval & open"):cap.capability_id==="paint.open_workspace_image"?"Request approval & edit copy":cap.capability_id==="documents.open_workspace_odt"?"Request approval & open document":"Request approval & run"):"Run";
    row.append(pluginAction(actionLabel,button=>queuePluginCapability(plugin,cap,pathInput,button),{className:"primary plugin-run-action"}));
    if(cap.risk_level==="low"){
     const scheduleFields=pluginElement("div","plugin-schedule-fields");
     const whenInput=pluginElement("input","plugin-schedule-input");
     whenInput.type="datetime-local";whenInput.setAttribute("aria-label","Schedule date and time");
     const zoneInput=pluginElement("input","plugin-schedule-input");
     zoneInput.type="text";zoneInput.value="Africa/Gaborone";zoneInput.setAttribute("aria-label","IANA timezone");
     zoneInput.placeholder="IANA timezone";
     scheduleFields.append(whenInput,zoneInput);
     row.append(scheduleFields);
     row.append(pluginAction("Schedule",button=>schedulePluginCapability(plugin,cap,pathInput,whenInput,zoneInput,button),{className:"secondary plugin-run-action"}));
    }
   }
  }else row.append(pluginElement("span","status-tag status-idle",cap.enabled===false?"UNAVAILABLE":"DECLARED"));
  list.append(row);
 });
 if(!(plugin.capabilities||[]).length)list.append(pluginElement("p","muted","No capabilities declared."));
 container.append(list);
}
const activePluginMissionWatchers=new Set();
async function watchPluginMission(missionId,workspaceId,statusNode,label="Plugin"){
 const key=workspaceId+"|"+missionId;
 if(activePluginMissionWatchers.has(key))return;
 activePluginMissionWatchers.add(key);
 let delay=1500;
 try{
  while(true){
   try{
    const detail=await api("/api/v1/workspaces/"+encodeURIComponent(workspaceId)+"/missions/"+encodeURIComponent(missionId),{timeoutMs:15000});
    const mission=detail.mission||{},state=String(mission.status||"unknown").toLowerCase();
    if(statusNode)statusNode.textContent=label+" mission "+state+" · "+missionId.slice(0,8);
    if(["completed","failed","cancelled","dead_letter"].includes(state)){
     if(state==="completed"){
      if(statusNode)statusNode.textContent=label+" mission completed. Its saved result is available in this workspace.";
      notice(label+" mission "+missionId.slice(0,8)+" completed.");
     }else{
      const detailText=safeMissionError(mission.last_error);
      const message=label+" mission "+state+". "+(detailText?"Failure: "+detailText:"Inspect Mission Control for the saved failure details.");
      if(statusNode)statusNode.textContent=message;
      if(state==="failed"||state==="dead_letter")notice(message,"error");
     }
     return;
    }
   }catch(error){
    if(statusNode)statusNode.textContent="Mission "+missionId.slice(0,8)+" is still saved. Status connection interrupted; reconnecting automatically ("+error.message+").";
   }
   await new Promise(resolve=>window.setTimeout(resolve,delay));
   delay=Math.min(15000,Math.round(delay*1.5));
  }
 }finally{activePluginMissionWatchers.delete(key);}
}
async function queuePluginCapability(plugin,cap,pathInput,button){
 const payload={};
 if(cap.capability_id==="email.compose_draft"){
  const to=pathInput?.emailTo?.value.trim(),subject=pathInput?.emailSubject?.value.trim(),body=pathInput?.emailBody?.value;
  if(!to||!subject||!body?.trim()){notice("Enter the recipient, subject and draft message first.","warning");return;}
  payload.to=to;payload.subject=subject;payload.body=body;
 }else if(cap.capability_id==="workspace.read_file"){
  const path=pathInput?.value.trim();
  if(!path){notice("Enter a workspace-relative file path first.","warning");pathInput?.focus();return;}
  payload.path=path;
 }else if(cap.capability_id==="browser.open_url"){
  const url=pathInput?.value.trim();
  if(!url){notice("Enter the website URL you want Sovereign to open.","warning");pathInput?.focus();return;}
  payload.url=url;
  const mode=pathInput?.browserModeSelect?.value;if(mode==="read_only")payload.mode="read_only";
 }else if(cap.capability_id==="browser.read_public_page"){
  const url=pathInput?.value.trim();
  if(!url){notice("Enter the public page URL you want Sovereign to read.","warning");pathInput?.focus();return;}
  payload.url=url;
 }else if(cap.capability_id==="paint.open_workspace_image"||cap.capability_id==="documents.open_workspace_odt"){
  const path=pathInput?.value.trim();
  if(!path){notice(cap.capability_id==="documents.open_workspace_odt"?"Enter a workspace-relative ODT document path first.":"Choose an image from this workspace first.","warning");pathInput?.focus();return;}
  payload.path=path;
 }
 setBusy(button,true,"Queueing…");
 try{
  const elevated=cap.risk_level!=="low";
  const endpoint=elevated?"request-approval":"invoke";
  const requestOptions={method:"POST",body:JSON.stringify({capability_id:cap.capability_id,payload})};
  if(!elevated)requestOptions.headers={"Idempotency-Key":crypto.randomUUID?crypto.randomUUID():String(Date.now())+"-"+Math.random().toString(36).slice(2)};
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(plugin.plugin_id)+"/"+endpoint,requestOptions);
  if(elevated){
   await loadPlugins();
   view("approvals");
   notice("Approval request created. No local application action has run yet; review the details in the Approval Centre.");
   return;
  }
  const mission=result.mission;
  const progress=document.createElement("p");progress.className="muted plugin-mission-status";progress.setAttribute("aria-live","polite");
  progress.textContent="Mission "+mission.id.slice(0,8)+" "+mission.status+". "+(result.worker_enabled?"Sovereign is monitoring this saved mission until it reaches a clear outcome.":"Saved and queued; waiting for the local mission worker to become available.");
  button.parentElement?.append(progress);
  watchPluginMission(mission.id,active,progress,plugin.name||plugin.plugin_id);
 }catch(error){notice("Plugin action could not be queued: "+error.message,"error");}
 finally{setBusy(button,false);}
}
function scheduledIsoWithZone(localValue,zone){
 const match=String(localValue||"").match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/);
 if(!match)throw new Error("Choose a valid future date and time.");
 const [,year,month,day,hour,minute]=match;
 const target=Date.UTC(Number(year),Number(month)-1,Number(day),Number(hour),Number(minute));
 const offsetAt=instant=>{
  const label=new Intl.DateTimeFormat("en-US",{timeZone:zone,timeZoneName:"longOffset"}).formatToParts(new Date(instant)).find(part=>part.type==="timeZoneName")?.value||"GMT";
  const parsed=label.match(/^GMT([+-])(\d{2}):(\d{2})$/);
  return parsed?parsed[1]+parsed[2]+":"+parsed[3]:"+00:00";
 };
 const toMinutes=offset=>{
  const parsed=offset.match(/^([+-])(\d{2}):(\d{2})$/);
  return parsed?(parsed[1]==="-"?-1:1)*(Number(parsed[2])*60+Number(parsed[3])):0;
 };
 const firstOffset=offsetAt(target),instant=target-toMinutes(firstOffset)*60000,actualOffset=offsetAt(instant);
 if(actualOffset!==firstOffset)throw new Error("That local time falls inside a timezone clock change. Choose another time.");
 const check=new Intl.DateTimeFormat("en-CA",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).formatToParts(new Date(instant));
 const values=Object.fromEntries(check.filter(part=>part.type!=="literal").map(part=>[part.type,part.value]));
 if(values.year!==year||values.month!==month||values.day!==day||values.hour!==hour||values.minute!==minute)throw new Error("That local time does not exist in the selected timezone.");
 return localValue+":00"+actualOffset;
}
async function schedulePluginCapability(plugin,cap,pathInput,whenInput,zoneInput,button){
 const payload={};
 if(cap.capability_id==="workspace.read_file"){
  const path=pathInput?.value.trim();
  if(!path){notice("Enter a workspace-relative file path first.","warning");pathInput?.focus();return;}
  payload.path=path;
 }else if(cap.capability_id==="browser.read_public_page"){
  const url=pathInput?.value.trim();
  if(!url){notice("Enter the public page URL you want Sovereign to read.","warning");pathInput?.focus();return;}
  payload.url=url;
 }
 const zone=zoneInput?.value.trim();
 if(!zone){notice("Enter an IANA timezone such as Africa/Gaborone.","warning");zoneInput?.focus();return;}
 let runAt;
 try{runAt=scheduledIsoWithZone(whenInput?.value,zone);}
 catch(error){notice(error.message,"warning");whenInput?.focus();return;}
 if(Date.parse(runAt)<=Date.now()){notice("Choose a future date and time.","warning");whenInput?.focus();return;}
 setBusy(button,true,"Scheduling…");
 try{
  const key=button.dataset.scheduleKey||(button.dataset.scheduleKey=(crypto.randomUUID?crypto.randomUUID():String(Date.now())+"-"+Math.random().toString(36).slice(2)));
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(plugin.plugin_id)+"/schedule",{
   method:"POST",headers:{"Idempotency-Key":key},
   body:JSON.stringify({capability_id:cap.capability_id,payload,run_at:runAt,timezone_name:zone,priority:0})
  });
  notice("Scheduled "+plugin.plugin_id+" · "+cap.capability_id+". The worker rechecks workspace permission at dispatch; no automatic retry is allowed.");
  delete button.dataset.scheduleKey;
  await loadWorkspaceBriefing();
 }catch(error){notice("Plugin action could not be scheduled: "+error.message,"error");}
 finally{setBusy(button,false);}
}
function renderPluginRegistry(registry,installed){
 const list=el("plugin-registry-list");list.replaceChildren();
 if(!registry.length){list.append(pluginElement("p","muted","No plugins are registered yet. The registry is intentionally empty until trusted plugin metadata is added by an operator."));return;}
 registry.forEach(plugin=>{
  const current=installed.find(item=>item.plugin_id===plugin.plugin_id);
  const card=pluginElement("article","plugin-entry");
  card.append(pluginElement("h4","",plugin.name));
  card.append(pluginElement("small","plugin-meta",plugin.plugin_id+" · v"+plugin.version+" · "+plugin.source_type));
  card.append(pluginElement("span","status-tag "+(current?(current.status==="enabled"?"status-safe":"status-warn"):"status-idle"),current?"INSTALLED · "+current.status.toUpperCase():plugin.status.toUpperCase()));
  card.append(pluginElement("span","status-tag "+(plugin.runtime_available?"status-safe":"status-idle"),plugin.runtime_available?"TRUSTED ADAPTER READY":"METADATA ONLY · NO ADAPTER"));
  renderPluginCapabilities(card,plugin,current,false);
  if(!current)card.append(pluginAction("Install in active workspace",button=>pluginMutation(
   button,
   ()=>api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(plugin.plugin_id)+"/install",{method:"POST",body:JSON.stringify({})}),
   plugin.name+" installed disabled in this workspace. No capabilities were granted."
  ),{className:"primary plugin-main-action",disabled:!active}));
  else card.append(pluginElement("small","plugin-meta","Already installed in the active workspace. Manage its permissions in the Installed panel."));
  list.append(card);
 });
}
function renderInstalledPlugins(installed,missions=[]){
 const list=el("plugin-installed-list");list.replaceChildren();
 if(!installed.length){list.append(pluginElement("p","muted","No plugins are installed in this workspace. Installations and permissions are never shared between workspaces."));return;}
 installed.forEach(plugin=>{
  const card=pluginElement("article","plugin-entry");
  card.append(pluginElement("h4","",plugin.name||plugin.plugin_id));
  card.append(pluginElement("small","plugin-meta",plugin.plugin_id+" · installed v"+plugin.installed_version+" · current v"+plugin.version));
  card.append(pluginElement("span","status-tag "+(plugin.status==="enabled"?"status-safe":"status-warn"),plugin.status.toUpperCase()));
  card.append(pluginElement("small","plugin-meta",plugin.runtime_available?"A trusted in-process adapter is registered for at least one declared capability.":"No trusted adapter is registered. Permissions can be staged, but this plugin cannot execute yet."));
  renderPluginCapabilities(card,plugin,plugin);
  const recentMissions=missions.filter(job=>job.payload?.kind==="plugin_runtime_invocation"&&job.payload?.plugin_id===plugin.plugin_id).slice(-5).reverse();
  if(recentMissions.length){
   const history=pluginElement("div","plugin-mission-history");
   history.append(pluginElement("strong","","Recent plugin missions"));
   recentMissions.forEach(job=>{
    history.append(pluginElement("small","",job.status.toUpperCase()+" · "+job.title+" · "+job.id.slice(0,8)));
    if(job.status==="completed"&&job.result?.result){
     history.append(pluginElement("pre","plugin-mission-result",JSON.stringify(job.result.result,null,2)));
    }
    if(job.last_error)history.append(pluginElement("small","",job.last_error));
   });
   card.append(history);
  }
  const actions=pluginElement("div","plugin-action-row");
  const hasGrant=(plugin.capabilities||[]).some(cap=>cap.enabled!==false&&plugin.permissions?.[cap.capability_id]===true);
  const canEnable=!!plugin.runtime_available&&hasGrant;
  actions.append(pluginAction(plugin.status==="enabled"?"Disable":"Enable",button=>pluginMutation(
   button,
   ()=>api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(plugin.plugin_id)+"/"+(plugin.status==="enabled"?"disable":"enable"),{method:"POST"}),
   plugin.name+" "+(plugin.status==="enabled"?"disabled.":"enabled.")
  ),{disabled:plugin.status!=="enabled"&&!canEnable}));
  actions.append(pluginAction("Audit",button=>showPluginAudit(plugin.plugin_id,button)));
  actions.append(pluginAction("Uninstall",async button=>{
   if(!await inAppConfirm({title:"Uninstall workspace plugin",message:"Remove "+plugin.name+" from this workspace? Its workspace installation and grants will be removed. Registry metadata and audit history are retained.",confirmLabel:"Uninstall"}))return;
   await pluginMutation(button,()=>api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(plugin.plugin_id)+"/uninstall",{method:"POST"}),plugin.name+" uninstalled from this workspace.");
   await showPluginAudit(plugin.plugin_id);
  },{className:"danger"}));
  card.append(actions);list.append(card);
 });
}
async function showPluginAudit(pluginId,button){
 if(button)setBusy(button,true,"Loading…");
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(pluginId)+"/audit");
  const list=el("plugin-audit-list");list.replaceChildren();el("plugin-audit-heading").textContent="Audit · "+pluginId;
  if(!data.events?.length){list.append(pluginElement("p","muted","No audit events recorded for this plugin in this workspace."));return;}
  data.events.forEach(event=>{
   const row=pluginElement("div","plugin-audit-row");
   row.append(pluginElement("strong","",event.event_type.replaceAll("_"," ").toUpperCase()));
   row.append(pluginElement("small","",event.actor+" · "+new Date(event.created_at).toLocaleString()));
   row.append(pluginElement("pre","",JSON.stringify(event.details||{},null,2)));list.append(row);
  });
 }catch(error){notice("Plugin audit unavailable: "+error.message,"error");}
 finally{if(button)setBusy(button,false);}
}
let workspaceImageMeta=null,workspaceImageWorkspace="";
function clearWorkspaceImageEditor(){
 workspaceImageMeta=null;workspaceImageWorkspace=active;
 const input=el("workspace-image-input"),status=el("workspace-image-status"),host=el("workspace-image-editors");
 if(input)input.value="";
 const existing=el("workspace-image-existing");if(existing)existing.value="";
 if(status)status.textContent="No image selected for editing.";
 if(host){host.replaceChildren();host.append(pluginElement("p","muted","Upload an image to see trusted editor options for this workspace."));}
}
async function refreshSavedWorkspaceImages(){
 const select=el("workspace-image-existing");if(!select||!active)return;
 const workspaceAtStart=active,previous=select.value;
 select.replaceChildren();
 const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Choose a saved workspace image…";select.append(placeholder);
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(workspaceAtStart)+"/files");
  if(active!==workspaceAtStart)return;
  const images=(data.files||[]).filter(path=>/\.(?:bmp|png|jpe?g)$/i.test(path));
  for(const path of images){const option=document.createElement("option");option.value=path;option.textContent=path;select.append(option);}
  if(!images.length)placeholder.textContent="No saved images in this workspace yet";
  if(images.includes(previous))select.value=previous;
 }catch(error){placeholder.textContent="Could not load saved images";select.title=error.message;}
}
el("refresh-saved-workspace-images")?.addEventListener("click",refreshSavedWorkspaceImages);
el("workspace-image-existing")?.addEventListener("change",async event=>{
 const path=event.target.value;if(!path)return;
 if(!active||!apiConnected)return;
 workspaceImageWorkspace=active;workspaceImageMeta={path};
 const input=el("workspace-image-input");if(input)input.value="";
 await refreshWorkspaceImageEditors();
});
async function watchWorkspaceEditorMission(missionId,workspaceId){
 if(!missionId)return;
 const status=el("workspace-image-status");
 let delay=1500;
 while(true){
  if(active!==workspaceId)return;
  await new Promise(resolve=>setTimeout(resolve,delay));
  try{
   const data=await api("/api/v1/workspaces/"+encodeURIComponent(workspaceId)+"/missions/"+encodeURIComponent(missionId),{timeoutMs:15000});
   const mission=data.mission||{},state=String(mission.status||"").toLowerCase();
   if(status)status.textContent="Paint mission "+state+" · "+missionId.slice(0,8)+" · monitoring until completion";
   if(state==="completed"){
    const payload=mission.result||{},output=payload.result||{},path=output.editable_copy_path||output.result?.editable_copy_path;
    if(path){if(status)status.textContent="Paint completed · editable copy saved: "+path;await loadWorkspaceFiles(path);await refreshSavedWorkspaceImages();}
    else if(status)status.textContent="Paint mission completed. Refresh Workspace Files to inspect its result.";
    notice("Paint completed. The original image was preserved; its editable copy is saved in this workspace.");
    return;
   }
   if(["failed","cancelled","dead_letter"].includes(state)){
    const detail=safeMissionError(mission.last_error);
    const message="Paint mission "+state+". "+(detail?"Failure: "+detail:"Open Mission Control for the recorded failure details.");
    if(status)status.textContent=message;
    if(state==="failed"||state==="dead_letter")notice(message,"error");
    return;
   }
  }catch(error){
   if(status)status.textContent="Paint mission "+missionId.slice(0,8)+" remains saved. Status connection interrupted; retrying automatically: "+error.message;
  }
  delay=Math.min(15000,Math.round(delay*1.5));
 }
}
async function refreshWorkspaceImageEditors(){
 const host=el("workspace-image-editors"),status=el("workspace-image-status");
 if(!host||!status||!workspaceImageMeta||!active)return;
 if(workspaceImageWorkspace!==active){clearWorkspaceImageEditor();return;}
 host.replaceChildren();
 const dimensions=workspaceImageMeta.dimensions||{};
 status.textContent="Saved in this workspace: "+workspaceImageMeta.path+(dimensions.width&&dimensions.height?" · "+dimensions.width+" × "+dimensions.height:"");
 try{
  const [data,inventory]=await Promise.all([
   api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins"),
   api("/api/v1/local-tools/scan",{method:"POST",body:JSON.stringify({})})
  ]);
  const installed=data.plugins||[];
  const detectedNames=(inventory.tools||[]).map(item=>String(item.name||"").toLowerCase()+" "+String(item.path||"").toLowerCase());
  const editors=[
   {id:"sovereign.paint",name:"Microsoft Paint",match:/microsoft paint|mspaint|paint\.exe/,cap:"paint.open_workspace_image"},
   {id:"sovereign.gimp",name:"GIMP",match:/gimp/,cap:"gimp.open_workspace_image"},
   {id:"sovereign.krita",name:"Krita",match:/krita/,cap:"krita.open_workspace_image"}
  ];
  let readyCount=0;
  for(const editor of editors){
   const present=detectedNames.some(value=>editor.match.test(value));
   const plugin=installed.find(item=>item.plugin_id===editor.id);
   const cap=plugin?.capabilities?.find(item=>item.capability_id===editor.cap);
   const isEnabled=plugin?.status==="enabled";
   const granted=plugin?.permissions?.[editor.cap]===true;
   const trusted=!!cap?.runtime_available;
   const card=pluginElement("article","panel");
   card.append(pluginElement("h3","",editor.name));
   card.append(pluginElement("p","muted",!plugin?"Detected · not installed in this workspace":!isEnabled?"Installed but disabled":!trusted?"No trusted adapter available":!granted?"Permission not granted":present?"Detected · installed · enabled · permission granted":"Trusted adapter ready · app discovery did not confirm this installation; the adapter will verify the executable at launch"));
   if(plugin&&isEnabled&&trusted&&granted){
    readyCount++;
    card.append(pluginAction("Request approval to open editable copy",async button=>{
     if(workspaceImageWorkspace!==active||!workspaceImageMeta)return;
     setBusy(button,true,"Requesting…");
     try{
      const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(editor.id)+"/request-approval",{
       method:"POST",body:JSON.stringify({capability_id:editor.cap,payload:{path:workspaceImageMeta.path}})
      });
      notice(result.note||"Editor launch request submitted. Review it in Approvals.");
      if(status)status.textContent="Waiting for your approval in the Approval Centre.";
      await approvals();
     }catch(error){notice("Editor approval request failed: "+error.message,"error");}
     finally{setBusy(button,false);}
    },{className:"primary"}));
   }else if(present){
    card.append(pluginAction(plugin?"Set up editor":"Install trusted editor",async button=>{
     if(!await inAppConfirm({title:"Set up "+editor.name,message:"Install "+editor.name+" as a workspace plugin, grant its image-opening capability and enable it? This does not launch the editor. Each launch still requires a separate approval.",confirmLabel:"Install and enable"}))return;
     setBusy(button,true,"Setting up…");
     try{
      if(!plugin)await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(editor.id)+"/install",{method:"POST",body:JSON.stringify({config:{}})});
      await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(editor.id)+"/permissions/"+encodeURIComponent(editor.cap),{method:"PUT",body:JSON.stringify({granted:true,note:"Explicitly enabled for workspace image editing."})});
      await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins/"+encodeURIComponent(editor.id)+"/enable",{method:"POST",body:JSON.stringify({})});
      notice(editor.name+" is enabled for this workspace. Opening still requires approval.");
      await refreshWorkspaceImageEditors();
     }catch(error){notice("Editor setup failed: "+error.message,"error");}
     finally{setBusy(button,false);}
    }));
   }
   host.append(card);
  }
  if(!readyCount)host.prepend(pluginElement("p","muted","No editor is ready yet. Install and enable a trusted adapter. Detected applications alone are not executable."));
 }catch(error){host.textContent="Could not load workspace editor permissions: "+error.message;}
}
async function saveWorkspaceImage(){
 const input=el("workspace-image-input"),button=el("workspace-image-upload"),file=input?.files?.[0];
 if(!active||!apiConnected){notice("Connect the API and select a workspace first.","warning");return;}
 if(!file){notice("Choose an image file first.","warning");return;}
 if(!file.type.startsWith("image/")||file.size>25*1024*1024){notice("Choose a decodable image no larger than 25 MB. SVG and non-image files are not accepted.","warning");return;}
 const workspaceAtStart=active;
 setBusy(button,true,"Saving…");
 try{
  const response=await fetch(base.replace(/\/$/,"")+"/api/v1/workspaces/"+encodeURIComponent(workspaceAtStart)+"/images",{
   method:"POST",headers:{"Authorization":"Bearer "+token,"Content-Type":file.type||"application/octet-stream","X-File-Name":file.name},
   body:file,signal:AbortSignal.timeout(45000)
  });
  const result=await response.json().catch(()=>({detail:"Invalid upload response"}));
  if(!response.ok)throw Error(result.detail||("HTTP "+response.status));
  if(active!==workspaceAtStart)throw Error("Workspace changed during upload. The image was saved only to the original workspace; reselect that workspace to continue.");
  workspaceImageWorkspace=workspaceAtStart;workspaceImageMeta=result;
  await refreshSavedWorkspaceImages();
  const existing=el("workspace-image-existing");if(existing)existing.value=result.path;
  notice("Image converted to PNG and saved inside the active workspace. The original upload was not modified.");
  await refreshWorkspaceImageEditors();
 }catch(error){notice("Workspace image upload failed: "+error.message,"error");}
 finally{setBusy(button,false);}
}
el("workspace-image-upload")?.addEventListener("click",saveWorkspaceImage);
async function loadPlugins(){
 const registryList=el("plugin-registry-list"),installedList=el("plugin-installed-list");
 if(!registryList||!installedList)return;
 const label=el("plugin-workspace-label");
 if(!active){label.textContent="Select an active workspace before installing or changing plugins.";registryList.textContent="Connect the API to load the registry.";installedList.textContent="No active workspace selected.";return;}
 label.textContent="Managing plugins in "+(workspaces.find(item=>item.id===active)?.name||"the active workspace")+".";
 registryList.textContent="Loading registered plugins…";installedList.textContent="Loading workspace installations…";
 const path="/api/v1/workspaces/"+encodeURIComponent(active)+"/plugins";
 const [catalog,workspace,missionData]=await Promise.all([
  api("/api/v1/plugins"),api(path),
  api("/api/v1/workspaces/"+encodeURIComponent(active)+"/missions")
 ]);
 const registry=catalog.plugins||[],installed=workspace.plugins||[],missions=missionData.missions||[];
 const enriched=installed.map(item=>({...item,capabilities:(item.capabilities||[]).map(cap=>{
  const registered=registry.find(plugin=>plugin.plugin_id===item.plugin_id)?.capabilities?.find(value=>value.capability_id===cap.capability_id);
  return {...cap,enabled:registered?.enabled!==false};
 })}));
 renderPluginRegistry(registry,enriched);renderInstalledPlugins(enriched,missions);
}
el("refresh-plugins")?.addEventListener("click",()=>loadPlugins().catch(error=>notice(error.message,"error")));
async function registerPluginMetadata(event){
 event.preventDefault();
 const form=el("plugin-register-form"),button=form.querySelector('button[type="submit"]');
 let capabilities;
 try{capabilities=JSON.parse(el("plugin-capabilities").value||"[]");}
 catch(error){notice("Capabilities must be valid JSON: "+error.message,"error");return;}
 if(!Array.isArray(capabilities)){notice("Capabilities must be a JSON array.","warning");return;}
 const payload={
  plugin_id:el("plugin-id").value.trim(),
  name:el("plugin-name").value.trim(),
  version:el("plugin-version").value.trim(),
  source_type:el("plugin-source-type").value,
  source_uri:el("plugin-source-uri").value.trim()||null,
  capabilities,manifest:{}
 };
 setBusy(button,true,"Registering…");
 try{
  await api("/api/v1/plugins/register",{method:"POST",body:JSON.stringify(payload)});
  notice("Global plugin metadata registered. No code was downloaded or executed; install it separately in each workspace.");
  form.reset();el("plugin-version").value="1.0.0";
  el("plugin-capabilities").value='[{"capability_id":"example.read","execution_target":"local","risk_level":"low","contract":{}}]';
  await loadPlugins();
 }catch(error){notice("Plugin registration failed: "+error.message,"error");}
 finally{setBusy(button,false);}
}
el("plugin-register-form")?.addEventListener("submit",registerPluginMetadata);

async function approvals(){
 const d=await api("/api/v1/approvals"+(active?"?workspace_id="+encodeURIComponent(active):""));
 const count=d.approvals.length;el("approval-count").textContent=count;
 el("approval-heading").textContent=count?count+" action"+(count===1?"":"s")+" need your review":"Your approval centre is clear.";
 el("approval-subtitle").textContent=count?"Review each proposed step or plugin capability. Approval records the decision but does not execute the action.":"No pending actions in this workspace.";
 const list=el("approval-list");list.replaceChildren();
 if(!count){const empty=document.createElement("div");empty.className="approval-empty";const symbol=document.createElement("div");symbol.className="empty-symbol";symbol.textContent="◇";const heading=document.createElement("strong");heading.textContent="All quiet for now";const copy=document.createElement("p");copy.textContent="Sensitive plan steps and plugin capability requests will appear here with their workspace, purpose, risk and exact requested details.";empty.append(symbol,heading,copy);list.append(empty);return;}
 d.approvals.forEach(a=>{
  const pluginRequest=a.approval_type==="plugin_runtime";
  const card=document.createElement("article");card.className="approval-item";
  const heading=document.createElement("h3");heading.textContent=pluginRequest?"Plugin approval · "+a.plugin_name:a.task_title;
  const scope=document.createElement("small");scope.textContent=pluginRequest
   ?a.workspace_name+" · Plugin v"+a.plugin_version+" · "+a.risk_level.replaceAll("_"," ").toUpperCase()
   :a.workspace_name+" · Step "+a.step_number+" · "+a.permission_level.replaceAll("_"," ").toUpperCase();
  const action=document.createElement("p");action.textContent=pluginRequest?"Capability: "+a.capability_id:a.action;
  const description=document.createElement("p");description.textContent=a.task_description;
  const details=a.requested_details||{};
  let preview=null;
  if(pluginRequest){
   preview=document.createElement("pre");preview.className="approval-tool-preview";
   preview.textContent="Exact payload bound to this approval:\n"+JSON.stringify(details,null,2)+"\n\nExpires: "+a.expires_at;
  }else if(a.tool_name==="workspace.create_note"){
   preview=document.createElement("pre");preview.className="approval-tool-preview";
   preview.textContent="New local file: "+(details.filename||"unnamed.md")+"\n\n"+(details.content||"");
  }else if(a.tool_name==="workspace.read_file"){
   preview=document.createElement("pre");preview.className="approval-tool-preview";
   preview.textContent="Read-only file scope: "+(details.path||"unspecified");
  }
  const actions=document.createElement("div");actions.className="approval-actions";
  const reject=document.createElement("button");reject.type="button";reject.className="danger";reject.textContent="Reject";
  const approve=document.createElement("button");approve.type="button";approve.className="primary";approve.textContent=pluginRequest?"Approve request":"Approve step";
  reject.onclick=()=>decideApproval(a,false,reject);approve.onclick=()=>decideApproval(a,true,approve);
  actions.append(reject,approve);card.append(heading,scope,action,description);if(preview)card.append(preview);card.append(actions);list.append(card);
 });
}
async function decideApproval(item,approved,button){
 setBusy(button,true,approved?"Approving…":"Rejecting…");
 try{
  if(item.approval_type==="plugin_runtime"){
   const result=await api("/api/v1/workspaces/"+encodeURIComponent(item.workspace_id)+"/plugins/approvals/"+encodeURIComponent(item.approval_id)+"/decision",{method:"POST",body:JSON.stringify({approved,note:"Decision made in SovereignOS Approval Centre."})});
   const mission=result.mission;
   notice(approved?(mission?.id?"Plugin request approved. Mission "+mission.id.slice(0,8)+" was queued for execution.":"Plugin request approved; no mission was returned."):"Plugin request rejected. No action was executed.");
   if(approved&&mission?.id&&active===item.workspace_id&&["paint.open_workspace_image","gimp.open_workspace_image","krita.open_workspace_image"].includes(item.capability_id)){
    const path=item.requested_details?.path;
    if(path){workspaceImageWorkspace=active;workspaceImageMeta={path};if(result.worker_enabled){const status=el("workspace-image-status");if(status)status.textContent="Approved · editor mission queued. Waiting for the local worker…";watchWorkspaceEditorMission(mission.id,active);}else{const status=el("workspace-image-status");if(status)status.textContent="Approval saved · mission "+mission.id.slice(0,8)+" is queued. The worker is currently disabled; Sovereign will keep checking for a worker and report the final outcome.";watchWorkspaceEditorMission(mission.id,active);}}
   }
  }else{
   await api("/api/v1/workspaces/"+encodeURIComponent(item.workspace_id)+"/agent/tasks/"+encodeURIComponent(item.problem_id)+"/steps/"+encodeURIComponent(item.step_id)+"/decision",{method:"POST",body:JSON.stringify({approved,note:"Decision made in SovereignOS Approval Centre."})});
   notice(approved?"Step approved. No action has been executed.":"Step rejected and blocked.");
  }
  await approvals();await loadAgentTasks();
 }catch(error){
  await Promise.allSettled([approvals(),loadAgentTasks()]);
  const closedApproval=/approval was closed|task is (?:closed|already closed)|no longer awaiting approval|no longer pending/i.test(String(error.message||error));
  if(closedApproval){notice("This approval is no longer active because its task has closed. No action was executed. The approval list has been refreshed.","error");}
  else{notice("Approval decision failed: "+error.message,"error");}
  setBusy(button,false);
 }
}
let agentTasksLoading=false;let agentTasksRefreshRequested=false;
async function refreshMissionWorkerHealth(){
 const indicator=el("mission-worker-health");if(!indicator)return;
 try{
  const health=await api("/api/v1/mission-worker/health");
  if(!health.enabled){
   indicator.className="status-tag status-idle";
   indicator.textContent="WORKER DISABLED";
   indicator.title="The local API is available, but its durable mission worker is not enabled in this runtime.";
   return;
  }
  const state=String(health.state||"unknown").toLowerCase();
  const healthy=["running","healthy"].includes(state);
  indicator.className="status-tag "+(healthy?"status-safe":"status-warn");
  indicator.textContent="WORKER "+state.replaceAll("_"," ").toUpperCase();
  indicator.title=[
   "Cycles: "+(health.cycles??0),
   "Claimed: "+(health.claimed??0),
   "Completed: "+(health.completed??0),
   "Retryable: "+(health.retryable??0),
   "Failed: "+(health.failed??0),
   "Lease losses: "+(health.lease_losses??0),
   "Heartbeat failures: "+(health.heartbeat_failures??0),
   health.last_cycle_at?"Last cycle: "+health.last_cycle_at:"",
   health.last_error?"Last error: "+health.last_error:""
  ].filter(Boolean).join("\n");
 }catch(error){
  indicator.className="status-tag status-warn";
  indicator.textContent="WORKER STATUS UNAVAILABLE";
  indicator.title="Could not read mission worker health: "+error.message;
 }
}
async function openSavedLeaderReport(runId,button){
 const panel=el("agent-run-report");if(!panel||!active||!runId)return;
 panel.classList.remove("hidden");panel.replaceChildren();
 const loading=document.createElement("p");loading.className="muted";loading.textContent="Loading saved collaboration checkpoints…";panel.append(loading);
 setBusy(button,true,"Opening…");
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent-collaboration-runs/"+encodeURIComponent(runId));
  const run=data.run||{},checkpoints=data.checkpoints||[];
  panel.replaceChildren();
  const heading=document.createElement("h3");heading.textContent="Sovereign Lead · Saved mission report";
  const meta=document.createElement("p");meta.className="muted";
  meta.textContent=(run.task||"Saved mission")+" · "+String(run.status||"unknown").replaceAll("_"," ")+
   " · Updated "+String(run.updated_at||"time unavailable");
  panel.append(heading,meta);
  const leader=checkpoints.find(item=>item.stage==="leader_synthesis"&&item.status==="completed");
  if(leader){
   const report=document.createElement("div");report.className="leader-report-content";
   report.textContent=leader.result||"The Leader checkpoint completed without a report body.";
   panel.append(report);
  }else{
   const note=document.createElement("p");note.className="muted";
   note.textContent="A completed Leader synthesis is not saved for this mission yet. Check the mission status and its specialist checkpoints.";
   panel.append(note);
  }
  const evidence=document.createElement("p");evidence.className="muted";
  evidence.textContent=checkpoints.filter(item=>item.status==="completed").length+" completed checkpoints saved · "+
   checkpoints.filter(item=>item.stage==="proposals"&&item.status==="completed").length+" proposals · "+
   checkpoints.filter(item=>item.stage==="reviews"&&item.status==="completed").length+" peer reviews · "+
   checkpoints.filter(item=>item.stage==="responses"&&item.status==="completed").length+" direct responses.";
  panel.append(evidence);
 }catch(error){
  panel.replaceChildren();const note=document.createElement("p");note.textContent="Saved report could not be opened: "+error.message;panel.append(note);
 }finally{setBusy(button,false);}
}
async function loadCollaborationHistory(){
 const host=el("agent-run-history");if(!host||!active)return;
 try{
  const data=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent-collaboration-runs?limit=20");
  host.replaceChildren();
  const runs=data.runs||[];
  if(!runs.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No saved collaboration missions in this workspace yet.";host.append(empty);return;}
  runs.forEach(run=>{
   const card=document.createElement("article");card.className="agent-task-card";
   const heading=document.createElement("h3");heading.textContent=run.task||"Untitled collaboration mission";
   const status=document.createElement("span");status.className="status-tag "+(run.status==="completed"?"status-safe":["failed","retryable"].includes(run.status)?"status-warn":"status-idle");
   status.textContent=String(run.status||"unknown").replaceAll("_"," ").toUpperCase();
   const meta=document.createElement("p");meta.className="muted";
   meta.textContent=String(run.current_stage||"stage unavailable").replaceAll("_"," ")+" · "+String(run.attempts||0)+" attempts · "+String(run.updated_at||"time unavailable");
   card.append(heading,status,meta);
   if(run.status==="completed"){
    const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Open Leader report";
    button.dataset.runId=String(run.id||"");button.disabled=!run.id;
    card.append(button);
    if(run.deliverable?.path){
     const fileButton=document.createElement("button");fileButton.type="button";fileButton.className="secondary";
     fileButton.textContent="Open exact saved deliverable ↗";
     fileButton.onclick=()=>{requestedWorkspaceFile=run.deliverable.path;launchRequestedWorkspaceFile=false;view("files");};
     card.append(fileButton);
    }
   }
   host.append(card);
  });
 }catch(error){host.textContent="Saved collaboration history unavailable: "+error.message;}
}
el("refresh-agent-history")?.addEventListener("click",loadCollaborationHistory);
el("agent-run-history")?.addEventListener("click",event=>{
 const button=event.target.closest("button[data-run-id]");if(!button)return;
 openSavedLeaderReport(button.dataset.runId,button);
});
async function loadAgentTasks(){
 const list=el("agent-task-list");if(!list||!active)return;
 if(agentTasksLoading){agentTasksRefreshRequested=true;return;}
 agentTasksLoading=true;
 try{
  refreshMissionWorkerHealth();
  const workspacePath="/api/v1/workspaces/"+encodeURIComponent(active);
  const [data,missionData]=await Promise.all([
   api(workspacePath+"/agent/tasks"),
   api(workspacePath+"/missions")
  ]);
  const missions=missionData.missions||[];
  list.replaceChildren();
  if(!data.tasks.length){const empty=document.createElement("p");empty.className="muted";empty.textContent="No agent plans in this workspace yet. Give SovereignOS a goal above to create the first plan.";list.append(empty);}
  data.tasks.forEach(entry=>{
   const card=document.createElement("article");card.className="agent-task-card";
   const heading=document.createElement("h3");heading.textContent=entry.task.title;
   const status=document.createElement("span");status.className="status-tag "+(entry.task.status==="completed"?"status-safe":entry.task.status==="awaiting_approval"?"status-warn":"status-idle");status.textContent=entry.task.status.replaceAll("_"," ").toUpperCase();
   const description=document.createElement("p");description.textContent=entry.task.description;
   const verifiedCount=entry.steps.filter(step=>step.status==="verified").length;
   const approvalCount=entry.steps.filter(step=>step.status==="awaiting_approval").length;
   const failedCount=entry.steps.filter(step=>["failed","blocked"].includes(step.status)).length;
   const progress=document.createElement("p");progress.className="muted agent-task-progress";
   progress.textContent=verifiedCount+" of "+entry.steps.length+" steps verified"+
    (approvalCount?" · "+approvalCount+" awaiting your approval":"")+
    (failedCount?" · "+failedCount+" blocked or failed":"");
   const specs=entry.tool_specs||[];
   const taskMissions=missions.filter(job=>job.payload?.problem_id===entry.task.id);
   const steps=document.createElement("ol");steps.className="agent-step-list";
   entry.steps.forEach(step=>{
    const item=document.createElement("li");const action=document.createElement("span");action.textContent=step.action;
    const spec=specs.find(value=>value.step_id===step.id);
    const mission=taskMissions.find(value=>value.payload?.step_id===step.id);
    const meta=document.createElement("small");
    meta.textContent=step.permission_level.replaceAll("_"," ")+" · "+step.status.replaceAll("_"," ")+(spec?" · "+spec.tool_name:"")+(mission?" · mission "+mission.status.replaceAll("_"," "):"");
    item.append(action,meta);steps.append(item);
   });
   card.append(heading,status,progress);
   const meter=document.createElement("div");meter.className="agent-progress-track";meter.setAttribute("role","progressbar");meter.setAttribute("aria-label","Verified mission steps");meter.setAttribute("aria-valuemin","0");meter.setAttribute("aria-valuemax",String(entry.steps.length));meter.setAttribute("aria-valuenow",String(verifiedCount));
   const meterFill=document.createElement("span");meterFill.className="agent-progress-fill";meterFill.style.width=(entry.steps.length?Math.round(verifiedCount/entry.steps.length*100):0)+"%";meter.append(meterFill);card.append(meter);
   const detailPanel=document.createElement("details");detailPanel.className="agent-task-details";
   const detailSummary=document.createElement("summary");detailSummary.textContent="Mission details · "+entry.steps.length+" steps";
   detailPanel.append(detailSummary,description,steps);card.append(detailPanel);
   const taskDeliverables=entry.deliverables||[];
   if(verifiedCount>0){
    const deliverables=document.createElement("section");deliverables.className="agent-deliverables";
    const deliverableTitle=document.createElement("strong");deliverableTitle.textContent="Verified work · task outputs";
    deliverables.append(deliverableTitle);
    if(taskDeliverables.length){
     const outputList=document.createElement("ul");outputList.className="agent-deliverable-list";
     taskDeliverables.forEach(output=>{
      const outputItem=document.createElement("li");
      const outputName=document.createElement("strong");outputName.textContent=output.path;
      const outputMeta=document.createElement("small");outputMeta.textContent=(output.bytes==null?"File output":"File output · "+output.bytes+" bytes")+" · "+(output.verified?"read-back verified":"verification needs review");
      const openOutput=document.createElement("button");openOutput.type="button";openOutput.className="secondary";openOutput.textContent="Open this output";
      openOutput.onclick=()=>{requestedWorkspaceFile=output.path;launchRequestedWorkspaceFile=true;view("files");};
      outputItem.append(outputName,outputMeta,openOutput);
      if(output.verification_evidence){
       const evidence=document.createElement("small");evidence.textContent="Evidence: "+output.verification_evidence;outputItem.append(evidence);
      }
      outputList.append(outputItem);
     });
     deliverables.append(outputList);
    }else{
     const deliverableNote=document.createElement("p");deliverableNote.className="muted";
     deliverableNote.textContent="Verified steps exist, but this task has no verified file-producing output.";
     deliverables.append(deliverableNote);
    }
    const openFiles=document.createElement("button");openFiles.type="button";openFiles.className="secondary";openFiles.textContent="Open workspace files ↗";
    openFiles.textContent=taskDeliverables[0]?.path?"Open latest output in Workspace Files ↗":"Open Workspace Files ↗";
    openFiles.onclick=()=>{
     const firstOutput=taskDeliverables.find(item=>item.path);
     if(firstOutput){requestedWorkspaceFile=firstOutput.path;launchRequestedWorkspaceFile=false;}
     view("files");
    };
    deliverables.append(openFiles);detailPanel.append(deliverables);
   }
   const activity=entry.activity||[];
   if(activity.length){
    const activitySection=document.createElement("section");activitySection.className="agent-activity";
    const activityHeading=document.createElement("h4");activityHeading.textContent="Task activity";
    const activityList=document.createElement("ol");activityList.className="agent-activity-list";
    activity.slice(-8).forEach(event=>{
     const item=document.createElement("li");
     const label=document.createElement("strong");
     let summary=event.event_type.replaceAll("_"," ");
     if(event.event_type==="task_created")summary="Task created";
     else if(event.event_type==="status_changed")summary="Status: "+(event.from_status||"unknown")+" → "+(event.to_status||"unknown");
     else if(event.source==="approval")summary="Approval decision: "+event.event_type.replace("approval_","");
     else if(event.event_type==="tool_run")summary="Tool run: "+(event.detail||"tool")+" · "+(event.to_status||"");
     else if(event.event_type==="verification")summary="Verification: "+(event.detail||"criterion")+" · "+(event.to_status||"");
     else if(event.event_type==="agent_execution")summary="Agent execution: "+(event.detail||"tool")+" · "+(event.to_status||"");
     label.textContent=summary;
     const meta=document.createElement("small");
     const when=event.created_at?new Date(event.created_at).toLocaleString():"";
     const details=[when];
     if(event.event_type==="verification"){
      if(event.method)details.push("Method: "+event.method);
      if(event.evidence_reference)details.push("Evidence: "+event.evidence_reference);
     }else if(event.event_type==="tool_run"&&event.output_summary){
      details.push(event.output_summary);
     }else if(event.detail&&event.source!=="task"&&event.source!=="tool_run"&&event.source!=="execution_receipt"){
      details.push(event.detail);
     }
     meta.textContent=details.filter(Boolean).join(" · ");
     item.append(label,meta);activityList.append(item);
    });
    activitySection.append(activityHeading,activityList);detailPanel.append(activitySection);
   }
   const nextStep=entry.steps.find((step,index)=>{
    if(entry.steps.slice(0,index).some(previous=>previous.status!=="verified"))return false;
    const spec=specs.find(value=>value.step_id===step.id);
    const mission=taskMissions.find(value=>value.payload?.step_id===step.id);
    const ready=(step.status==="planned"&&step.permission_level==="read_only")||step.status==="approved";
    return !!spec&&ready&&!mission;
   });
   if(nextStep&&!["blocked","failed","completed","cancelled"].includes(entry.task.status)){
    const run=document.createElement("button");run.type="button";run.className="primary";run.textContent="Execute / continue mission ↗";
    run.onclick=()=>runAgentStep(entry.task.id,nextStep.id,run);card.append(run);

    const scheduleToggle=document.createElement("button");scheduleToggle.type="button";scheduleToggle.className="secondary";
    scheduleToggle.textContent="Schedule this step";scheduleToggle.setAttribute("aria-expanded","false");
    const scheduleForm=document.createElement("form");scheduleForm.className="agent-schedule-form hidden";
    const scheduleLabel=document.createElement("label");scheduleLabel.textContent="Run at (your local time)";
    const scheduleTime=document.createElement("input");scheduleTime.type="datetime-local";scheduleTime.required=true;scheduleTime.step="60";
    const minTime=new Date(Date.now()+2*60*1000);minTime.setSeconds(0,0);
    const pad=value=>String(value).padStart(2,"0");
    scheduleTime.min=minTime.getFullYear()+"-"+pad(minTime.getMonth()+1)+"-"+pad(minTime.getDate())+"T"+pad(minTime.getHours())+":"+pad(minTime.getMinutes());
    scheduleLabel.append(scheduleTime);
    const zoneLabel=document.createElement("small");zoneLabel.className="muted";
    const localZone=Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC";
    zoneLabel.textContent="Timezone: "+localZone+". The saved time is checked against this IANA timezone.";
    const submit=document.createElement("button");submit.type="submit";submit.className="primary";submit.textContent="Save schedule";
    const cancel=document.createElement("button");cancel.type="button";cancel.className="secondary";cancel.textContent="Close";
    cancel.onclick=()=>{scheduleForm.classList.add("hidden");scheduleToggle.setAttribute("aria-expanded","false");};
    scheduleForm.append(scheduleLabel,zoneLabel,submit,cancel);
    scheduleToggle.onclick=()=>{const opening=scheduleForm.classList.contains("hidden");scheduleForm.classList.toggle("hidden",!opening);scheduleToggle.setAttribute("aria-expanded",String(opening));if(opening)scheduleTime.focus();};
    scheduleForm.addEventListener("submit",event=>{event.preventDefault();createScheduledAgentStep(entry.task,nextStep,scheduleTime,localZone,submit);});
    detailPanel.append(scheduleToggle,scheduleForm);
   }
   if(!["completed","cancelled"].includes(entry.task.status)){
    const cancel=document.createElement("button");cancel.type="button";cancel.className="agent-cancel";cancel.textContent="Cancel task";
    cancel.onclick=()=>cancelAgentTask(entry.task.id,cancel);detailPanel.append(cancel);
   }
   list.append(card);
  });
  const pluginMissions=missions.filter(job=>job.payload?.kind==="plugin_runtime_invocation");
  if(pluginMissions.length){
   const panel=document.createElement("section");panel.className="agent-task-card plugin-agent-missions";
   const heading=document.createElement("h3");heading.textContent="Workspace plugin missions";
   const detail=document.createElement("p");detail.className="muted";detail.textContent="Low-risk plugin actions and human-approved plugin work appear here alongside agent plans.";
   const items=document.createElement("ol");items.className="agent-activity-list";
   pluginMissions.slice(-12).reverse().forEach(job=>{
    const item=document.createElement("li");
    const label=document.createElement("strong");label.textContent=(job.payload?.plugin_id||"Plugin")+" · "+(job.payload?.capability_id||"Capability");
    const meta=document.createElement("small");meta.textContent=job.status.replaceAll("_"," ").toUpperCase()+" · "+(job.title||"Plugin mission")+" · "+job.id.slice(0,8);
    item.append(label,meta);
    if(job.status==="completed"&&job.result?.result){
     const output=document.createElement("pre");output.className="plugin-mission-result";output.textContent=JSON.stringify(job.result.result,null,2);item.append(output);
    }
    if(job.last_error){const error=document.createElement("small");error.textContent=job.last_error;item.append(error);}
    items.append(item);
   });
   panel.append(heading,detail,items);list.append(panel);
  }
 }catch(error){list.textContent="Agent task list unavailable: "+error.message;}
 finally{
  agentTasksLoading=false;
  if(agentTasksRefreshRequested){agentTasksRefreshRequested=false;Promise.resolve().then(loadAgentTasks);}
 }
}
function localDateTimeToOffsetIso(value){
 const date=new Date(value);
 if(Number.isNaN(date.getTime()))throw Error("Choose a valid local date and time.");
 const pad=number=>String(number).padStart(2,"0");
 const localStamp=date.getFullYear()+"-"+pad(date.getMonth()+1)+"-"+pad(date.getDate())+"T"+pad(date.getHours())+":"+pad(date.getMinutes());
 if(localStamp!==value.slice(0,16)){
  throw Error("That local time does not exist because of a daylight-saving clock change. Choose another time.");
 }
 const offset=-date.getTimezoneOffset(),sign=offset>=0?"+":"-",absolute=Math.abs(offset);
 return localStamp+sign+pad(Math.floor(absolute/60))+":"+pad(absolute%60);
}
async function createScheduledAgentStep(task,step,timeInput,timezoneName,button){
 if(!active||!task?.id||!step?.id)return;
 const feedback=el("agent-plan-feedback");
 setBusy(button,true,"Saving schedule…");
 try{
  const runAt=localDateTimeToOffsetIso(timeInput.value);
  const idempotencyKey=(globalThis.crypto?.randomUUID?.()||("scheduled-agent-step:"+task.id+":"+step.id+":"+Date.now()));
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/mission-schedules",{
   method:"POST",
   body:JSON.stringify({
    title:(task.title+": "+step.action).slice(0,240),
    payload:{kind:"registered_agent_step",problem_id:task.id,step_id:step.id},
    run_at:runAt,timezone_name:timezoneName,priority:0,max_attempts:1,idempotency_key:idempotencyKey
   })
  });
  const schedule=result.schedule;
  feedback.textContent="Scheduled "+(schedule.title||"task step")+" for "+schedule.run_at_utc+" ("+schedule.timezone_name+"). The worker rechecks workspace and approval state at dispatch.";
  notice("Registered task step scheduled.");
  await Promise.all([loadAgentTasks(),loadWorkspaceBriefing()]);
 }catch(error){
  feedback.textContent="Could not schedule this step: "+error.message;
  notice("Mission schedule was not saved: "+error.message,"error");
 }finally{setBusy(button,false);}
}
async function runAgentStep(taskId,stepId,button){
 const feedback=el("agent-plan-feedback"),output=el("agent-tool-result");
 setBusy(button,true,"Queueing mission…");
 try{
  const path="/api/v1/workspaces/"+encodeURIComponent(active)+"/agent/tasks/"+encodeURIComponent(taskId)+"/steps/"+encodeURIComponent(stepId)+"/enqueue";
  const result=await api(path,{method:"POST",body:JSON.stringify({})});
  const mission=result.mission;
  const workerEnabled=!!result.worker_enabled;
  feedback.textContent=workerEnabled
   ? "Mission "+mission.id.slice(0,8)+" is "+mission.status+". It is saved in the durable queue and the mission worker is enabled; approved safe steps can continue in the background."
   : "Mission "+mission.id.slice(0,8)+" is saved as "+mission.status+". The mission worker is disabled, so it will wait in the durable queue until the desktop/API worker is enabled. It has not started executing.";
  output.textContent="MISSION "+mission.id+"\nStatus: "+mission.status+"\nWorker: "+(workerEnabled?"enabled":"disabled — waiting in queue")+"\nWorkspace: "+(workspaces.find(w=>w.id===active)?.name||active)+"\nThe browser can disconnect without cancelling this saved mission.";
  output.classList.remove("hidden");
  await loadAgentTasks();
  notice(workerEnabled?"Registered agent mission queued. The mission worker is enabled.":"Mission saved safely, but the worker is disabled; execution is waiting.",workerEnabled?"info":"warning");
 }catch(error){
  feedback.textContent="Mission could not be queued: "+error.message;
  notice("Mission enqueue failed: "+error.message,"error");
 }finally{setBusy(button,false);}
}
async function cancelAgentTask(taskId,button){
 setBusy(button,true,"Cancelling…");
 try{
  await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent/tasks/"+encodeURIComponent(taskId)+"/cancel",{method:"POST"});
  el("agent-plan-feedback").textContent="Task cancelled. Pending approvals and future tool steps are closed.";
  await loadAgentTasks();await approvals();
  notice("Agent task cancelled. No further steps can run.");
 }catch(error){notice("Task could not be cancelled: "+error.message,"error");setBusy(button,false);}
}
function showAgentOutcomeQuestions(goal,questions){
 const host=el("agent-intake-questions");if(!host)return;
 host.replaceChildren();host.classList.remove("hidden");
 const heading=document.createElement("h3");heading.textContent="A little more context";
 const intro=document.createElement("p");intro.textContent="Sovereign needs these details to recommend the right outcome. No mission or tool steps have been saved yet.";
 host.append(heading,intro);
 const fields=[];
 questions.forEach((question,index)=>{
  const label=document.createElement("label");label.className="agent-intake-question";
  const title=document.createElement("span");title.textContent=question;
  const input=document.createElement("textarea");input.rows=2;input.maxLength=800;input.placeholder="Your answer…";
  label.append(title,input);host.append(label);fields.push(input);
 });
 const actions=document.createElement("div");actions.className="agent-intake-actions";
 const submit=document.createElement("button");submit.type="button";submit.className="primary";submit.textContent="Continue planning ↗";
 submit.onclick=()=>{
  const answers=fields.map((field,index)=>({question:questions[index],answer:field.value.trim()}));
  if(answers.some(item=>!item.answer)){el("agent-plan-feedback").textContent="Please answer each essential question, or refine the goal to remove the missing requirement.";return;}
  const additions=answers.map(item=>"Sovereign asked: "+item.question+"\nMy answer: "+item.answer).join("\n\n");
  el("agent-goal").value=goal+"\n\nOutcome interview:\n"+additions;
  host.classList.add("hidden");createAgentPlan();
 };
 actions.append(submit);host.append(actions);
 host.scrollIntoView({behavior:"smooth",block:"nearest"});
}
function collaborationFailureMessage(value){
 const detail=String(value||"").trim();
 if(!detail)return "The unfinished stages can be resumed after checking Model health.";
 if(/ModelRoutingError|No model returned a usable response|configured model candidates/i.test(detail)){
  return "No available model completed this stage. Sovereign saved completed checkpoints and paused safely. Check Model health, select a verified Specialist team, then resume the unfinished stages. No unverified work was marked complete.";
 }
 return detail.replace(/\s+/g," ").slice(0,420);
}
function offerAgentPlanExecution(taskId){
 const host=el("agent-plan-actions");if(!host)return;
 host.replaceChildren();
 const button=document.createElement("button");button.type="button";button.className="primary";
 button.textContent="Execute saved plan ↗";
 button.onclick=async()=>{
  setBusy(button,true,"Checking saved plan…");
  try{
   const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent/tasks");
   const entry=(result.tasks||[]).find(item=>item.task?.id===taskId);
   if(!entry)throw Error("The saved task was not found in this workspace. Refresh Agent Collaboration and try again.");
   const steps=entry.steps||[];
   const nextIndex=steps.findIndex(step=>!["verified","cancelled","failed","blocked"].includes(step.status));
   if(nextIndex<0){
    notice("Every saved plan step is already verified or closed. No duplicate work was queued.","info");
    await loadAgentTasks();return;
   }
   if(steps.slice(0,nextIndex).some(step=>step.status!=="verified")){
    throw Error("The previous plan step must be verified before the next step can run.");
   }
   const step=steps[nextIndex];
   if(step.status==="awaiting_approval"){
    notice("The next plan step is waiting for your approval. Review it in Approvals; execution has not started.","warning");
    await approvals();return;
   }
   if(!((step.status==="planned"&&step.permission_level==="read_only")||step.status==="approved")){
    throw Error("The next plan step is not ready to execute (current status: "+step.status+").");
   }
   const spec=(entry.tool_specs||[]).find(item=>item.step_id===step.id);
   if(!spec){
    notice("The next plan step has no registered tool. It cannot be executed automatically; the plan needs a supported tool mapping.","warning");
    return;
   }
   await runAgentStep(taskId,step.id,button);
  }catch(error){
   el("agent-plan-feedback").textContent="Saved plan execution did not start: "+error.message;
   notice("Saved plan execution was not queued: "+error.message,"error");
  }finally{setBusy(button,false);}
 };
 const note=document.createElement("small");note.className="muted";
 note.textContent="The durable worker executes registered steps in order, verifies each result and pauses for approval or unsupported tools. Council discussion is review, not proof of execution.";
 host.append(button,note);
}
async function createAgentPlan(){
 const field=el("agent-goal"),button=el("agent-plan-button"),feedback=el("agent-plan-feedback"),goal=field.value.trim();
 if(goal.length<10){feedback.textContent="Describe the goal in at least 10 characters.";return;}
 if(!apiConnected||!active){feedback.textContent="Connect the local API and choose a workspace first.";return;}
 if(!routerData?.providers?.length){feedback.textContent="No model is configured. Check Model health first.";return;}
 const eligibleCloud=(routerData.providers||[]).filter(p=>p.runtime==="cloud");
 const eligibleLocal=(routerData.providers||[]).filter(p=>p.runtime==="local");
 const cloudRequired=eligibleCloud.length>0&&eligibleLocal.length===0;
 const approvalKey=active+"|agent-planner|"+eligibleCloud.map(p=>p.provider+"|"+p.model).sort().join(";");
 if(cloudRequired&&cloudSessionApproval!==approvalKey){
  if(!await inAppConfirm({title:"External AI planning",message:"Your goal and workspace name may be sent to these configured cloud models for planning: "+eligibleCloud.map(p=>p.provider+" · "+p.model).join(", ")+". This includes every provider in your configured model order. Do not include passwords, identity documents, financial records or confidential material. Allow cloud planning for this workspace session?",confirmLabel:"Allow cloud planning"}))return;
  cloudSessionApproval=approvalKey;
 }
 setBusy(button,true,"Planning…");feedback.textContent="Sovereign is structuring the goal into a workspace-specific mission. Nothing is being executed yet.";
 try{
  const allowCloudProcessing=cloudRequired&&cloudSessionApproval===approvalKey;
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/agent/plan",{method:"POST",body:JSON.stringify({goal,allow_cloud_processing:allowCloudProcessing}),timeoutMs:90000});
  if(result.status==="needs_clarification"){
   feedback.textContent="Sovereign needs a little more context before it can make a sound mission. No task or tool steps were saved.";
   showAgentOutcomeQuestions(goal,result.questions||[]);return;
  }
  el("agent-intake-questions")?.classList.add("hidden");
  feedback.textContent="Mission saved · "+result.steps.length+" ordered steps. Execution starts only when the durable worker confirms it.";
  offerAgentPlanExecution(result.task.id);
  await loadAgentTasks();await approvals();
  notice("Mission saved. The Executor is ready to dispatch the next registered step.");
 }catch(error){feedback.textContent="Mission creation failed: "+error.message;notice("Mission creation failed: "+error.message,"error");}
 finally{setBusy(button,false);}
}
function cleanAssistantText(value){return String(value??"").replace(/\r\n?/g,"\n").replace(/\u00a0/g," ").replace(/^[\x60]{3}[\w-]*\s*$/gm,"").replace(/!\[([^\]]*)\]\([^)]+\)/g,"$1").replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g,"$1 ($2)").replace(/[\x60]([^\x60]+)[\x60]/g,"$1").replace(/^\s{0,3}#{1,6}\s+/gm,"").replace(/^\s*>\s?/gm,"").replace(/^\s*[-*+]\s+/gm,"• ").replace(/^\s*[-*_]{3,}\s*$/gm,"").replace(/\*\*(.*?)\*\*/g,"$1").replace(/__(.*?)__/g,"$1").replace(/(?<!\w)\*(.*?)\*(?!\w)/g,"$1").replace(/(?<!\w)_(.*?)_(?!\w)/g,"$1").replace(/[ \t]+\n/g,"\n").replace(/\n{3,}/g,"\n\n").trim();}
function speechText(value){let text=cleanAssistantText(value);const urls=[];text=text.replace(/\b(?:https?:\/\/|www\.)[^\s<>]+/gi,match=>{const url=match.replace(/[),.;!?]+$/,"");urls.push(url);return " URLTOKEN"+(urls.length-1)+" ";});text=text.replace(/[#*_~>|{}\[\]]/g," ").replace(/[•▪◦]/g," ").replace(/\s*[-–—]{2,}\s*/g,". ").replace(/\s+/g," ").trim();return text.replace(/URLTOKEN(\d+)/g,(_,index)=>urls[Number(index)]||"");}
function safePreviewUrl(value){
 try{const url=new URL(value,location.href);if(!["http:","https:"].includes(url.protocol)||url.username||url.password)return "";return url.href;}
 catch(error){return "";}
}
function safeUserImageSource(value){
 const source=String(value??"");
 if(/^data:image\/(?:png|jpeg|webp);base64,/i.test(source))return source;
 return safePreviewUrl(source);
}
function markdownCells(line){
 let value=line.trim();if(value.startsWith("|"))value=value.slice(1);if(value.endsWith("|"))value=value.slice(0,-1);
 return value.split("|").map(cell=>cell.trim());
}
function isMarkdownTableRule(line){
 const cells=markdownCells(line);
 return cells.length>0&&cells.every(cell=>/^:?-{3,}:?$/.test(cell));
}
function appendMarkdownInline(parent,value){
 const source=String(value??"");
 const pattern=/(!\[([^\]]*)\]\((https?:\/\/[^)\s]+)\)|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|(\x60[^\x60]+\x60)|\*\*(.+?)\*\*|~~(.+?)~~|(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*))/g;
 let cursor=0,match;
 while((match=pattern.exec(source))){
  if(match.index>cursor)parent.append(document.createTextNode(source.slice(cursor,match.index)));
  if(match[2]!==undefined){
   const url=safePreviewUrl(match[3]);
   if(url){const img=document.createElement("img");img.className="assistant-image";img.src=url;img.alt=match[2]||"Sovereign illustration";img.loading="lazy";img.referrerPolicy="no-referrer";parent.append(img);}
   else parent.append(document.createTextNode(match[0]));
  }else if(match[4]!==undefined){
   const url=safePreviewUrl(match[5]);
   if(url){
    if(/\.(mp4|webm|ogg)(?:$|[?#])/i.test(url)){
     const video=document.createElement("video");video.className="assistant-video";video.controls=true;video.preload="metadata";video.src=url;parent.append(video);
    }else{
     const link=document.createElement("a");link.href=url;link.target="_blank";link.rel="noopener noreferrer";link.textContent=match[4];parent.append(link);
    }
   }else parent.append(document.createTextNode(match[0]));
  }else if(match[6]){
   const code=document.createElement("code");code.textContent=match[6].slice(1,-1);parent.append(code);
  }else if(match[7]!==undefined){
   const strong=document.createElement("strong");strong.textContent=match[7];parent.append(strong);
  }else if(match[8]!==undefined){
   const strike=document.createElement("del");strike.textContent=match[8];parent.append(strike);
  }else if(match[9]!==undefined){
   const italic=document.createElement("em");italic.textContent=match[9];parent.append(italic);
  }
  cursor=pattern.lastIndex;
 }
 if(cursor<source.length)parent.append(document.createTextNode(source.slice(cursor)));
}
function renderAssistantMarkdown(container,source){
 container.replaceChildren();
 const lines=String(source??"").replace(/\r\n?/g,"\n").split("\n");
 let index=0;
 const isBlockStart=(line,next)=>/^\x60{3}/.test(line)||/^#{1,6}\s/.test(line)||/^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(line)||/^\s*>/.test(line)||/^\s*(?:---+|___+|\*\*\*+)\s*$/.test(line)||(line.trim().startsWith("|")&&next!==undefined&&isMarkdownTableRule(next));
 while(index<lines.length){
  const line=lines[index];
  if(!line.trim()){index++;continue;}
  if(line.startsWith("\x60\x60\x60")){
   const language=line.slice(3).trim();const codeLines=[];index++;
   while(index<lines.length&&!lines[index].startsWith("\x60\x60\x60")){codeLines.push(lines[index]);index++;}
   if(index<lines.length)index++;
   const wrap=document.createElement("div");wrap.className="chat-code-block";
   const header=document.createElement("div");header.className="chat-code-header";
   const lang=document.createElement("span");lang.textContent=language||"CODE";
   const copy=document.createElement("button");copy.type="button";copy.textContent="Copy code";copy.onclick=()=>copyMessageText(codeLines.join("\n"));
   header.append(lang,copy);
   const pre=document.createElement("pre");const code=document.createElement("code");code.textContent=codeLines.join("\n");pre.append(code);
   wrap.append(header,pre);container.append(wrap);continue;
  }
  if(line.trim().startsWith("|")&&index+1<lines.length&&isMarkdownTableRule(lines[index+1])){
   const headers=markdownCells(line);index+=2;
   const table=document.createElement("table");table.className="chat-table";
   const thead=document.createElement("thead"),headRow=document.createElement("tr");
   headers.forEach(value=>{const cell=document.createElement("th");appendMarkdownInline(cell,value);headRow.append(cell);});
   thead.append(headRow);table.append(thead);
   const body=document.createElement("tbody");
   while(index<lines.length&&lines[index].trim().startsWith("|")){
    const values=markdownCells(lines[index]);const row=document.createElement("tr");
    headers.forEach((_,cellIndex)=>{const cell=document.createElement("td");appendMarkdownInline(cell,values[cellIndex]||"");row.append(cell);});
    body.append(row);index++;
   }
   table.append(body);const wrap=document.createElement("div");wrap.className="chat-table-wrap";wrap.append(table);container.append(wrap);continue;
  }
  const heading=line.match(/^(#{1,6})\s+(.+)$/);
  if(heading){const node=document.createElement("h"+Math.min(4,heading[1].length+1));appendMarkdownInline(node,heading[2]);container.append(node);index++;continue;}
  if(/^\s*(?:---+|___+|\*\*\*+)\s*$/.test(line)){container.append(document.createElement("hr"));index++;continue;}
  if(/^\s*>/.test(line)){
   const quote=document.createElement("blockquote");
   while(index<lines.length&&/^\s*>/.test(lines[index])){const p=document.createElement("p");appendMarkdownInline(p,lines[index].replace(/^\s*>\s?/,""));quote.append(p);index++;}
   container.append(quote);continue;
  }
  const unordered=line.match(/^\s*[-*+]\s+(.+)$/),ordered=line.match(/^\s*\d+[.)]\s+(.+)$/);
  if(unordered||ordered){
   const list=document.createElement(ordered?"ol":"ul");
   while(index<lines.length){
    const item=lines[index].match(ordered?/^\s*\d+[.)]\s+(.+)$/:/^\s*[-*+]\s+(.+)$/);
    if(!item)break;const li=document.createElement("li");appendMarkdownInline(li,item[1]);list.append(li);index++;
   }
   container.append(list);continue;
  }
  const paragraph=[];
  while(index<lines.length&&lines[index].trim()&&!isBlockStart(lines[index],lines[index+1])){paragraph.push(lines[index]);index++;}
  if(!paragraph.length){paragraph.push(lines[index]);index++;}
  const p=document.createElement("p");paragraph.forEach((part,i)=>{if(i)p.append(document.createElement("br"));appendMarkdownInline(p,part);});container.append(p);
 }
}
async function copyMessageText(value){
 const text=String(value??"");
 try{
  if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);notice("Copied to clipboard.");return;}
  const field=document.createElement("textarea");field.value=text;field.style.position="fixed";field.style.opacity="0";document.body.append(field);field.select();
  const copied=document.execCommand("copy");field.remove();if(!copied)throw Error("Clipboard access is unavailable.");notice("Copied to clipboard.");
 }catch(error){notice("Could not copy this text. Select it and copy manually.", "warning");}
}
function addBubble(role,text,images=[]){
 const box=el("messages");const welcome=box.querySelector(".chat-welcome");if(welcome)welcome.remove();
 if(box.childNodes.length===1&&box.firstChild.nodeType===3&&/No conversations|Connect the API/.test(box.textContent))box.replaceChildren();
 const turn=document.createElement("article");turn.className="message-turn message-turn--"+(role==="user"?"user":"assistant");
 const avatar=document.createElement("div");paintAgentAvatar(avatar,role==="user"?"You":"Sovereign Intelligence",role==="user"?"User":"Sovereign Lead",role==="user"?"local-user":"sovereign-core",role==="user"?"user":"leader");
 const bubble=document.createElement("div");bubble.className="bubble "+(role==="user"?"user":"assistant");
 const content=document.createElement("div");content.className="message-content";
 let source=String(text??"");
 const render=()=>{
  if(role==="assistant")renderAssistantMarkdown(content,source);
  else{content.textContent=source;content.style.whiteSpace="pre-wrap";}
  if(role==="user")images.forEach(src=>{const url=safeUserImageSource(src);if(!url)return;const img=document.createElement("img");img.className="assistant-image";img.src=url;img.alt="User attached image";img.loading="lazy";content.append(img);});
 };
 render();
 const toolbar=document.createElement("div");toolbar.className="message-toolbar";
 const action=(label,handler)=>{const button=document.createElement("button");button.type="button";button.textContent=label;button.setAttribute("aria-label",label+" message");button.onclick=handler;toolbar.append(button);};
 action("Copy",()=>copyMessageText(source));
 action("Edit",()=>{
  const editor=document.createElement("textarea");editor.className="message-editor";editor.value=source;editor.rows=Math.min(18,Math.max(4,source.split("\n").length));
  const controls=document.createElement("div");controls.className="message-edit-actions";
  const save=document.createElement("button");save.type="button";save.className="primary";save.textContent="Save local edit";
  const cancel=document.createElement("button");cancel.type="button";cancel.textContent="Cancel";
  save.onclick=()=>{source=editor.value;bubble.classList.add("message-edited");render();controls.remove();editor.remove();};
  cancel.onclick=()=>{render();controls.remove();editor.remove();};
  content.replaceChildren(editor,controls);controls.append(save,cancel);editor.focus();
 });
 action("Share",async()=>{
  try{if(navigator.share){await navigator.share({title:"SovereignOS message",text:source});}
  else await copyMessageText(source);}
  catch(error){if(error.name!=="AbortError")notice("Sharing is unavailable; use Copy instead.","warning");}
 });
 bubble.append(content,toolbar);turn.append(avatar,bubble);box.append(turn);box.scrollTop=box.scrollHeight;return bubble;
}

// Live voice starts speaking while the rest of the answer is generated.
// Each completed phrase is enqueued and played without waiting for stream completion.
function createLiveSpeechQueue(session){
 const queue=[];let active=false,finished=false,stopped=false,monitorStarted=false;
 const closeMonitor=()=>{
  if(!monitorStarted)return;
  monitorStarted=false;bargeInMonitoring=false;
  if(micStream&&!bargeInTriggered)stopMicrophone(true);
 };
 const pump=()=>{
  if(stopped||active)return;
  const phrase=queue.shift();
  if(!phrase){
   if(finished&&!bargeInTriggered){
    closeMonitor();voiceBusy=false;
    if(callActive&&session===callSession)listenAgain(160);
    else setCallState("idle","STANDING BY","Your AI is ready when you are.","Response complete.");
   }
   return;
  }
  const voices=window.speechSynthesis?.getVoices?.()||[];
  const selected=voices.find(item=>item.name===prefs.voiceName)||voices.find(item=>item.lang===prefs.voiceLanguage)||voices.find(item=>item.lang?.startsWith((prefs.voiceLanguage||"en-ZA").split("-")[0]));
  const utterance=new SpeechSynthesisUtterance(phrase);utterance.voice=selected||null;utterance.lang=prefs.voiceLanguage||"en-GB";utterance.rate=Math.min(1.2,Math.max(.75,Number(prefs.voiceRate)||1.14));
  utterance.onstart=()=>{
   if(session!==callSession||!callActive)return;
   setCallState("speaking","SPEAKING","Sovereign is responding.","Speaking and listening for interruptions · echo cancellation enabled.");
   if(!monitorStarted&&!bargeInTriggered){monitorStarted=true;bargeInMonitoring=true;startBatchRecognition(session);}
  };
  utterance.onend=()=>{active=false;pump();};
  utterance.onerror=event=>{
   active=false;
   if(session!==callSession)return;
   if(bargeInTriggered){stopped=true;closeMonitor();return;}
   appendTranscript("SYSTEM","A speech phrase could not play ("+(event?.error||"browser speech error") + "). Continuing with the remaining response.");
   pump();
  };
  active=true;try{window.speechSynthesis.speak(utterance);}catch(error){active=false;stopped=true;closeMonitor();voiceBusy=false;appendTranscript("SYSTEM","Live speech could not start: "+error.message);}
 };
 const stopQueue=()=>{stopped=true;queue.length=0;if(activeLiveSpeechStop===stopQueue)activeLiveSpeechStop=null;};
 activeLiveSpeechStop=stopQueue;
 return {enqueue(phrase){if(phrase&&!stopped){queue.push(phrase);pump();}},finish(){finished=true;pump();},stop:stopQueue};
}
function takeSpeechPhrases(buffer,flush=false){
 const phrases=[];let rest=buffer;
 while(rest){
  const match=rest.match(/^([\s\S]*?[.!?](?:["')\]]*)\s+)/);
  if(match){phrases.push(match[1].trim());rest=rest.slice(match[0].length);continue;}
  if(rest.length>180){const cut=rest.lastIndexOf(" ",180);if(cut>70){phrases.push(rest.slice(0,cut).trim());rest=rest.slice(cut+1);continue;}}
  break;
 }
 if(flush&&rest.trim())phrases.push(rest.trim());
 return {phrases,rest:flush?"":rest};
}
async function requestCloudProcessingConsent(contextLabel){
 const cloudProviders=(routerData?.providers||[]).filter(provider=>provider.runtime==="cloud");
 if(!cloudProviders.length)return false;
 const localProviders=(routerData?.providers||[]).filter(provider=>provider.runtime==="local");
 const approvalKey=active+"|"+cloudProviders.map(provider=>provider.provider+"|"+provider.model).sort().join(";");
 if(cloudSessionApproval===approvalKey)return true;
 const approved=await inAppConfirm({
  title:"External AI processing",
  message:"This "+contextLabel+" may be sent outside this computer to configured cloud AI models: "+cloudProviders.map(provider=>provider.provider+" · "+provider.model).join(", ")+". The router may use another configured cloud model for availability fallback. Text, workspace context and attached images may be processed under provider terms. Do not send passwords, identity documents, financial records or confidential material. If you decline, SovereignOS will stay local-only"+(localProviders.length?" and will not fall back to cloud.":"; no local model is configured, so the request cannot proceed."),
  confirmLabel:"Allow cloud processing"
 });
 if(approved){cloudSessionApproval=approvalKey;return true;}
 return localProviders.length?false:null;
}

async function sendMessage(msg,{voice=false,voiceSession=callSession,images=[],onDelta=null,environment=voice?"call":"intelligence",cloudConsent=false}={}){
 const allowCloudProcessing=voice
  ? voiceModelCloudConsentSession===voiceSession
  : cloudConsent===true;
  const requestConversation=environment==="call"?callConversation:intelligenceConversation;
  const rememberConversation=id=>{if(environment==="call")callConversation=id;else intelligenceConversation=id;persistConversationContext(environment,id);};
 if(!active)throw Error("Choose a workspace first.");
 setCoreState("thinking");const requestStarted=performance.now();
 if(images.length){
  const d=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/chat",{method:"POST",body:JSON.stringify({message:msg,conversation_id:requestConversation,voice_mode:voice,images,allow_cloud_processing:allowCloudProcessing})});
  rememberConversation(d.conversation_id);el("model-badge").textContent=d.provider+" · "+d.model+" · "+(d.runtime==="local"?"LOCAL":"CLOUD");
  if(voice){appendTranscript("SOVEREIGN",d.reply);if(callActive&&voiceSession===callSession)speak(d.reply,voiceSession);else setCoreState("idle");}else setCoreState("idle");return d.reply;
 }
 let response;
 const streamController=voice?new AbortController():null;
 if(voice){voiceStreamController=streamController;bargeInMonitoring=false;bargeInTriggered=false;}
 try{response=await fetch(base.replace(/\/$/,"")+"/api/v1/workspaces/"+encodeURIComponent(active)+"/chat/stream",{
  method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+token,"Accept":"text/event-stream"},
  body:JSON.stringify({message:msg,conversation_id:requestConversation,voice_mode:voice,images:[],allow_cloud_processing:allowCloudProcessing}),
  signal:voice?AbortSignal.any([streamController.signal,AbortSignal.timeout(120000)]):AbortSignal.timeout(120000)
 });}catch(error){if(voice&&voiceStreamController===streamController)voiceStreamController=null;if(!(voice&&bargeInTriggered))setCoreState("error");throw error;}
 if(!response.ok){let detail="HTTP "+response.status;try{const data=await response.json();detail=data.detail||detail;}catch(error){}setCoreState("error");throw new Error(detail);}
 if(!response.body){setCoreState("error");throw new Error("This browser does not support streamed responses.");}
 const startedAt=performance.now();let fullReply="",buffer="",done=null,transcriptBody=null,speech=null,speechBuffer="";
 if(voice){
  stopMicrophone(true);stopVoicePlayback();voiceBusy=true;
  const transcript=appendTranscript("SOVEREIGN","");transcriptBody=transcript.querySelector("p");
  if(window.speechSynthesis&&typeof SpeechSynthesisUtterance!=="undefined")speech=createLiveSpeechQueue(voiceSession);
  setCallState("thinking","THINKING","Sovereign is listening and responding.","Answer text and speech will arrive incrementally.");
 }
 const handleFrame=frame=>{
  if(!frame.trim())return;let eventName="",dataLines=[];
  for(const line of frame.split(/\r?\n/)){if(line.startsWith("event:"))eventName=line.slice(6).trim();else if(line.startsWith("data:"))dataLines.push(line.slice(5).trimStart());}
  if(!dataLines.length)return;let data;try{data=JSON.parse(dataLines.join("\n"));}catch(error){throw new Error("The streaming API sent an invalid event.");}
  if(eventName==="start")rememberConversation(data.conversation_id);
  else if(eventName==="delta"){
   const delta=String(data.text||"");if(!delta)return;fullReply+=delta;if(onDelta)onDelta(delta,fullReply);
   if(transcriptBody){transcriptBody.textContent=fullReply;el("call-transcript").scrollTop=el("call-transcript").scrollHeight;}
   if(speech){speechBuffer+=delta;const split=takeSpeechPhrases(speechBuffer);speechBuffer=split.rest;split.phrases.map(speechText).filter(Boolean).forEach(phrase=>speech.enqueue(phrase));}
  }else if(eventName==="done")done=data;else if(eventName==="error")throw new Error(data.message||"The streamed response failed.");
 };
 try{
  const reader=response.body.getReader(),decoder=new TextDecoder();
  while(true){const {value,done:ended}=await reader.read();if(ended)break;buffer+=decoder.decode(value,{stream:true});const frames=buffer.split(/\r?\n\r?\n/);buffer=frames.pop()||"";for(const frame of frames)handleFrame(frame);}
  buffer+=decoder.decode();if(buffer.trim())handleFrame(buffer);
  if(!done)throw new Error("The connection closed before Sovereign confirmed the response. Partial text has been kept; reconnect and retry if the answer is incomplete.");if(!fullReply.trim())throw new Error("The model returned no text.");
  const requestMs=Math.round(performance.now()-requestStarted),modelMs=Number(done.model_latency_ms)||Math.round(performance.now()-startedAt);
  el("model-badge").textContent=done.provider+" · "+done.model+" · "+(done.runtime==="local"?"LOCAL":"CLOUD");
  el("model-badge").title="First streamed text: "+Math.round(startedAt-requestStarted)+" ms · Model completion: "+modelMs+" ms · Total: "+requestMs+" ms";
  if(done.fallback_used)notice("Sovereign switched its active brain to "+done.provider+" · "+done.model+" because the selected model was unavailable. Your request continued without a paid-provider upgrade.","warning");
  if(voice){lastSpokenText=speechText(fullReply);if(el("call-replay"))el("call-replay").disabled=!lastSpokenText;if(speech){const finalSplit=takeSpeechPhrases(speechBuffer,true);finalSplit.phrases.map(speechText).filter(Boolean).forEach(phrase=>speech.enqueue(phrase));speech.finish();}else if(callActive&&voiceSession===callSession)speak(fullReply,voiceSession);else voiceBusy=false;}else setCoreState("idle");
  return fullReply;
 }catch(error){
  if(speech)speech.stop();
  if(voice){
   // A failed/aborted stream must not leave a partially spoken answer playing
   // while the call reopens the microphone for the next turn.
   stopVoicePlayback();
   if(voiceStreamController===streamController)voiceStreamController=null;
   if(bargeInTriggered&&callActive&&voiceSession===callSession){
    setCallState("listening","LISTENING","I'm listening.","Sovereign paused. Finish speaking, then I'll respond.");
    throw error;
   }
   voiceBusy=false;
   if(callActive&&voiceSession===callSession)listenAgain(500);
  }
  setCoreState("error");throw error;
 }finally{if(voice&&voiceStreamController===streamController)voiceStreamController=null;}
}
el("workspace").onchange=async e=>{active=e.target.value;clearWorkspaceImagePreview();clearWorkspaceImageEditor();restoreConversationContexts();renderWorkspaces();updateCallSupport();try{await Promise.all([conversations(),approvals(),loadAgentTasks(),loadCollaborationHistory(),loadAgentCouncil(),loadSpecialists(),el("view-plugins").classList.contains("hidden")?Promise.resolve():loadPlugins(),el("view-briefing").classList.contains("hidden")?Promise.resolve():loadWorkspaceBriefing(),el("view-files").classList.contains("hidden")?Promise.resolve():loadWorkspaceFiles()]);}catch(err){notice(err.message,"error");}};
el("connect").onclick=()=>{if(base&&token)connect();else view("settings");};
el("save").onclick=autoConnectLocal;
function populateVoiceOptions(){const select=el("voice-choice");if(!select||!window.speechSynthesis)return;const current=prefs.voiceName;select.replaceChildren();const automatic=document.createElement("option");automatic.value="";automatic.textContent="Automatic · recommended";select.append(automatic);window.speechSynthesis.getVoices().forEach(v=>{const o=document.createElement("option");o.value=v.name;o.textContent=v.name+" · "+v.lang;select.append(o);});select.value=current;}
function bindPreferences(){const sound=el("notification-sound"),duration=el("notification-duration"),rate=el("voice-rate"),language=el("voice-language"),voice=el("voice-choice");if(sound){sound.checked=!!prefs.sound;sound.onchange=()=>{prefs.sound=sound.checked;savePrefs();if(prefs.sound)notificationSound();};}if(duration){duration.value=String(prefs.noticeSeconds);duration.onchange=()=>{prefs.noticeSeconds=Number(duration.value)||10;savePrefs();};}if(rate){rate.value=String(prefs.voiceRate);el("voice-rate-value").textContent=Number(prefs.voiceRate).toFixed(2)+"×";rate.oninput=()=>{prefs.voiceRate=Number(rate.value);el("voice-rate-value").textContent=prefs.voiceRate.toFixed(2)+"×";savePrefs();};}if(language){language.value=prefs.voiceLanguage;language.onchange=()=>{prefs.voiceLanguage=language.value;savePrefs();populateVoiceOptions();};}if(voice){populateVoiceOptions();voice.onchange=()=>{prefs.voiceName=voice.value;savePrefs();};}}
window.setInterval(()=>{const panel=el('view-agent');if(apiConnected&&active&&panel&&!panel.classList.contains('hidden'))loadAgentTasks();},3000);
 bindPreferences();if(window.speechSynthesis)window.speechSynthesis.onvoiceschanged=populateVoiceOptions;
document.querySelectorAll("[data-prompt]").forEach(b=>b.onclick=()=>{const field=el("message");field.value=b.dataset.prompt;field.dispatchEvent(new Event("input",{bubbles:true}));field.focus();});
el("model-activate").onclick=activateModel;el("agent-plan-button").onclick=createAgentPlan;
el("run-group-chat").onclick=runSpecialistGroup;
el("refresh-models").onclick=async()=>{setBusy(el("refresh-models"),true,"Refreshing…");try{await models();notice("Model health refreshed.");}finally{setBusy(el("refresh-models"),false);}};
el("chatform").onsubmit=async e=>{
 e.preventDefault();
 const msg=el("message").value.trim()||(pendingImages.length?"Please examine the attached image(s).":"");
 if(!msg)return;
 const cloudConsent=await requestCloudProcessingConsent("chat request");
 if(cloudConsent===null)return;
 const images=pendingImages.slice();
 if(images.length&&!await inAppConfirm({title:"Image privacy check",message:"The attached images will be sent to the vision-capable model selected by SovereignOS. It may differ from your manually selected chat model. Continue only if you are authorised to share these images and they contain no sensitive information.",confirmLabel:"Share images"}))return;
 addBubble("user",msg,pendingImages);
 el("message").value="";
 fitMessageComposer();
 const button=el("send-button");
 setBusy(button,true,"Thinking…");
 setCoreState("thinking");
 const pending=addBubble("assistant","Sovereign is thinking…");
 pending.classList.add("thinking-bubble");
 try{
  const reply=await sendMessage(msg,{images,cloudConsent,onDelta:(_delta,full)=>{pending.textContent=full;pending.classList.remove("thinking-bubble");}});
  pending.remove();
  addBubble("assistant",reply);
  pendingImages=[];
  renderAttachmentPreview();
 }catch(err){
  pending.textContent="I couldn't complete that request: "+err.message;
  pending.classList.remove("thinking-bubble");
  notice(err.message,"error");
  setCoreState("error");
 }finally{setBusy(button,false);}
};
function renderAttachmentPreview(){const box=el("attachment-preview");if(!box)return;box.replaceChildren();box.classList.toggle("hidden",!pendingImages.length);pendingImages.forEach((src,index)=>{const item=document.createElement("div");item.className="attachment-thumb";const img=document.createElement("img");img.src=src;img.alt="Image attachment "+(index+1);const remove=document.createElement("button");remove.type="button";remove.textContent="×";remove.setAttribute("aria-label","Remove image");remove.onclick=()=>{pendingImages.splice(index,1);renderAttachmentPreview();};item.append(img,remove);box.append(item);});}
el("attach-image").onclick=()=>el("image-input").click();
el("image-input").onchange=async event=>{const files=Array.from(event.target.files||[]).slice(0,4-pendingImages.length);for(const file of files){if(!["image/png","image/jpeg","image/webp"].includes(file.type)||file.size>4*1024*1024){notice("Choose PNG, JPEG or WebP images up to 4 MB each.","warning");continue;}const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=reject;reader.readAsDataURL(file);});pendingImages.push(data);}event.target.value="";renderAttachmentPreview();};
el("message").addEventListener("keydown",event=>{if(event.key==="Enter"&&!event.shiftKey&&!event.isComposing){event.preventDefault();el("chatform").requestSubmit();}});
el("message").addEventListener("input",fitMessageComposer);
function updateCallSupport(){
 const supported=!!(navigator.mediaDevices?.getUserMedia&&window.MediaRecorder&&(window.AudioContext||window.webkitAudioContext));
 const ready=apiConnected&&!!active;
 const modelReady=!!routerData?.providers?.length;
 const voiceReady=!!voiceCapabilities?.available&& (!!window.speechSynthesis||voiceCapabilities?.speech_output_available===true);
 el("call-start").disabled=!supported||!ready||!modelReady||!voiceReady||callActive;
 if(!supported)el("call-description").textContent="Microphone capture is unavailable in this browser. Open SovereignOS in Microsoft Edge and allow microphone access for localhost.";
 else if(!apiConnected)el("call-description").textContent="Connect the SovereignOS API in Settings first.";
 else if(!active)el("call-description").textContent="Choose a workspace before starting a voice session.";
 else if(!modelReady)el("call-description").textContent="No AI model is configured. Check Model health.";
 else if(!voiceCapabilities)el("call-description").textContent="Checking microphone and transcription services…";
 else if(!voiceReady)el("call-description").textContent=(voiceCapabilities.reason||"Voice services are unavailable.")+" You can still message Sovereign using the text box below.";
 else el("call-description").textContent="Voice link ready · "+(workspaces.find(w=>w.id===active)?.name||"your active workspace")+". Speak naturally at normal volume.";
}function appendTranscript(who,text){const empty=el("call-transcript").querySelector(".transcript-empty");if(empty)empty.remove();const item=document.createElement("div");item.className="transcript-line";const label=document.createElement("b");label.textContent=who;const body=document.createElement("p");body.textContent=text;item.append(label,body);el("call-transcript").append(item);el("call-transcript").scrollTop=el("call-transcript").scrollHeight;return item;}
function setCallState(state,label,title,description){el("call-shell").dataset.state=state;el("call-status").textContent=label;el("call-status").className="status-tag "+(["listening","thinking","speaking"].includes(state)?"status-live":state==="error"?"status-warn":"status-idle");el("voice-orb").classList.toggle("voice-active",["listening","thinking","speaking"].includes(state));const visual=el("voice-state-indicator");if(visual){visual.dataset.state=state;el("voice-state-label").textContent=label;el("voice-state-detail").textContent=description;}setCoreState(state);el("call-title").textContent=title;el("call-description").textContent=description;}
function clearListenTimer(){if(listenTimer!==null){window.clearTimeout(listenTimer);listenTimer=null;}}
async function speak(text,session=callSession,preferLocal=true,allowOutsideCall=false){
    stopMicrophone(true);
    stopVoicePlayback();
    voiceBusy=true;
    setCallState("preparing","PREPARING AUDIO","Your response is ready.","Preparing speech output.");

    const spoken=speechText(text);
    if(!spoken){
        voiceBusy=false;
        if(callActive)listenAgain(250);
        return;
    }

    lastSpokenText=spoken;
    const replayButton=el("call-replay");
    if(replayButton)replayButton.disabled=false;

    if(preferLocal&&window.speechSynthesis&&typeof SpeechSynthesisUtterance!=="undefined"){
        const voices=window.speechSynthesis.getVoices();
        const selected=voices.find(item=>item.name===prefs.voiceName)||
            voices.find(item=>item.lang===prefs.voiceLanguage)||
            voices.find(item=>item.lang?.startsWith((prefs.voiceLanguage||"en-GB").split("-")[0]));
        const utterance=new SpeechSynthesisUtterance(spoken);
        utterance.voice=selected||null;
        utterance.lang=prefs.voiceLanguage||"en-GB";
        utterance.rate=Math.min(1.2,Math.max(.75,Number(prefs.voiceRate)||1.14));
        activeUtterance=utterance;
        utterance.onstart=()=>{
            if(session===callSession&&activeUtterance===utterance)
                setCallState("speaking","SPEAKING","Your answer is here.","Sovereign is speaking using your browser voice.");
        };
        utterance.onend=()=>{
            if(session!==callSession||activeUtterance!==utterance)return;
            activeUtterance=null;voiceBusy=false;
            if(callActive)listenAgain(160);
            else setCallState("idle","STANDING BY","Your AI is ready when you are.","Replay complete.");
        };
        utterance.onerror=()=>{
            if(session!==callSession||activeUtterance!==utterance)return;
            activeUtterance=null;voiceBusy=false;
            if(voiceCapabilities?.speech_output_available){
                appendTranscript("SYSTEM","Browser speech output failed. Switching to SovereignOS Edge TTS.");
                speak(text,session,false,allowOutsideCall);
            }else{
                appendTranscript("SYSTEM","Browser speech output failed. The response remains available as text.");
                if(callActive)listenAgain(500);else setCoreState("error");
            }
        };
        try{
            window.speechSynthesis.speak(utterance);
            return;
        }catch(error){
            activeUtterance=null;
            voiceBusy=false;
            if(voiceCapabilities?.speech_output_available){
                appendTranscript("SYSTEM","Browser speech output could not start. Switching to SovereignOS Edge TTS.");
                return speak(text,session,false,allowOutsideCall);
            }
            appendTranscript("SYSTEM","Browser speech output could not start. The response remains available as text.");
            if(callActive)listenAgain(500);
            return;
        }
    }

    const controller=new AbortController();
    voiceRequestController=controller;

    try{
        const response=await fetch(
            base.replace(/\/$/,"")+"/api/v1/voice/synthesize",
            {
                method:"POST",
                headers:{
                    "Content-Type":"application/json",
                    "Authorization":"Bearer "+token
                },
                body:JSON.stringify({
                    text:spoken,
                    rate:Math.min(1.2,Math.max(.75,Number(prefs.voiceRate)||1.14)),
                    language:prefs.voiceLanguage||"en-GB"
                }),
                signal:AbortSignal.any([controller.signal,AbortSignal.timeout(30000)])
            }
        );

        if(!response.ok){
            let detail="HTTP "+response.status;
            try{
                const data=await response.json();
                if(data.detail)detail=data.detail;
            }catch(error){}
            throw new Error(detail);
        }

        const blob=await response.blob();
        if(!blob.size)throw new Error("The speech service returned empty audio.");
        if(session!==callSession||(!callActive&&!allowOutsideCall))return;

        const url=URL.createObjectURL(blob);
        activeAudioUrl=url;
        const audio=new Audio(url);
        activeAudio=audio;

        audio.onplay=()=>{
            if(session===callSession){
                setCallState("speaking","SPEAKING","Your answer is here.","Sovereign is speaking. Use Interrupt audio at any time.");
            }
        };

        audio.onended=()=>{
            if(session!==callSession)return;
            stopVoicePlayback();
            voiceBusy=false;
            if(callActive)listenAgain(160);
            else setCallState("idle","STANDING BY","Your AI is ready when you are.","Replay complete.");
        };

        audio.onerror=()=>{
            if(session!==callSession)return;
            stopVoicePlayback();
            voiceBusy=false;
            appendTranscript("SYSTEM","Voice playback failed. The response remains available as text.");
            if(callActive)listenAgain(500);
            else setCoreState("error");
        };

        await audio.play();
    }catch(error){
        if(session!==callSession)return;
        if(error.name==="AbortError")return;
        stopVoicePlayback();
        voiceBusy=false;
        appendTranscript("SYSTEM","Voice output issue: "+(error.message||"unknown error"));
        if(callActive)listenAgain(500);
        else setCoreState("error");
    }
}

function stopMicrophone(discard=true){
 if(discard&&!bargeInTriggered)bargeInMonitoring=false;
 stopStreamingRecognition();
 micDiscard=discard;
 if(micFrame!==null){cancelAnimationFrame(micFrame);micFrame=null;}
 if(micRecorder&&micRecorder.state!=="inactive"){
  try{micRecorder.stop();}catch(error){}
 }
 micRecorder=null;
 if(micStream){
  micStream.getTracks().forEach(track=>{try{track.stop();}catch(error){}});
  micStream=null;
 }
 if(micAudioContext){
  const context=micAudioContext;
  micAudioContext=null;
  try{context.close();}catch(error){}
 }
 micAnalyser=null;
 micChunks=[];
 micFinalizing=false;
 micAboveCount=0;
}

async function transcribeVoiceBlob(blob,session){
 if(!blob||!blob.size){
  voiceBusy=false;
  appendTranscript("SYSTEM","No audio was captured. Please try speaking again.");
  if(callActive&&session===callSession)listenAgain(500);
  return;
 }
 const controller=new AbortController();
 voiceTranscriptionController=controller;
 const started=performance.now();
 try{
  const mediaType=(blob.type||"audio/webm").split(";")[0];
  const response=await fetch(base.replace(/\/$/,"")+"/api/v1/voice/transcribe",{
   method:"POST",
   headers:{
    "Content-Type":mediaType,
    "Authorization":"Bearer "+token,
    "X-Sovereign-Language":prefs.voiceLanguage||"en-GB",
    "X-Sovereign-Cloud-Consent":voiceCloudConsentSession===session?"explicit-session":""
   },
   body:blob,
   signal:AbortSignal.any([controller.signal,AbortSignal.timeout(25000)])
  });
  const data=await response.json().catch(()=>({detail:"Invalid transcription response"}));
  if(!response.ok)throw new Error(data.detail||("HTTP "+response.status));
  if(session!==callSession||!callActive)return;
  const transcript=(data.transcript||"").trim();
  if(!transcript)throw new Error("No speech was detected. Please try again.");
  const elapsed=Math.round(performance.now()-started);
  appendTranscript("YOU",transcript);
  if(data.fallback_used&&data.language_used)appendTranscript("SYSTEM","Recognition fallback used "+data.language_used+" for this turn.");
  setCallState("thinking","THINKING","Thinking…","Transcription "+(data.processing_ms||elapsed)+" ms · sending to "+(workspaces.find(w=>w.id===active)?.name||"your workspace")+".");
  const waitStarted=performance.now();
  clearInterval(voiceWaitTimer);
  voiceWaitTimer=window.setInterval(()=>{
   if(session!==callSession)return;
   const seconds=Math.floor((performance.now()-waitStarted)/1000);
   setCallState("thinking","THINKING","Thinking…","Your message is with "+(routerData?.providers?.find(p=>p.active)?.provider||"your selected model")+" · "+seconds+"s");
  },500);
  await sendMessage(transcript,{voice:true,voiceSession:session});
 }catch(error){
  if(session!==callSession||error.name==="AbortError")return;
  voiceBusy=false;
  appendTranscript("SYSTEM","Voice input issue: "+(error.message||"transcription failed"));
  const permanent=/FFmpeg|audio conversion engine is unavailable|SpeechRecognition package|Speech recognition service is unavailable|timed out|timeout|HTTP 5\d\d|Internal Server Error|NetworkError|Failed to fetch|network|could not be decoded|Unsupported audio format|exceeds the 8 MB/i.test(error.message||"");
  if(permanent){
   callActive=false;
   stopMicrophone(true);
   setCallState("error","VOICE SERVICE ISSUE","Voice input needs attention.",(error.message||"The voice service failed.")+" You can continue by typing below.");
   el("call-interrupt").disabled=true;
   el("call-end").disabled=true;
   el("call-start").disabled=!(navigator.mediaDevices?.getUserMedia&&window.MediaRecorder&&(window.AudioContext||window.webkitAudioContext)&&apiConnected&&!!active&&!!routerData?.providers?.length&&voiceCapabilities?.available&&(window.speechSynthesis||voiceCapabilities?.speech_output_available));
  }else{
   setCallState("error","VOICE INPUT ISSUE","I couldn't hear that clearly.",error.message||"Please try again.");
   if(callActive)listenAgain(900);
  }
 }finally{
  clearInterval(voiceWaitTimer);
  voiceWaitTimer=null;
  if(voiceTranscriptionController===controller)voiceTranscriptionController=null;
 }
}

async function startBatchRecognition(session){
 if(!callActive||session!==callSession||(voiceBusy&&!bargeInMonitoring)||micStream)return;
 if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){
  setCallState("error","MICROPHONE UNAVAILABLE","I can't open the microphone.","Use Microsoft Edge and allow microphone access for localhost.");
  return;
 }
 try{
  micDiscard=true;
  let stream=await navigator.mediaDevices.getUserMedia({
   audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}
  });
  try{
   const devices=await navigator.mediaDevices.enumerateDevices();
   const inputs=devices.filter(d=>d.kind==="audioinput"&&d.deviceId&&!/stereo mix|loopback/i.test(d.label));
   const preferred=inputs.find(d=>/realtek/i.test(d.label)&&/microphone|mic/i.test(d.label))||inputs.find(d=>/microphone|mic in/i.test(d.label));
   const currentId=stream.getAudioTracks()[0]?.getSettings?.().deviceId;
   if(preferred&&preferred.deviceId!==currentId){
    try{
     const selected=await navigator.mediaDevices.getUserMedia({
      audio:{deviceId:{exact:preferred.deviceId},channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}
     });
     stream.getTracks().forEach(track=>track.stop());
     stream=selected;
    }catch(selectionError){console.warn("Preferred microphone unavailable; retaining browser-selected input.",selectionError);}
   }
  }catch(deviceError){console.warn("Microphone enumeration unavailable; retaining browser-selected input.",deviceError);}

  if(!callActive||session!==callSession){stream.getTracks().forEach(track=>track.stop());return;}
  micStream=stream;
  micDiscard=false;
  const track=stream.getAudioTracks()[0];
  const trackSettings=track?.getSettings?.()||{};
  const micLabel=track?.label||"Browser-selected microphone";
  const AudioContextClass=window.AudioContext||window.webkitAudioContext;
  micAudioContext=new AudioContextClass();
  await micAudioContext.resume();
  if(!callActive||session!==callSession)return;

  const source=micAudioContext.createMediaStreamSource(stream);
  micAnalyser=micAudioContext.createAnalyser();
  micAnalyser.fftSize=1024;
  source.connect(micAnalyser);
  micNoiseFloor=0.0015;
  micCalibrationStartedAt=performance.now();
  micSpeechStartedAt=0;
  micLastVoiceAt=0;
  micAboveCount=0;
  micFinalizing=false;
  micChunks=[];
  micRecorder=null;
  let lastMeterUpdate=0;

  // Record only during spoken replies for the existing interruption fallback.
  if(bargeInMonitoring){
   const mimeType=MediaRecorder.isTypeSupported("audio/webm;codecs=opus")?"audio/webm;codecs=opus":
    (MediaRecorder.isTypeSupported("audio/webm")?"audio/webm":"");
   micRecorder=mimeType?new MediaRecorder(stream,{mimeType}):new MediaRecorder(stream);
   micRecorder.ondataavailable=event=>{if(event.data?.size&&!micDiscard)micChunks.push(event.data);};
   micRecorder.onerror=()=>{
    if(session!==callSession)return;
    voiceBusy=false;
    stopMicrophone(true);
    appendTranscript("SYSTEM","Interruption audio capture encountered an error.");
    if(callActive)listenAgain(700);
   };
   micRecorder.onstop=()=>{
    const shouldDiscard=micDiscard;
    const chunks=micChunks.slice();
    const type=micRecorder?.mimeType||chunks.find(c=>c.type)?.type||"audio/webm";
    micRecorder=null;
    if(shouldDiscard||session!==callSession||!callActive)return;
    const blob=new Blob(chunks,{type});
    stopMicrophone(true);
    voiceBusy=true;
    setCallState("thinking","TRANSCRIBING","One moment","Converting your interruption into text.");
    transcribeVoiceBlob(blob,session);
   };
   micRecorder.start(200);
  }else{
   const RecognitionClass=window.SpeechRecognition||window.webkitSpeechRecognition;
   if(!RecognitionClass)throw Error("Live speech recognition is unavailable. Use Microsoft Edge and check its speech and microphone permissions.");

   const scheduleRestart=delay=>{
    if(liveRecognitionRestartTimer)clearTimeout(liveRecognitionRestartTimer);
    liveRecognitionRestartTimer=window.setTimeout(()=>{
     liveRecognitionRestartTimer=null;
     if(!callActive||session!==callSession||!micStream||liveFinalizing||liveSubmitTimer||bargeInMonitoring||liveRecognition)return;
     startLiveRecognition();
    },delay);
   };

   const startLiveRecognition=()=>{
    if(!callActive||session!==callSession||!micStream||liveFinalizing||liveRecognition)return;
    const recognition=new RecognitionClass();
    recognition.lang=prefs.voiceLanguage||navigator.language||"en-GB";
    recognition.continuous=true;
    recognition.interimResults=true;
    recognition.maxAlternatives=1;
    recognition.onresult=event=>{
     if(session!==callSession||!callActive||liveFinalizing)return;
     let interim="";
     for(let i=event.resultIndex;i<event.results.length;i++){
      const result=event.results[i];
      const spoken=result[0]?.transcript?.trim()||"";
      if(!spoken)continue;
      if(result.isFinal)liveFinalText+=(liveFinalText?" ":"")+spoken;
      else interim+=(interim?" ":"")+spoken;
     }
     liveInterimText=interim;
     const detail=el("voice-state-detail");
     if(detail&&interim)detail.textContent="Hearing: "+interim;
     if(liveFinalText.trim()){
      if(liveSubmitTimer)clearTimeout(liveSubmitTimer);
      liveSubmitTimer=window.setTimeout(()=>{
       liveSubmitTimer=null;
       if(!callActive||session!==callSession||voiceBusy||liveFinalizing)return;
       const transcript=liveFinalText.trim();
       if(!transcript)return;
       liveFinalizing=true;
       voiceBusy=true;
       appendTranscript("YOU",transcript);
       setCallState("thinking","THINKING","One moment","Sending recognised speech directly to SovereignOS.");
       stopMicrophone(true);
       sendMessage(transcript,{voice:true,voiceSession:session}).catch(error=>{
        console.warn("Live voice submission failed:",error);
        if(!callActive||session!==callSession)return;
        voiceBusy=false;
        liveFinalizing=false;
        appendTranscript("SYSTEM","Voice request failed: "+(error.message||"Unknown error"));
        listenAgain(650);
       });
      },550);
     }
    };
    recognition.onerror=event=>{
     if(liveRecognition===recognition)liveRecognition=null;
     if(session!==callSession||!callActive||liveFinalizing)return;
     if(event.error==="not-allowed"||event.error==="service-not-allowed"){
      voiceBusy=false;
      stopMicrophone(true);
      setCallState("error","SPEECH PERMISSION REQUIRED","Edge blocked speech recognition.","Allow microphone and speech recognition access for SovereignOS, then start the call again.");
      return;
     }
     if(!liveSubmitTimer)scheduleRestart(event.error==="no-speech"?250:600);
    };
    recognition.onend=()=>{
     if(liveRecognition===recognition)liveRecognition=null;
     if(session===callSession&&callActive&&!liveFinalizing&&!liveSubmitTimer)scheduleRestart(300);
    };
    liveRecognition=recognition;
    try{recognition.start();}
    catch(error){
     if(liveRecognition===recognition)liveRecognition=null;
     scheduleRestart(600);
    }
   };
   startLiveRecognition();
  }

  const gainText=trackSettings.autoGainControl===false?"Automatic microphone gain unavailable":"Automatic microphone gain enabled";
  if(bargeInMonitoring&&!bargeInTriggered){
   setCallState("speaking","SPEAKING","Sovereign is responding.","Listening for your interruption · "+gainText+" · "+micLabel);
  }else{
   setCallState("listening","LISTENING","I'm listening",gainText+" · "+micLabel);
  }

  const samples=new Float32Array(micAnalyser.fftSize);
  const finishUtterance=()=>{
   if(micFinalizing||!micRecorder||micRecorder.state==="inactive")return;
   micFinalizing=true;
   try{micRecorder.stop();}
   catch(error){
    micFinalizing=false;
    voiceBusy=false;
    stopMicrophone(true);
    if(callActive&&session===callSession)listenAgain(500);
   }
  };
  const inspectLevel=()=>{
   if(!callActive||session!==callSession||!micAnalyser||micFinalizing)return;
   micAnalyser.getFloatTimeDomainData(samples);
   let sum=0;
   for(let i=0;i<samples.length;i++)sum+=samples[i]*samples[i];
   const rms=Math.sqrt(sum/samples.length);
   const now=performance.now();
   const calibrating=now-micCalibrationStartedAt<500;
   // Stricter threshold while Sovereign speaks to reject speaker echo.
   // During playback, require stronger sustained input so keyboard clicks and brief room transients do not cancel speech.
   const threshold=bargeInMonitoring?Math.max(0.008,micNoiseFloor*3.8):Math.max(0.0018,micNoiseFloor*2.0);
   if(now-lastMeterUpdate>=250){
    const detail=el("voice-state-detail");
    if(detail)detail.textContent="Microphone active · "+micLabel;
    lastMeterUpdate=now;
   }
   if(!micSpeechStartedAt){
    if(!calibrating){
     if(rms>threshold)micAboveCount++;
     else{micAboveCount=0;micNoiseFloor=Math.min(0.01,micNoiseFloor*0.96+rms*0.04);}
     if(micAboveCount>=(bargeInMonitoring?24:3)){
      micSpeechStartedAt=now;
      micLastVoiceAt=now;
      if(bargeInMonitoring&&!bargeInTriggered){
       bargeInTriggered=true;
       bargeInMonitoring=false;
       stopVoicePlayback();
       if(voiceStreamController){voiceStreamController.abort();voiceStreamController=null;}
       setCallState("listening","INTERRUPTED","I'm listening to you.","Sovereign paused. Finish speaking, then I'll respond.");
      }
     }
    }
   }else{
    if(rms>threshold)micLastVoiceAt=now;
    if(now-micLastVoiceAt>=1800||now-micSpeechStartedAt>=45000)finishUtterance();
   }
   if(!micSpeechStartedAt&&now-micCalibrationStartedAt>=12000){
    micDiscard=true;
    stopMicrophone(true);
    setCallState("listening","NO SPEECH DETECTED","I'm still here.","I didn't detect speech. Check the selected microphone and speak a little closer.");
    if(callActive&&session===callSession)listenAgain(500);
    return;
   }
   if(!micFinalizing)micFrame=requestAnimationFrame(inspectLevel);
  };
  micFrame=requestAnimationFrame(inspectLevel);
 }catch(error){
  stopMicrophone(true);
  if(session!==callSession)return;
  voiceBusy=false;
  callActive=false;
  const denied=error.name==="NotAllowedError"||error.name==="SecurityError";
  setCallState("error",denied?"MICROPHONE BLOCKED":"MICROPHONE ISSUE","I couldn't open your microphone.",denied?"Allow microphone access for localhost in Edge site permissions, then start again.":(error.message||"Check your microphone and try again."));
  el("call-interrupt").disabled=true;
  el("call-end").disabled=true;
  el("call-start").disabled=!(apiConnected&&!!active&&!!routerData?.providers?.length&&voiceCapabilities?.available&&(window.speechSynthesis||voiceCapabilities?.speech_output_available));
  notice("Could not open microphone: "+(error.message||error.name),"error");
 }
}
function startRecognition(session){
 if(!callActive||session!==callSession||voiceBusy||micStream)return;

 // Use the authenticated SovereignOS transcription pipeline directly.
 // Avoid browser-native speech recognition, which can hang without results.
 stopStreamingRecognition();
 liveFinalizing=false;
 startBatchRecognition(session);
}
function listenAgain(delay=350){
 clearListenTimer();
 if(!callActive||voiceBusy)return;
 const session=callSession;
 listenTimer=window.setTimeout(()=>{
  listenTimer=null;
  if(callActive&&!voiceBusy&&session===callSession){liveFinalizing=false;startRecognition(session);}
 },Math.max(0,delay));
}

async function startCall(){
 if(!voiceCapabilities?.available||(!window.speechSynthesis&&!voiceCapabilities?.speech_output_available)){
  notice(voiceCapabilities?.reason||"Voice services are still being checked. Reconnect the local API and try again.","warning");
  return;
 }
 if(!routerData?.providers?.length){
  notice("No AI model is configured. Check your configured model providers before starting a call.","warning");
  return;
 }
 if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){
  notice("Live microphone capture is unavailable in this browser. Open SovereignOS in Microsoft Edge.","error");
  return;
 }
 if(!apiConnected||!active){
  notice("Connect the API and select a workspace before starting voice mode.","warning");
  updateCallSupport();
  return;
 }
 if(callActive)return;
 const cloudConsent=await requestCloudProcessingConsent("voice conversation");
 if(cloudConsent===null)return;
 const approved=await inAppConfirm({
  title:"Allow cloud speech recognition for this call?",
  message:"SovereignOS uses your browser speech-recognition service for normal turns. If you interrupt spoken replies, it may send a short microphone recording to Google's speech-recognition service as a fallback. These services may process audio online; SovereignOS does not save the raw recording. If you decline, the microphone will not start.",
  confirmLabel:"Allow for this call"
 });
 if(!approved)return;
 callSession++;
 voiceCloudConsentSession=callSession;
 voiceModelCloudConsentSession=cloudConsent?callSession:0;
 bargeInMonitoring=false;bargeInTriggered=false;
 clearListenTimer();
 stopMicrophone(true);
 stopVoicePlayback();
 voiceBusy=false;
 callActive=true;
 el("call-start").disabled=true;
 el("call-interrupt").disabled=false;
 el("call-end").disabled=false;
 setCallState("connecting","CONNECTING","Opening your voice link…","Requesting microphone access. Allow it if prompted.");
 startRecognition(callSession);
}

function interruptCall(){
 bargeInMonitoring=false;bargeInTriggered=false;
 if(voiceStreamController){voiceStreamController.abort();voiceStreamController=null;}
 callSession++;
 clearListenTimer();
 clearInterval(voiceWaitTimer);
 voiceWaitTimer=null;
 if(voiceTranscriptionController){
  voiceTranscriptionController.abort();
  voiceTranscriptionController=null;
 }
 stopMicrophone(true);
 stopVoicePlayback();
 voiceBusy=false;
 appendTranscript("SYSTEM","Audio interrupted. Playback and any active transcription were stopped.");
 setCallState("idle","INTERRUPTED","Your turn.","Reopening the microphone?");
 if(callActive)listenAgain(650);
}

function endCall(){
 bargeInMonitoring=false;bargeInTriggered=false;
 if(voiceStreamController){voiceStreamController.abort();voiceStreamController=null;}
 callActive=false;
 callSession++;
 clearListenTimer();
 clearInterval(voiceWaitTimer);
 voiceWaitTimer=null;
 if(voiceTranscriptionController){
  voiceTranscriptionController.abort();
  voiceTranscriptionController=null;
 }
 voiceBusy=false;
 stopMicrophone(true);
 stopVoicePlayback();
 el("call-start").disabled=!(apiConnected&&!!active&&!!routerData?.providers?.length&&voiceCapabilities?.available&&(window.speechSynthesis||voiceCapabilities?.speech_output_available));
 el("call-interrupt").disabled=true;
 el("call-end").disabled=true;
 setCallState("idle","STANDING BY","Your AI is ready when you are.","Call ended. Your transcript remains visible until you leave this page.");
 updateCallSupport();
}
el("call-start").onclick=startCall;el("call-end").onclick=endCall;el("call-interrupt").onclick=interruptCall;
el("call-replay").onclick=()=>{if(lastSpokenText)speak(lastSpokenText,callSession,true,true);};
el("run-paint-test").onclick=async()=>{
 const button=el("run-paint-test"),status=el("paint-test-status");
 if(!active){notice("Choose a workspace before creating a Paint illustration.","warning");return;}
 if(!await inAppConfirm({title:"Create and open Paint illustration?",message:"SovereignOS will draw a new sample illustration inside the active workspace's agent folder and open that new BMP in Microsoft Paint. It will not read or change existing personal files.",confirmLabel:"Create and open Paint"}))return;
 setBusy(button,true,"Drawing canvas…");status.textContent="Drawing a new workspace illustration and locating Microsoft Paint…";
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/desktop/paint/test",{method:"POST",body:JSON.stringify({})});
  status.textContent="Paint integration sample "+result.file_name+" created and opened. Saved only in the active workspace agent folder.";
  notice("Paint integration sample created and opened.");
 }catch(error){status.textContent=error.message;notice("Paint integration could not complete: "+error.message,"error");}
 finally{setBusy(button,false);}
};
el("open-latest-paint").onclick=async()=>{
 const button=el("open-latest-paint"),status=el("paint-test-status");
 if(!active){notice("Choose a workspace before opening its Paint illustration.","warning");return;}
 setBusy(button,true,"Opening Paint…");
 try{
  const result=await api("/api/v1/workspaces/"+encodeURIComponent(active)+"/desktop/paint/open-latest",{method:"POST",body:JSON.stringify({})});
  status.textContent="Opened "+result.file_name+" in Microsoft Paint. File: "+result.path;
  notice("Latest workspace illustration opened in Paint.");
 }catch(error){status.textContent=error.message;notice("Could not open the latest Paint illustration: "+error.message,"error");}
 finally{setBusy(button,false);}
};
el("run-libreoffice-test").onclick=async()=>{const button=el("run-libreoffice-test"),status=el("libreoffice-test-status");if(!await inAppConfirm({title:"Create LibreOffice test",message:"SovereignOS will create one new test document in its own agent workspace and ask LibreOffice to open it. It will not inspect or change your existing files.",confirmLabel:"Create and open"}))return;setBusy(button,true,"Creating document…");status.textContent="Creating a local test document and locating LibreOffice…";try{const result=await api("/api/v1/desktop/libreoffice/test",{method:"POST",body:JSON.stringify({})});status.textContent="Opened "+result.file_name+" in LibreOffice. Saved only in the SovereignOS agent workspace.";notice("LibreOffice integration test launched successfully.");}catch(error){status.textContent=error.message;notice("LibreOffice test could not complete: "+error.message,"error");}finally{setBusy(button,false);}};
el("call-text-form").addEventListener("submit",async event=>{
 event.preventDefault();
 const field=el("call-text"),send=el("call-send"),message=field.value.trim();
 if(!message)return;
 if(!apiConnected||!active){notice("Connect the API and choose a workspace before messaging Sovereign.","warning");return;}
 if(!routerData?.providers?.length){notice("No AI model is configured. Add a provider credential to the project's local .env file and restart the API.","warning");return;}
 const cloudConsent=callActive?voiceModelCloudConsentSession===callSession:await requestCloudProcessingConsent("call-text request");
 if(cloudConsent===null)return;
 field.value="";
 field.style.height="48px";
 appendTranscript("YOU",message);
 send.disabled=true;
 try{
  const reply=await sendMessage(message,{voice:callActive,environment:"call",cloudConsent});
  if(!callActive)appendTranscript("SOVEREIGN",reply);
 }catch(error){
  appendTranscript("SYSTEM",error.message||"Message could not be sent.");
  notice(error.message||"Message could not be sent.","error");
 }finally{send.disabled=false;field.focus();}
});
el("call-text").addEventListener("input",event=>{event.target.style.height="48px";event.target.style.height=Math.min(event.target.scrollHeight,132)+"px";});
el("call-attach").onclick=()=>{view("chat");window.setTimeout(()=>el("attach-image").click(),0);};
if("serviceWorker" in navigator)window.addEventListener("load",async()=>{try{if(import.meta.env.DEV){const registrations=await navigator.serviceWorker.getRegistrations();await Promise.all(registrations.map(r=>r.unregister()));if("caches" in window){const keys=await caches.keys();await Promise.all(keys.map(k=>caches.delete(k)));}if(navigator.serviceWorker.controller&&!sessionStorage.getItem("so-dev-worker-cleared")){sessionStorage.setItem("so-dev-worker-cleared","1");window.location.reload();}return;}await navigator.serviceWorker.register(import.meta.env.BASE_URL+"sw.js",{updateViaCache:"none"});}catch(error){console.warn("SovereignOS worker update skipped:",error);}});
view("overview");updateCallSupport();autoConnectLocal();