import test from "node:test";import assert from "node:assert/strict";import{readFile}from"node:fs/promises";const root=new URL("../",import.meta.url);test("PWA manifest is standalone",async()=>{const m=JSON.parse(await readFile(new URL("public/manifest.webmanifest",root),"utf8"));assert.equal(m.display,"standalone");assert.ok(m.icons.length)});test("frontend does not embed provider secrets",async()=>{const s=await readFile(new URL("src/main.js",root),"utf8");assert.doesNotMatch(s,/GROQ_API_KEY|OPENROUTER_API_KEY|NVIDIA_API_KEY/)});test("physical actuation is disabled in UI",async()=>{const s=await readFile(new URL("index.html",root),"utf8");assert.match(s,/Device actuation disabled/)});
test("IoT operations is restored as read-only simulation telemetry",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/data-view="iot"/);
 assert.match(html,/id="view-iot"/);
 assert.match(html,/SIMULATION ONLY/);
 assert.match(html,/Device actuation disabled/);
 assert.match(js,/async function devices\(\)/);
 assert.match(js,/api\("\/api\/v1\/iot\/devices"\)/);
 assert.match(js,/if\(name==="iot"\)devices\(\)/);
 assert.doesNotMatch(html,/actuate device|toggle relay|unlock device/i);
});test("model health distinguishes verified, untested and stale providers",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/configured:"CONFIGURED · NOT YET TESTED"/);
 assert.match(js,/stale:"HEALTH NOT RECENT"/);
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
test("Workspace image editing requests require explicit Paint plugin approval",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const html=await readFile(new URL("index.html",root),"utf8");
 assert.ok(js.includes("/plugins/sovereign.paint/request-approval"));
 assert.ok(js.includes('capability_id:"paint.open_workspace_image"'));
 assert.ok(html.includes('id="open-workspace-file-paint"'));
 assert.ok(!js.includes("/desktop/paint/open-latest"));
});
test("Agent Collaboration renders real persisted multi-speaker discussion turns",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/ONE COORDINATED GROUP CONVERSATION/);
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
 assert.match(js,/Recent plugin missions/);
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
 assert.match(js,/Schedule next step/);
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
 assert.match(js,/sovereign\.inkscape/);
 assert.match(js,/inkscape\.open_workspace_image/);
 assert.match(js,/sovereign\.photoshop/);
 assert.match(js,/photoshop\.open_workspace_image/);
 assert.match(js,/Open a workspace document in Microsoft Word/);
 assert.match(js,/Open a workspace spreadsheet in Microsoft Excel/);
 assert.match(js,/Open a workspace presentation in Microsoft PowerPoint/);
 assert.match(js,/developer\.git\.status/);
 assert.match(js,/developer\.python\.syntax_check/);
 assert.match(js,/developer\.node\.syntax_check/);
 assert.match(js,/Check Python source in a workspace project/);
 assert.match(js,/Check JavaScript source in a workspace project/);
 assert.match(js,/media\.vlc\.open_workspace_video/);
 assert.match(js,/media\.ffmpeg\.convert_video/);
 assert.match(js,/Play a workspace video in VLC/);
 assert.match(js,/Create a 720p workspace video/);
 assert.match(js,/availableFormats/);
 assert.match(js,/formatReady/);
 assert.match(js,/availableFormats\[integration\.format\]===integration\.application/);
 assert.match(js,/The matching Microsoft Office application is not available for/);
 assert.match(js,/Detected · unverified/i);
 assert.match(js,/CONNECTED · READY/);
 assert.match(js,/DETECTED · NO TRUSTED ADAPTER/);
 assert.match(js,/PLUGIN DISABLED/);
 assert.match(js,/ADAPTER UNAVAILABLE/);
 assert.match(js,/PERMISSION NOT GRANTED/);
 assert.match(js,/adapter_health\?\.reason/);
 assert.match(js,/No trusted runtime adapter or required application is available/);
 assert.match(js,/if\(!integration\)\{\s*const requestDetails/);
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
 assert.ok(js.includes("function offerAgentPlanExecution(taskId,targetHost=null,completedCheck=false)"));
 assert.match(js,/steps\.findIndex\(step=>!\["verified","cancelled","failed","blocked"\]\.includes\(step\.status\)\)/);
 assert.match(js,/entry\.tool_specs\|\|\[\]/);
 assert.match(js,/runAgentStep\(taskId,step\.id,button\)/);
 assert.match(js,/offerAgentPlanExecution\(result\.task\.id\)/);
 const execution=js.slice(js.indexOf("function offerAgentPlanExecution"),js.indexOf("async function createAgentPlan"));
 assert.doesNotMatch(execution,/runSpecialistGroup\(\)/);
 assert.match(execution,/Verified steps advance automatically\. Execution pauses for approval or unsupported tools\./);
 assert.match(html,/Council challenges its approach and sends its synthesis back to the same Executor plan/);
 assert.match(html,/id="council-mission-select"/);
 assert.doesNotMatch(html,/id="group-mission"/);
 assert.match(js,/function collaborationFailureMessage\(_diagnostic\)/);
 assert.match(js,/Sovereign could not complete this stage with the selected models/);
 assert.match(html,/id="agent-plan-actions"/);
 assert.match(html,/<details id="agent-execution-receipt"/);
 assert.match(js,/Mission queued · worker active/);
});

test("Morning Intelligence presents a dynamic editorial briefing in compact expandable sections",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.doesNotMatch(html,/data-briefing-tab=/);
 assert.doesNotMatch(js,/function setBriefingTab/);
 assert.match(js,/function renderMorningHero/);
 assert.match(js,/A decision is waiting on you/);
 assert.match(js,/START HERE/);
 assert.match(html,/<details class="briefing-section" open>/);
 assert.match(css,/\.briefing-section/);
 assert.match(css,/\.briefing-story-card>summary/);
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

test("Image tools reuses workspace files instead of maintaining a second upload flow",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.doesNotMatch(html,/id="workspace-image-input"/);
 assert.doesNotMatch(html,/id="workspace-image-upload"/);
 assert.match(html,/Upload new images or videos from Workspace files/);
 assert.match(js,/async function refreshSavedWorkspaceImages/);
 assert.doesNotMatch(js,/async function saveWorkspaceImage/);
});

test("Voice surface shows route type and keeps privacy detail collapsed",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="call-processing-mode"/);
 assert.match(html,/<details class="call-privacy-details">/);
 assert.match(js,/activeModel\.runtime==="local"\?"LOCAL MODEL":"CLOUD MODEL"/);
 assert.match(js,/AUTO ROUTING/);
});
test("scheduled mission history uses the schedule response without an undefined mission reference",async()=>{
 const s=await readFile(new URL("src/main.js",root),"utf8");
 const start=s.indexOf("async function inspectScheduledMissionTimeline(");
 const end=s.indexOf("\nasync function cancelMissionSchedule(",start);
 assert.ok(start>=0&&end>start,"schedule history handler is present");
 const handler=s.slice(start,end);
 assert.match(handler,/const schedule=data\.schedule\|\|\{\}/);
 assert.doesNotMatch(handler,/\bmission\.last_error\b/);
});

test("Mission Control keeps saved mission history discoverable and preserves open details across polling refreshes",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const load=js.slice(js.indexOf("async function loadAgentTasks()"),js.indexOf("function localDateTimeToOffsetIso"));
 assert.match(load,/const renderSignature=JSON\.stringify\(\{tasks:data\.tasks,missions\}\)/);
 assert.match(load,/if\(list\.dataset\.renderSignature===renderSignature\)return/);
 assert.match(load,/queueDisclosure\.open=true/);
 assert.match(load,/const historyWasOpen=existingHistory\?existingHistory\.open:closedEntries\.length>0/);
 assert.match(load,/openTaskDetails\.has\(entry\.task\.id\)/);
 assert.match(load,/card\.dataset\.taskId=entry\.task\.id/);
});
test("completed missions expose a status check without enabling duplicate execution",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/function offerAgentPlanExecution\(taskId,targetHost=null,completedCheck=false\)/);
 assert.match(js,/button\.textContent=completedCheck\?"Check completed mission ↗":"Execute \/ continue mission ↗"/);
 assert.match(js,/const completedAndClosed=entry\.task\.status==="completed"&&entry\.steps\.length>0&&entry\.steps\.every\(step=>\["verified","cancelled","failed","blocked"\]\.includes\(step\.status\)\)/);
 assert.match(js,/\|\|completedAndClosed\)\{\s*offerAgentPlanExecution\(entry\.task\.id,executionHost,completedAndClosed\)/);
 const handler=js.slice(js.indexOf("function offerAgentPlanExecution("),js.indexOf("\nasync function createAgentPlan()"));
 assert.match(handler,/Every saved plan step is already verified or closed\. No duplicate work was queued\./);
});
test("saved Council history cards use the saved run ID without referencing an undefined task entry",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const history=js.slice(js.indexOf("async function loadCollaborationHistory()"),js.indexOf("el(\"refresh-agent-history\")"));
 assert.match(history,/card\.dataset\.runId=String\(run\.id\|\|""\)/);
 assert.doesNotMatch(history,/entry\.task\.id/);
});

test("Council resolves its selected mission through the workspace-scoped task endpoint",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const start=js.indexOf("async function runSpecialistGroup");
 const end=js.indexOf("\nasync function ",start+1);
 const council=js.slice(start,end<0?undefined:end);
 assert.match(council,/\/agent\/tasks\/\"\+encodeURIComponent\(taskId\)/);
 assert.match(council,/task\.id!==taskId/);
 assert.doesNotMatch(council,/\(tasks\.tasks\|\|\[\]\)\.find\(item=>item\.task\?\.id===taskId\)/);
});

test("Agent Council presents one continuous group chat and one Sovereign Lead joint output",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const start=js.indexOf("async function runSpecialistGroup");
 const end=js.indexOf("\nasync function ",start+1);
 const council=js.slice(start,end<0?undefined:end);
 assert.match(council,/ONE COORDINATED GROUP CONVERSATION/);
 assert.match(council,/LIVE GROUP CHAT/);
 assert.match(council,/paintAgentAvatar/);
 assert.match(council,/renderAssistantMarkdown\(jointBody,String\(synthesis\.result\|\|""\)\)/);
 assert.match(council,/SOVEREIGN LEAD · JOINT OUTPUT/);
 assert.doesNotMatch(council,/Independent specialist proposals|Peer reviews and challenges|Direct agent-to-agent replies/);
 assert.match(council,/snapshot\.checkpoints/);
 assert.match(council,/Resume unfinished stages/);
});

test("each named workspace loads a specialist action centre from its authenticated API",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const api=await readFile(new URL("../../sovereign_core/workspace_capabilities.py",root),"utf8");
 assert.match(js,/\/api\/v1\/workspaces\/"\+encodeURIComponent\(workspaceId\)\+"\/capabilities/);
 assert.match(js,/function startWorkspaceAction\(action\)/);
 assert.match(js,/workspaceCapabilitiesCache\[workspaceId\]/);
 assert.match(js,/Installed tools in this workspace/);
 assert.match(js,/adapter_registered/);
 assert.match(js,/permission_granted/);
 assert.match(js,/adapter_health/);
 assert.match(js,/ready_for_execution/);
 assert.match(js,/APPLICATION AVAILABLE/);
 assert.match(js,/ready_for_execution===true/);
 assert.match(js,/ADAPTER REGISTERED · PREFLIGHT PENDING/);
 assert.match(js,/no non-invasive preflight is available/);
 assert.match(js,/Manage workspace tools/);
 assert.match(js,/delete workspaceCapabilitiesCache\[active\]/);
 assert.match(js,/name==="overview"&&active&&apiConnected/);
 assert.match(js,/action\.mode==="mission"/);
 assert.match(js,/Mission planning is not ready yet/);
 assert.match(js,/A workspace response is already running/);
 assert.match(js,/agent-plan-button/);
 assert.match(js,/requestSubmit\(\)/);
 for(const name of ["General","Nikolai Creative Studio","Yard Truths","SmartFlow BW","Opportunity Finder","Social Lead Hunter","Hustle Pack BW","SovereignOS"]){
  assert.ok(api.includes('"'+name+'"'),"missing workspace profile: "+name);
 }
 assert.match(api,/external_side_effects/);
 assert.match(api,/approval_required/);
});
test("workspace action cards are responsive and expose real chat or mission workflows",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/workspace-action-grid/);
 assert.match(js,/Start with an outcome/);
 assert.match(css,/\.workspace-action-card/);
 assert.match(css,/grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
 assert.match(css,/@media\(max-width:760px\)/);
});

test("GitHub self-development connection is workspace-scoped and keeps tokens out of browser storage",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="github-connect-form"/);
 assert.match(html,/id="github-token"/);
 assert.match(html,/id="github-repositories"/);
 assert.match(html,/Contents: read\/write/);
 assert.match(html,/Pull requests: read\/write/);
 assert.match(js,/async function loadGitHubConnection\(\)/);
 assert.match(js,/async function connectGitHub\(event\)/);
 assert.match(js,/async function disconnectGitHub\(\)/);
 assert.match(js,/tokenField\)tokenField\.value=""/);
 assert.match(js,/github-connection-status/);
 assert.match(js,/github\/connect/);
 assert.match(js,/github\/disconnect/);
 assert.match(js,/loadGitHubConnection\(\);loadSecurityOverview\(\)/);
});

test("workspace recovery is exposed and restores archived workspaces without permanent deletion",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="archived-workspace-list"/);
 assert.match(html,/RECOVERY VAULT/);
 assert.match(js,/async function loadArchivedWorkspaces\(\)/);
 assert.match(js,/async function archiveWorkspace\(workspace,button\)/);
 assert.match(js,/async function restoreWorkspace\(workspaceId,button\)/);
 assert.match(js,/method:"DELETE"/);
 assert.match(js,/\/restore/);
 assert.match(js,/Nothing is permanently erased/);
 assert.match(js,/workspace\.name/);
});

test("workspace creation is exposed in the command centre and activates a new isolated space",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/id="workspace-create-form"/);
 assert.match(html,/id="workspace-create-name"/);
 assert.match(js,/async function createWorkspace\(event\)/);
 assert.match(js,/api\("\/api\/v1\/workspaces"/);
 assert.match(js,/active=workspace\.id/);
 assert.match(js,/Its conversations, files, memory and plugin permissions are scoped separately/);
});


test("workspace file browser imports bounded project ZIPs into the active workspace",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const api=await readFile(new URL("../../sovereign_core/api.py",root),"utf8");
 const importer=await readFile(new URL("../../sovereign_core/workspace_projects.py",root),"utf8");
 assert.match(html,/id="workspace-project-upload-input"/);
 assert.match(html,/id="upload-workspace-project"/);
 assert.match(js,/\/projects\/import/);
 assert.match(js,/X-Project-Name/);
 assert.match(js,/No code was executed/);
 assert.match(api,/import_workspace_project_archive/);
 assert.match(api,/developer.node.tests/);
 assert.match(api,/12 \* 1024 \* 1024/);
 assert.match(importer,/MAX_PROJECT_BYTES = 20 \* 1024 \* 1024/);
 assert.match(importer,/credentials_imported/);
 assert.match(importer,/SKIP_DIRECTORIES/);
});


test("Security Centre exposes workspace-scoped WordPress Blogger and Facebook Page connections",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(html,/publishing-wordpress-form/);
 assert.match(html,/publishing-blogger-form/);
 assert.match(html,/publishing-facebook-form/);
 assert.match(html,/publishing-wp-password/);
 assert.match(html,/publishing-blogger-refresh/);
 assert.match(html,/publishing-facebook-token/);
 assert.match(js,/async function loadPublishingConnections\(\)/);
 assert.match(js,/async function connectPublishing\(event,provider\)/);
 assert.match(js,/async function disconnectPublishing\(provider\)/);
 assert.match(js,/publishing\/status/);
 assert.match(js,/path="wordpress"/);
 assert.match(js,/path="blogger"/);
 assert.match(js,/path="facebook"/);
 assert.match(js,/secretIds\.forEach/);
});

test("workspace publishing and extension tools are dispatched through the plugin runtime",async()=>{
 const api=await readFile(new URL("../../sovereign_core/api.py",root),"utf8");
 const execution=await readFile(new URL("../../sovereign_core/agent_execution.py",root),"utf8");
 const tools=await readFile(new URL("../../sovereign_core/agent_tools.py",root),"utf8");
 const extensions=await readFile(new URL("../../sovereign_core/extension_environments.py",root),"utf8");
 assert.match(api,/sovereign\.publishing/);
 assert.match(api,/sovereign\.extensions\.manager/);
 assert.match(execution,/publishing\./);
 assert.match(execution,/extensions\./);
 assert.match(tools,/publishing\.post\.publish/);
 assert.match(tools,/extensions\.dependencies\.install/);
 assert.match(extensions,/--require-hashes/);
 assert.match(extensions,/--only-binary=:all:/);
 assert.match(extensions,/activated": False/);
});

test("Morning Intelligence reports actual scheduler and mission/plugin worker health",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const api=await readFile(new URL("../../sovereign_core/api.py",root),"utf8");
 assert.match(html,/id="briefing-workers"/);
 assert.match(js,/async function loadBriefingWorkerHealth\(\)/);
 assert.match(js,/renderBriefingWorkerHealth\(await api/);
 assert.match(js,/Background execution is not enabled/);
 assert.match(api,/SovereignOS-Mission-Scheduler/);
});
