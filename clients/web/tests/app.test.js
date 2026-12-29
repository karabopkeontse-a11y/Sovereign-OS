import { updateFirstRunGuide } from "../src/first-run-guide.js";
import test from "node:test";import assert from "node:assert/strict";import{readFile}from"node:fs/promises";const root=new URL("../",import.meta.url);test("PWA manifest is standalone",async()=>{const m=JSON.parse(await readFile(new URL("public/manifest.webmanifest",root),"utf8"));assert.equal(m.display,"standalone");assert.ok(m.icons.length)});test("frontend does not embed provider secrets",async()=>{const s=await readFile(new URL("src/main.js",root),"utf8");assert.doesNotMatch(s,/GROQ_API_KEY|OPENROUTER_API_KEY|NVIDIA_API_KEY/)});test("physical actuation is disabled in UI",async()=>{const s=await readFile(new URL("index.html",root),"utf8");assert.match(s,/Device actuation disabled/)});test("model health distinguishes verified, untested and stale providers",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/configured:"CONFIGURED · NOT YET TESTED"/);
 assert.match(js,/stale:"STALE"/);
 assert.match(js,/CONFIGURED · NOT YET TESTED = provider credentials and client are loaded/);
 assert.match(js,/NOT CONFIGURED = the API process has no credentials for that provider/);
 assert.match(js,/matches\.map\(candidate=>candidate\.model/);
 assert.match(js,/routeStatus=activeModel/);
 assert.doesNotMatch(js,/ROUTING AVAILABLE/);
 assert.match(css,/\.model-unverified/);
});
test("plugin missions clearly surface uncertain external outcomes without inviting replay",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/const uncertain=state==="failed"/);
 assert.match(js,/automatic replay suppressed/);
 assert.match(js,/Reconcile the external action before creating a new mission/);
});
test("optional startup panels report the exact failing service and reason without disconnecting the API",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/name:"Intelligence models",load:models/);
 assert.match(js,/name:"Connected devices",load:devices/);
 assert.match(js,/name:"Approvals",load:approvals/);
 assert.match(js,/name:"Conversations",load:conversations/);
 assert.match(js,/name:"Voice readiness",load:voiceStatus/);
 assert.match(js,/Promise\.allSettled\(panelLoads\.map\(panel=>panel\.load\(\)\)\)/);
 assert.match(js,/reason:result\.reason\?\.message/);
 assert.match(js,/SovereignOS optional panel loading failures/);
 assert.match(js,/Your API connection remains active/);
});
test("workspace responsibility manager uses isolated APIs and exposes bounded review controls",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(html,/id="responsibility-form"/);
 assert.match(html,/id="responsibility-schedule-form"/);
 assert.match(html,/id="responsibility-list"/);
 assert.match(html,/id="responsibility-sources"/);
 assert.match(html,/id="responsibility-tools"/);
 assert.match(js,/\/responsibilities\?limit=100/);
 assert.match(js,/responsibility_due_review|triggers/);
 assert.match(js,/execution was authorized|execution was not authorized|No agent action was authorized/);
 assert.match(js,/Queue trigger review/);
 assert.match(js,/\/agent\/plan/);
 assert.match(js,/allow_cloud_processing:false/);
 assert.match(js,/allowed_tools:item\.allowed_tools/);
 assert.match(js,/No tools or external actions were executed/);
 assert.match(js,/Open mission board/);
 assert.match(js,/JSON\.stringify\(\{evidence\}\)/);
 assert.match(js,/Attach evidence references/);
 assert.match(js,/Workspace files are safely resolved/);
 assert.match(js,/does not prove truth or authorship/);
 assert.match(css,/\.responsibility-card/);
});
test("chat path is workspace scoped",async()=>{const s=await readFile(new URL("src/main.js",root),"utf8");assert.match(s,/api\/v1\/workspaces/)});
test("chat and voice send server-verifiable cloud consent",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/function requestCloudProcessingConsent/);
 assert.match(js,/allow_cloud_processing:allowCloudProcessing/);
 assert.match(js,/voiceModelCloudConsentSession===voiceSession/);
 assert.match(js,/voiceModelCloudConsentSession=cloudConsent\?callSession:0/);
});
test("voice settings expose Southern African and Mandarin recognition with visible fallback",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.match(js,/voiceLanguage:"en-ZA"/);
 assert.match(js,/X-Sovereign-Language/);
 assert.match(js,/data\.fallback_used/);
 assert.match(html,/value="en-ZA"/);
 assert.match(html,/value="zh-CN"/);
 assert.match(html,/regional English fallback/);
});
test("Intelligence, Call Your Agent and voice retain separate conversation contexts",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/conversationStorageKey\(environment,workspaceId=active\)/);
 assert.match(js,/environment==="call"\?callConversation:intelligenceConversation/);
 assert.match(js,/persistConversationContext\("collaboration",collaborationConversation\)/);
 assert.match(js,/el\("call-replay"\)\.onclick=\(\)=>\{if\(lastSpokenText\)speak\(lastSpokenText,callSession,true,true\);\}/);
});
test("Agent Collaboration can create approved Paint artwork and open the latest workspace BMP",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.match(js,/desktop\/paint\/open-latest/);
 assert.match(js,/open-latest-paint/);
 assert.match(html,/id="open-latest-paint"/);
 assert.match(html,/Ask Sovereign in Agent Collaboration to draw an illustration/);
});
test("Agent Collaboration renders real persisted multi-speaker discussion turns",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/LIVE AI GROUP CHAT/);
 assert.match(js,/renderLiveMessages/);
 assert.match(js,/agent-discussions/);
 assert.match(js,/speaker_type/);
 assert.match(css,/\.agent-live-chat/);
 assert.match(css,/\.agent-chat-turn--leader/);
});
test("chat messages are editable, copyable and shareable with rich markdown previews",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/function renderAssistantMarkdown/);
 assert.match(js,/function appendMarkdownInline/);
 assert.match(js,/function copyMessageText/);
 assert.match(js,/action\("Copy"/);
 assert.match(js,/action\("Edit"/);
 assert.match(js,/action\("Share"/);
 assert.match(js,/className="chat-table"/);
 assert.match(js,/className="assistant-video"/);
 assert.match(js,/Save local edit/);
 assert.match(css,/\.chat-table-wrap/);
 assert.match(css,/\.chat-code-block/);
 assert.match(css,/\.message-toolbar/);
});
test("voice workspace exposes replay for the latest spoken answer",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="call-replay"[^>]*disabled>Replay last answer/);
 assert.match(js,/lastSpokenText=spoken/);
 assert.match(js,/el\("call-replay"\)\.onclick/);
 assert.match(js,/allowOutsideCall=false/);
 assert.match(js,/!callActive&&!allowOutsideCall/);
});

test("chat consumes authenticated server-sent text deltas",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/\/chat\/stream/);
 assert.match(js,/Accept":"text\/event-stream"/);
 assert.match(js,/eventName==="delta"/);
 assert.match(js,/onDelta\(delta,fullReply\)/);
 assert.match(js,/eventName==="done"/);
});
test("live voice queues complete phrases while generation continues",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/function createLiveSpeechQueue/);
 assert.match(js,/function takeSpeechPhrases/);
 assert.match(js,/speech\.enqueue\(phrase\)/);
 assert.match(js,/speaking while the rest of the answer is generated/i);
});

test("live voice transcript returns its element for incremental updates",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/function appendTranscript\(who,text\)[^\n]*return item;/);
 assert.match(js,/const transcript=appendTranscript\("SOVEREIGN",""\);transcriptBody=transcript\.querySelector\("p"\)/);
});


test("live voice opens an echo-cancelled microphone monitor during speech playback",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/monitorStarted=true;bargeInMonitoring=true;startBatchRecognition\(session\)/);
 assert.match(js,/echoCancellation:true/);
 assert.match(js,/trackSettings\.echoCancellation===true/);
 assert.match(js,/trackSettings\.echoCancellation===false/);
 assert.match(js,/trackSettings\.echoCancellation!==true/);
 assert.match(js,/Automatic voice interruption is unavailable[\s\S]*?Use Interrupt audio to take your turn/);
 assert.match(js,/Echo cancellation status not reported/);
 assert.match(js,/Listening for your interruption/);
 assert.doesNotMatch(js,/echo cancellation enabled/);
});
test("voice turn-taking rejects brief playback interruptions and allows natural speaking pauses",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/micAboveCount>=voiceStartFrameThreshold\(bargeInMonitoring\)/);
 assert.match(js,/voiceDetectionThreshold\(micNoiseFloor,bargeInMonitoring\)/);
 assert.match(js,/shouldEndVoiceTurn\(now,micLastVoiceAt,micSpeechStartedAt\)/);
 assert.match(js,/micChunks=retainRecentAudioChunks\(micChunks,2\)/);
});
test("automatic barge-in can only be triggered by the microphone analyser",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const trigger=js.indexOf("bargeInTriggered=true");
 const analyser=js.indexOf("const inspectLevel=()=>");
 const end=js.indexOf("micFrame=requestAnimationFrame(inspectLevel)",analyser);
 assert.ok(trigger>analyser&&trigger<end);
 assert.equal(js.indexOf("bargeInTriggered=true",trigger+1),-1);
 assert.ok(js.slice(analyser,end).includes("voiceStartFrameThreshold(bargeInMonitoring)"));
});
test("speaking over Sovereign cancels playback and the active model stream",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/if\(bargeInMonitoring&&!bargeInTriggered\)/);
 assert.match(js,/bargeInTriggered=true/);
 assert.match(js,/stopVoicePlayback\(\)/);
 assert.match(js,/voiceStreamController\.abort\(\)/);
 assert.match(js,/Finish speaking, then I'll respond/);
});
test("manual interrupt and end-call cancel the active voice stream",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/function interruptCall\(\)[\s\S]*?voiceStreamController\.abort\(\)/);
 assert.match(js,/function endCall\(\)[\s\S]*?voiceStreamController\.abort\(\)/);
});
test("voice capture preserves ordered MediaRecorder chunks and asks for cloud consent",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.ok(js.includes("micChunks.push(event.data)"));
 assert.ok(!js.includes("micPreRoll.splice"));
 assert.match(js,/Allow cloud speech recognition for this call/);
 assert.match(js,/X-Sovereign-Cloud-Consent/);
 assert.match(js,/NO SPEECH DETECTED/);
});

test("workspace plugins queue low-risk actions and expose mission results",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/async function queuePluginCapability/);
 assert.match(js,/const endpoint=elevated\?"request-approval":"invoke"/);
 assert.match(js,/const \[catalog,workspace,missionData\]/);
 assert.match(js,/missions=missionData\.missions\|\|\[\]/);
 assert.match(js,/function renderInstalledPlugins\(installed,missions=\[\]\)/);
 assert.match(js,/Workspace plugin missions/);
 assert.match(js,/job\.result\?\.result/);
});

test("Morning Intelligence is a first-class workspace view backed by persisted records",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/data-view="briefing"/);
 assert.match(html,/id="view-briefing"/);
 assert.match(html,/id="briefing-summary"/);
 assert.match(js,/\/briefing\?limit=8/);
 assert.match(js,/async function loadWorkspaceBriefing/);
 assert.match(js,/Morning Intelligence could not be refreshed/);
 assert.match(js,/view-briefing/);
});

test("Morning Intelligence exposes a safe mission lifecycle timeline",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="briefing-mission-timeline"/);
 assert.match(js,/Inspect timeline/);
 assert.match(js,/\/missions\/"\+encodeURIComponent\(missionId\)/);
 assert.match(js,/events\.slice\(-100\)\.reverse\(\)/);
 assert.match(js,/event\.event_type/);
 const timeline=js.slice(js.indexOf("async function inspectMissionTimeline"),js.indexOf("async function loadWorkspaceBriefing"));
 assert.doesNotMatch(timeline,/event\.detail/);
});

test("Morning Intelligence lists and safely cancels pending mission schedules",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="briefing-schedules"/);
 assert.match(js,/\/mission-schedules\?limit=20/);
 assert.match(js,/Cancel schedule/);
 assert.match(js,/async function cancelMissionSchedule/);
 assert.match(js,/mission-schedules\/"\+encodeURIComponent\(scheduleId\)\+"\/cancel/);
 assert.match(js,/This cancels the pending schedule in the active workspace/);
});

test("Agent Collaboration can schedule an eligible registered task step in local time",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/Schedule this step/);
 assert.match(js,/scheduleTime\.type="datetime-local"/);
 assert.match(js,/Intl\.DateTimeFormat\(\)\.resolvedOptions\(\)\.timeZone/);
 assert.match(js,/function localDateTimeToOffsetIso/);
 assert.match(js,/async function createScheduledAgentStep/);
 assert.match(js,/kind:"registered_agent_step",problem_id:task\.id,step_id:step\.id/);
 assert.match(js,/max_attempts:1/);
 assert.match(js,/run_at:runAt,timezone_name:timezoneName,priority:0,max_attempts:1/);
});

test("Agent Collaboration restores saved Leader reports from workspace history",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="agent-run-history"/);
 assert.match(html,/id="agent-run-report"/);
 assert.match(js,/agent-collaboration-runs\?limit=20/);
 assert.match(js,/async function loadCollaborationHistory/);
 assert.match(js,/async function openSavedLeaderReport/);
 assert.match(js,/leader_synthesis/);
 assert.match(js,/Open Leader report/);
});

test("Agent Collaboration exposes workspace-scoped saved run history and Leader report reopening",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="agent-run-history"/);
 assert.match(html,/id="agent-run-report"/);
 assert.match(js,/agent-collaboration-runs\?limit=20/);
 assert.match(js,/async function loadCollaborationHistory/);
 assert.match(js,/async function openSavedLeaderReport/);
 assert.match(js,/leader_synthesis/);
 assert.match(js,/Open Leader report/);
 assert.match(js,/loadCollaborationHistory\(\);loadAgentCouncil/);
});

test("workspace plugins can schedule only the exposed low-risk action path",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/async function schedulePluginCapability/);
 assert.match(js,/\/plugins\/".*\/schedule/);
 assert.match(js,/max_attempts|no automatic retry is allowed/i);
 assert.match(js,/function scheduledIsoWithZone/);
 assert.match(js,/timeZoneName:"longOffset"/);
 assert.match(js,/That local time does not exist in the selected timezone/);
 assert.match(js,/zoneInput\.value="Africa\/Gaborone"/);
});

test("closed approval decisions explain that no action ran and refresh the list",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/approval was closed|task is (?:closed|already closed)/);
 assert.match(js,/This approval is no longer active because its task has closed/);
 assert.match(js,/No action was executed/);
 assert.match(js,/Promise\.allSettled\(\[approvals\(\),loadAgentTasks\(\)\]\)/);
});

test("Agent Collaboration shows bounded filename-search results in task activity",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/event\.event_type==="tool_run"&&event\.output_summary/);
 assert.match(js,/details\.push\(event\.output_summary\)/);
});


test("workspace selection renders workspace-specific capabilities and deliverables",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.match(html,/id="workspace-focus"/);
 assert.match(js,/"Opportunity Finder":\{subtitle:/);
 assert.match(js,/"Social Lead Hunter":\{subtitle:/);
 assert.match(js,/"SmartFlow BW":\{subtitle:/);
 assert.match(js,/function renderWorkspaceProfile/);
 assert.match(js,/Specialist capabilities & deliverables/);
});

test("Sovereign Security Centre displays inventory-only local tool discovery",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.match(html,/data-view="security"/);
 assert.match(html,/id="view-security"/);
 assert.match(js,/async function loadLocalTools/);
 assert.match(js,/\/api\/v1\/local-tools\/scan/);
 assert.match(js,/UNKNOWN · DISABLED/);
});


test("browser plugin UI collects a URL and makes medium-risk approval explicit",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/browser\.open_url/);
 assert.match(js,/Approved website URL/);
 assert.match(js,/Request approval & open/);
 assert.match(js,/payload\.url=url/);
 assert.match(js,/request-approval/);
 assert.match(js,/view\("approvals"\)/);
 assert.match(js,/\["low","medium"\]\.includes\(cap\.risk_level\)/);
});


test("workspace plugin UI exposes the separately granted public web reader for direct and scheduled reads",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/browser\.read_public_page/);
 assert.match(js,/Public page URL for read-only text extraction/);
 assert.match(js,/else if\(cap\.capability_id==="browser\.read_public_page"\)/);
 assert.match(js,/Enter the public page URL you want Sovereign to read/);
 assert.match(js,/async function schedulePluginCapability/);
});

test("Morning Intelligence inspects bounded schedule lifecycle history without exposing payloads",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="briefing-schedule-timeline"/);
 assert.match(js,/Inspect schedule/);
 assert.match(js,/async function inspectScheduledMissionTimeline/);
 assert.match(js,/mission-schedules\/"\+encodeURIComponent\(scheduleId\)/);
 assert.match(js,/events\.slice\(-100\)\.reverse\(\)/);
 const inspect=js.slice(js.indexOf("async function inspectScheduledMissionTimeline"),js.indexOf("async function cancelMissionSchedule"));
 assert.match(inspect,/event\.event_type/);
 assert.doesNotMatch(inspect,/event\.detail|payload_json|payload\.payload/);
});

 
test("agent planner connects saved plans to explicit Agent Council execution and health-aware defaults",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.match(js,/const healthRank=\{ready:0,configured:1,stale:2,cooldown:3,offline:4\}/);
 assert.match(js,/defaultSpecialistIds=preferredSpecialists\.slice/);
 assert.match(js,/agentTasksRefreshRequested=true/);
 assert.match(js,/Promise\.resolve\(\)\.then\(loadAgentTasks\)/);
 assert.match(js,/function offerAgentCouncilExecution\(goal,steps=\[\]\)/);
 assert.match(js,/Saved plan steps to carry into the Agent Council mission/);
 assert.match(js,/offerAgentCouncilExecution\(goal,result\.steps\|\|\[\]\)/);
 assert.match(js,/Start Agent Council execution/);
 assert.match(js,/runSpecialistGroup\(\)/);
 assert.match(js,/function collaborationFailureMessage\(value\)/);
 assert.match(js,/No available model completed this stage/);
 assert.match(html,/id="agent-plan-actions"/);
});

test("Companion Memory Vault exposes explicit save, verify, correction, export and permanent forget controls",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 for(const id of ["memory-vault","memory-vault-form","memory-vault-content-input","memory-vault-kind","memory-vault-save","memory-vault-refresh","memory-vault-export","memory-vault-list"])assert.match(html,new RegExp('id="'+id+'"'));
 assert.match(js,/Memory saved as unverified/);
 assert.match(js,/encodeURIComponent\(memory\.id\)\+"\/verify"/);
 assert.match(js,/method:"PUT",body:JSON\.stringify\(\{content:corrected,kind:memory\.kind,expected_revision:memory\.revision\}\)/);
 assert.match(js,/Forget permanently/);
 assert.match(js,/View history/);
 assert.match(js,/if\(memory.status==="active"\)/);
 assert.match(js,/catch\(error\)\{if\(active!==workspaceAtStart\)return;host\.replaceChildren\(\)/);
 assert.match(js,/method:"DELETE"/);
 assert.match(js,/\/memories\/export/);
});
test("PA commitment capture saves only to the active workspace",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 for(const id of ["pa-commitment-form","pa-commitment-title","pa-commitment-details","pa-commitment-priority","pa-commitment-save"])assert.match(html,new RegExp('id="'+id+'"'));
 assert.match(html,/SAVE ONLY · NO EXECUTION/);
 assert.match(js,/\/agent\/commitments/);
 assert.match(js,/encodeURIComponent\(active\)/);
 assert.match(js,/await loadAgentTasks\(\)/);
});
test("chat exposes the companion interaction stance and sends it with each turn",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="companion-stance"/);
 for(const stance of ["auto","listen","think","act","candid","celebrate","quiet"])assert.match(html,new RegExp('value="'+stance+'"'));
 assert.match(js,/stance:el\("companion-stance"\)\?\.value\|\|"auto"/);
 assert.match(js,/allowedStances\.includes\(prefs\.companionStance\)\?prefs\.companionStance:"auto"/);
 assert.match(js,/prefs\.companionStance=companionStance\.value;savePrefs\(\)/);
 assert.match(js,/allow_cloud_processing:allowCloudProcessing,stance/);
 assert.match(js,/stance=stance\|\|el\("companion-stance"\)\?\.value\|\|"auto"/);
});



test("low-resource compositor class is applied before the stylesheet first paints",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const detector=html.indexOf("navigator.hardwareConcurrency");
 const stylesheet=html.indexOf('./src/style.css');
 assert.ok(detector>=0&&stylesheet>=0&&detector<stylesheet);
 assert.match(html,/so-low-resource-rendering/);
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(css,/\.so-low-resource-rendering \.orb-orbit/);
});

test("dual-core and 4 GB devices activate the stable compositor profile",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.ok(js.includes("navigator.hardwareConcurrency"));
 assert.ok(js.includes("<= 2"));
 assert.ok(js.includes("navigator.deviceMemory"));
 assert.ok(js.includes("<= 4"));
 assert.ok(js.includes('classList.add("so-low-resource-rendering")'));
 assert.ok(css.includes("animation: none !important"));
 assert.ok(css.includes("transition: none !important"));
 assert.ok(css.includes("filter: none !important"));
 assert.ok(css.includes("backdrop-filter: none !important"));
 assert.ok(css.includes(".so-low-resource-rendering .orb-ring"));
 assert.ok(css.includes("display: none !important"));
 assert.ok(css.includes(".so-low-resource-rendering .orb,"));
 assert.ok(css.includes("box-shadow: none !important"));
});

test("Paint mission UI distinguishes a queued launch from a verified visible window",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.ok(js.includes('output.status==="launch_pending"'));
 assert.ok(js.includes('output.window_verified===true'));
 assert.ok(js.includes("matching visible window was not verified"));
 assert.ok(js.includes("Paint window verified"));
});


test("elevated plugin approvals distinguish approval, worker readiness and execution",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.ok(js.includes("Elevated action approval required. No local application action has run."));
 assert.ok(js.includes("Elevated action approval required. No editor has been launched."));
 assert.ok(js.includes('result.worker_enabled?"Approval recorded. Mission "+mission.id.slice(0,8)+" is queued for the local worker; editor launch is not yet confirmed.":"Approval recorded. Mission "+mission.id.slice(0,8)+" is queued, but the local plugin worker is disabled; no editor launch has started."'));
 assert.ok(js.includes("Approval recorded, but no mission was returned. Check Mission Control."));
});


test("elevated approval alert is emitted before navigation and is not delayed by plugin refresh",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const start=js.indexOf("async function queuePluginCapability");
 const end=js.indexOf("function scheduledIsoWithZone",start);
 const flow=js.slice(start,end);
 const notice=flow.indexOf('notice("Elevated action approval required. No local application action has run. Capability: "+cap.capability_id');
 const navigate=flow.indexOf('view("approvals")',notice);
 assert.ok(notice>=0&&navigate>notice,"approval notice must be emitted before Approval Centre navigation");
 assert.ok(!flow.slice(0,notice).includes("await loadPlugins()"),"plugin catalogue refresh must not delay the approval alert");
});

test("Approval Centre visibly labels plugin requests as elevated actions",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.ok(js.includes('heading.textContent=isResponsibilityReview?(responsibilityReReview?"Follow-up evidence review · ":"Responsibility review · ")+a.task_title:pluginRequest?"Elevated action approval · "+a.plugin_name:a.task_title;'));
 assert.ok(js.includes('notice("Elevated action approval required. No local application action has run.'));
 assert.match(html,/<div id="notification-stack" class="notification-stack" role="status" aria-live="polite"/);
});

test("first-run overview gives new users clear, human-language starting points",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(html,/id="quickstart-title">Make SovereignOS yours\./);
 assert.match(html,/Start a conversation/);
 assert.match(html,/Open Mission Control/);
 assert.match(html,/Explore workspaces/);
 assert.match(html,/id="mode">STARTING/);
 assert.match(css,/\.quickstart-grid/);
 assert.match(css,/@media\(max-width:900px\)\{\.quickstart-grid\{grid-template-columns:1fr\}/);
});

test("first-run guide reflects real connection, workspace and conversation state",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const guide=await readFile(new URL("src/first-run-guide.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(html,/id="first-run-title">Your first steps/);
 assert.match(html,/id="first-run-core-status"/);
 assert.match(html,/id="first-run-workspace-status"/);
 assert.match(html,/id="first-run-chat-status"/);
 assert.match(js,/function updateFirstRunGuide\(\)/);
 assert.match(guide,/done:\s*apiConnected/);
 assert.match(guide,/done:\s*Boolean\(apiConnected\s*&&\s*active\)/);
 assert.match(guide,/done:\s*Boolean\(intelligenceConversation\)/);
 assert.match(js,/intelligenceConversation=item\.id;persistConversationContext\("intelligence",item\.id\);updateFirstRunGuide\(\);/);
 assert.match(js,/intelligenceConversation=null;persistConversationContext\("intelligence",null\);updateFirstRunGuide\(\);/);
 assert.match(js,/updateFirstRunGuide\(\)/);
 assert.match(css,/\.first-run-steps/);
});


test("first-run guide updates actual step state and progress", () => {
 const ids = [
  "first-run-core-check", "first-run-core-status",
  "first-run-workspace-check", "first-run-workspace-status",
  "first-run-chat-check", "first-run-chat-status", "first-run-progress",
 ];
 const elements = new Map(ids.map(id => [id, {
  textContent: "",
  classes: new Set(),
  classList: {
   add(name) { elements.get(id).classes.add(name); },
   remove(name) { elements.get(id).classes.delete(name); },
   contains(name) { return elements.get(id).classes.has(name); },
  },
 }]));
 const document = { getElementById: id => elements.get(id) || null };
 const state = {
  document, apiConnected: false, active: "", workspaces: [],
  intelligenceConversation: null,
 };
 assert.equal(updateFirstRunGuide(state), 0);
 assert.equal(elements.get("first-run-progress").textContent, "0 of 3 ready");
 assert.equal(elements.get("first-run-core-check").textContent, "1");
 assert.equal(elements.get("first-run-core-status").textContent, "Waiting for the local engine.");
 assert.equal(elements.get("first-run-workspace-check").textContent, "2");
 assert.equal(elements.get("first-run-chat-check").textContent, "3");

 state.apiConnected = true;
 state.active = "general";
 state.workspaces = [{ id: "general", name: "General" }];
 assert.equal(updateFirstRunGuide(state), 2);
 assert.equal(elements.get("first-run-progress").textContent, "2 of 3 ready");
 assert.equal(elements.get("first-run-core-check").classList.contains("is-done"), true);
 assert.equal(elements.get("first-run-workspace-check").textContent, "✓");
 assert.equal(elements.get("first-run-workspace-status").textContent, "General is selected.");
 assert.equal(elements.get("first-run-chat-check").classList.contains("is-done"), false);

 state.intelligenceConversation = "conversation-123";
 assert.equal(updateFirstRunGuide(state), 3);
 assert.equal(elements.get("first-run-progress").textContent, "3 of 3 ready");
 assert.equal(elements.get("first-run-chat-check").textContent, "✓");
 assert.equal(elements.get("first-run-chat-status").textContent, "Your first conversation has started.");
});

test("Local Brain controls are explicit, status-driven and memory guarded",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(html,/id="local-brain-start"/);
 assert.match(html,/id="local-brain-stop"/);
 assert.ok(js.includes('"/api/v1/local-brain/status"'));
 assert.ok(js.includes('"/api/v1/local-brain/start"'));
 assert.ok(js.includes('"/api/v1/local-brain/stop"'));
 assert.match(js,/DEFERRED · LOW MEMORY/);
 assert.match(html,/Start Local Brain/);
 assert.match(html,/id="local-brain-stop"[^>]*>Stop/);
 assert.match(js,/inAppConfirm\(\{title:"Stop Local Brain\?"/);
 assert.match(js,/another local inference server is still responding and remains unmanaged/);
 assert.match(css,/\.local-brain-panel/);
});


test("responsibility manager renders workspace-scoped mission-control status", async () => {
 const js=await readFile(new URL("../src/main.js",import.meta.url),"utf8");
 assert.match(js,/\/api\/v1\/workspaces\/"\+encodeURIComponent\(workspaceAtStart\)\+"\/mission-control/);
 assert.match(js,/function renderResponsibilities\(items,message="",missionControl=null\)/);
 assert.match(js,/responsibility_counts/);
 assert.match(js,/scheduled_review_count/);
 assert.match(js,/pending_review_count/);
 assert.match(js,/RECENT CHECK-INS/);
 assert.match(js,/REVIEW DECISIONS & EVIDENCE HISTORY/);
 assert.match(js,/entry\.can_request_re_review/);
 assert.match(js,/follow_up_mission_id/);
 assert.match(js,/Continue that review here, even after leaving Approval Centre/);
 assert.match(js,/responsibility_re_review/);
 assert.match(js,/\/re-review/);
 assert.match(js,/Queue one re-review/);
 assert.match(js,/ready_for_human_review/);
 assert.match(js,/entry.review_status/);
 assert.match(js,/Review-only queue\. No responsibility execution is authorized/);
});


test("Approval Centre distinguishes responsibility review dispositions from executable approvals", async () => {
 const js=await readFile(new URL("../src/main.js",import.meta.url),"utf8");
 assert.match(js,/approval_type==="responsibility_review"/);
 assert.match(js,/Accept review/);
 assert.match(js,/Request changes/);
 assert.match(js,/Reject review/);
 assert.match(js,/reviews\/"\+encodeURIComponent\(item\.mission_id\)\+"\/decision/);
 assert.match(js,/No work was authorized or executed/);
 assert.match(js,/verified_evidence_count/);
 assert.match(js,/A text match does not prove truth/);
 assert.match(js,/Queue one re-review/);
 assert.match(js,/\/re-review/);
 assert.match(js,/workspace:\/\/relative\/path\.txt/);
});
