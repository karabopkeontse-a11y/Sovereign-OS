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

test("Paint plugin selects an existing workspace image instead of requiring a manually typed path",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/populateWorkspaceImageSelect\(pathInput\)/);
 assert.match(js,/Choose an image from this workspace/);
 assert.match(js,/bmp\|dib\|png\|apng\|jpe\?g\|jpe\|jfif\|gif\|tif\|tiff\|ico\|cur\|webp\|heic\|heif\|hif\|avif/);
 assert.match(js,/No supported raster images found in this workspace/);
 assert.doesNotMatch(js,/pathInput\.type="text";pathInput\.placeholder="paint\/image-name\.png"/);
});
test("an interrupted stream does not expose the raw missing-completion error",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/connection closed before Sovereign confirmed the response/i);
 assert.doesNotMatch(js,/The stream ended before the completion event/);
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
 assert.match(js,/Listening for your interruption/);
});
test("voice turn-taking rejects brief playback interruptions and allows natural speaking pauses",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/micAboveCount>=\(bargeInMonitoring\?24:3\)/);
 assert.match(js,/bargeInMonitoring\?Math\.max\(0\.008,micNoiseFloor\*3\.8\)/);
 assert.match(js,/now-micLastVoiceAt>=1800\|\|now-micSpeechStartedAt>=45000/);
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

 
test("saved-plan execution queues the next registered step instead of launching a separate discussion mission",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.match(js,/const healthRank=\{ready:0,configured:1,stale:2,cooldown:3,offline:4\}/);
 assert.match(js,/defaultSpecialistIds=preferredSpecialists\.slice/);
 assert.match(js,/agentTasksRefreshRequested=true/);
 assert.match(js,/Promise\.resolve\(\)\.then\(loadAgentTasks\)/);
 assert.match(js,/function offerAgentPlanExecution\(taskId\)/);
 assert.match(js,/steps\.findIndex\(step=>!\["verified","cancelled","failed","blocked"\]\.includes\(step\.status\)\)/);
 assert.match(js,/entry\.tool_specs\|\|\[\]/);
 assert.match(js,/runAgentStep\(taskId,step\.id,button\)/);
 assert.match(js,/offerAgentPlanExecution\(result\.task\.id\)/);
 const execution=js.slice(js.indexOf("function offerAgentPlanExecution"),js.indexOf("async function createAgentPlan"));
 assert.doesNotMatch(execution,/runSpecialistGroup\(\)/);
 assert.match(execution,/durable worker executes registered steps/);
 assert.match(execution,/Council discussion is review/);
 assert.match(js,/function collaborationFailureMessage\(value\)/);
 assert.match(js,/No available model completed this stage/);
 assert.match(html,/id="agent-plan-actions"/);
});

test("Morning Intelligence presents a dynamic editorial briefing with expandable, keyboard-accessible tabs",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 for(const tab of ["overview","attention","approvals","schedule","missions","activity"]){
  assert.match(html,new RegExp('data-briefing-tab="'+tab+'"'));
  assert.match(html,new RegExp('data-briefing-panel="'+tab+'"'));
 }
 assert.match(js,/function renderMorningHero/);
 assert.match(js,/function setBriefingTab/);
 assert.match(js,/ArrowRight/);
 assert.match(js,/A decision is waiting on you/);
 assert.match(js,/START HERE/);
 assert.match(js,/document\.createElement\("details"\)/);
 assert.match(css,/\.briefing-hero/);
 assert.match(css,/\.briefing-tab\.active/);
 assert.match(css,/\.briefing-story-card>summary/);
});
test("Agent identities use consistent visual avatars in Intelligence and group discussion",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/function paintAgentAvatar/);
 assert.match(js,/paintAgentAvatar\(view\.avatar/);
 assert.match(js,/paintAgentAvatar\(avatar,role==="user"/);
 assert.match(js,/message-turn message-turn--/);
 assert.match(css,/\.agent-chat-avatar--leader/);
 assert.match(css,/\.agent-chat-avatar--user/);
});
test("Mission Executor and Agent Council are distinct stages",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 for(const tab of ["plan","council"]){
  assert.match(html,new RegExp('data-agent-tab="'+tab+'"'));
  assert.match(html,new RegExp('data-agent-panel="'+tab+'"'));
 }
 assert.match(js,/function setAgentTab/);
});


test("Security Centre explains failed Paint actions and offers redacted diagnostics",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/event\.details\?\.user_message/);
 assert.match(js,/security-event-explanation/);
 assert.match(js,/Copy diagnostic details/);
 assert.match(js,/diagnostic_code:/);
 assert.match(js,/request_id:event\.details/);
});

test("Mission Control has two clear stages and keeps mission details collapsed",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(html,/data-agent-tab="plan">Mission Executor/);
 assert.match(html,/data-agent-tab="council">Agent Council/);
 assert.doesNotMatch(html,/data-agent-tab="queue"/);
 assert.match(html,/<details class="mission-queue-disclosure">/);
 assert.match(html,/<details class="mission-history-disclosure">/);
 assert.match(js,/className="agent-task-details"/);
 assert.match(js,/Execute \/ continue mission/);
 assert.doesNotMatch(js,/Continue safe steps/);
 assert.match(css,/Mission Control: compact by default, details on demand/);
});

test("Overview does not expose legacy desktop test controls",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.doesNotMatch(html,/run-libreoffice-test|run-paint-test|open-latest-paint|Local desktop tools/);
 assert.doesNotMatch(js,/run-libreoffice-test|run-paint-test|open-latest-paint/);
});

test("Primary navigation keeps system controls collapsed",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const nav=html.slice(html.indexOf("<nav"),html.indexOf("</nav>"));
 assert.match(nav,/data-view="agent">◇ Mission Control/);
 assert.match(nav,/<details class="nav-group">/);
 assert.match(nav,/data-view="models"/);
 assert.match(nav,/data-view="security"/);
 assert.doesNotMatch(nav.slice(0,nav.indexOf("<details class=\"nav-group\"")),/data-view="call"/);
 assert.match(nav,/data-view="call"/);
 assert.match(nav,/<summary><span>System<\/span>/);
});

test("Council review is tied to the selected saved mission",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="council-mission-select"/);
 assert.doesNotMatch(html,/id="group-mission"/);
 assert.match(js,/mission_task_id:taskId/);
 assert.match(js,/existing_task_id:taskId/);
 assert.match(js,/council_run_id:runId/);
 assert.match(js,/Send Council recommendation to Executor/);
 assert.match(js,/Council review/);
});

test("Active missions and closed history are separated",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/mission-active-list/);
 assert.match(js,/mission-closed-history/);
 assert.match(js,/closedEntries=data\.tasks\.filter/);
 assert.match(js,/target=isClosed\?closedHost:activeHost/);
});

test("Overview core status is dynamic and does not claim online before connection",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="core-status">CONNECTING/);
 assert.doesNotMatch(html,/ONLINE READY/);
 assert.match(js,/core-status.*CONNECTING/);
 assert.match(js,/core-status.*CORE READY/);
 assert.match(js,/core-status.*OFFLINE/);
 assert.doesNotMatch(html,/hero-proof/);
});

test("Local tool integration requests use inline forms instead of blocking prompts",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/<details class="local-tool-requests">/);
 assert.match(js,/className="local-tool-request-form"/);
 assert.match(js,/What should SovereignOS be able to do with this application/);
 assert.doesNotMatch(js,/window\.prompt\("Describe what SovereignOS should be able to do/);
});

test("Morning Intelligence uses expandable sections instead of six tabs",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.doesNotMatch(html,/data-briefing-tab=/);
 assert.doesNotMatch(js,/function setBriefingTab/);
 assert.match(html,/<details class="briefing-section" open>/);
 assert.match(html,/id="briefing-approvals"/);
 assert.match(html,/id="briefing-schedules"/);
 assert.match(html,/id="briefing-missions"/);
 assert.match(html,/id="briefing-activity"/);
});
