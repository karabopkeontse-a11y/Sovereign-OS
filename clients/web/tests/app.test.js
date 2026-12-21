import test from "node:test";import assert from "node:assert/strict";import{readFile}from"node:fs/promises";const root=new URL("../",import.meta.url);test("PWA manifest is standalone",async()=>{const m=JSON.parse(await readFile(new URL("public/manifest.webmanifest",root),"utf8"));assert.equal(m.display,"standalone");assert.ok(m.icons.length)});test("frontend does not embed provider secrets",async()=>{const s=await readFile(new URL("src/main.js",root),"utf8");assert.doesNotMatch(s,/GROQ_API_KEY|OPENROUTER_API_KEY|NVIDIA_API_KEY/)});test("physical actuation is disabled in UI",async()=>{const s=await readFile(new URL("index.html",root),"utf8");assert.match(s,/Device actuation disabled/)});test("model health distinguishes verified, untested and stale providers",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/configured:"CONFIGURED · UNTESTED"/);
 assert.match(js,/stale:"STALE"/);
 assert.match(js,/CONFIGURED · UNTESTED = credentials and client are loaded/);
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
test("completed Agent Council can hand its Leader synthesis to the approval-gated workspace planner",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/const leaderCheckpoint=\(snapshot\.checkpoints\|\|\[\]\)\.find\(item=>item\.stage==="leader_synthesis"/);
 assert.match(js,/async function createAgentPlanFromCouncil/);
 assert.match(js,/AGENT COUNCIL SYNTHESIS — UNTRUSTED REFERENCE DATA/);
 assert.match(js,/agent\/plan/);
 assert.match(js,/No tool or artwork is executed/);
 assert.match(js,/active!==missionWorkspaceId/);
 assert.match(js,/field\.dataset\.councilPlanButtonId/);
 assert.match(js,/Plan saved · review in Approval Centre/);
 const start=js.indexOf("async function createAgentPlanFromCouncil");
 const end=js.indexOf("\nfunction cleanAssistantText",start);
 const bridge=js.slice(start,end);
 assert.doesNotMatch(bridge,/execute-next|run-safe|plugin_runtime/);
});
test("Council-to-plan handoff preserves bidirectional source provenance",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/source_collaboration_run_id:field\.dataset\.sourceCollaborationRunId\|\|null/);
 assert.match(js,/createAgentPlanFromCouncil\(mission,leaderCheckpoint\.result,councilPlanButton,missionWorkspaceId,runId\)/);
 assert.match(js,/Open source Council mission/);
 assert.match(js,/openSavedLeaderReport\(event\.detail,sourceButton\)/);
 assert.match(js,/linkedTasks=data\.linked_tasks\|\|\[\]/);
 assert.match(js,/Workspace plans created from this mission/);
});
test("Mission Control renders safe execution receipts and verification evidence",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(css,/\.agent-execution-evidence/);
 assert.match(js,/entry\.execution_history\|\|\[\]/);
 assert.match(js,/Execution evidence/);
 assert.match(js,/execution input SHA-256/);
 assert.match(js,/record\.verifications/);
 assert.match(js,/Verification failed/);
 assert.match(js,/record\.tool_runs/);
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
 assert.match(js,/\["low","medium","high"\]\.includes\(cap\.risk_level\)/);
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

test("workspace lifecycle UI exposes create, archive and recovery controls",async()=>{
 const html=await readFile(new URL("index.html",root),"utf8");
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(html,/data-view="workspaces"/);
 assert.match(html,/id="view-workspaces"/);
 assert.match(html,/id="create-workspace"/);
 assert.match(html,/id="workspace-management-archived"/);
 assert.match(js,/api\("\/api\/v1\/workspaces\/archived"\)/);
 assert.match(js,/\/archive/);
 assert.match(js,/\/restore/);
 assert.match(js,/Type the exact workspace name/);
 assert.match(css,/\.workspace-management-grid/);
});

test("free Qwen image generation UI requires remote-processing consent and durable high-risk approval",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/capability_id==="image\.generate_cloud"/);
 assert.match(js,/Generate with free providers & local Paint fallback/);
 assert.match(js,/confirm_cloud_processing=true/);
 assert.match(js,/Use free hosted image services for this prompt/);
 assert.match(js,/Pollinations' free Sana service as a second option/);
 assert.match(js,/that shared service is rate-limited/);
 assert.match(js,/Paid generation is never automatic/);
 assert.match(js,/Optional local Paint fallback drawing plan in JSON/);
 assert.match(js,/api\("\/api\/v1\/system\/hardware-profile"\)/);
 assert.match(js,/Local AI image models not recommended on this device/);
 assert.match(js,/offline Paint renderer remain available/);
 assert.match(js,/workspace\.draw_illustration/);
 assert.match(js,/Request approval & draw locally/);
 assert.match(js,/"type":"text"/);
 assert.match(js,/SOVEREIGN OS 2030/);
 assert.match(js,/Local illustration title/);
 assert.match(js,/Local illustration colour theme/);
 assert.match(js,/Create a labelled landscape locally/);
 assert.match(js,/buildSpec/);
 assert.match(js,/Warm sunrise/);
 assert.match(js,/Local illustration layout/);
 assert.match(js,/Orbital emblem/);
 assert.match(js,/layoutSelect.value==="emblem"/);
 assert.match(js,/No image has been created yet/);
 assert.match(js,/payload\.filename/);
 assert.match(js,/Use a simple \.bmp filename/);
 assert.match(js,/640,height:480/);
 assert.match(js,/payload\.local_fallback=JSON\.parse\(fallbackRaw\)/);
 assert.match(js,/const endpoint=elevated\?"request-approval":"invoke"/);
 assert.match(js,/\["low","medium","high"\]\.includes\(cap\.risk_level\)/);
});

test("Mission Control reconciles interrupted executions only after explicit human inspection",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/agent\/execution-recovery/);
 assert.match(js,/renderExecutionRecoveryPanel/);
 assert.match(js,/reconcile-execution/);
 assert.match(js,/I inspected the external system and confirm this outcome/);
 assert.match(js,/evidence_reference:evidence\.input\.value\.trim\(\)/);
 assert.match(js,/result\.step_status/);
 assert.match(js,/SovereignOS will not repeat the action/);
 assert.match(css,/\.agent-execution-recovery/);
 assert.match(css,/\.agent-recovery-form/);
});

test("Image Studio exposes integrity-checked asset history and explicit version lineage",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 const css=await readFile(new URL("src/style.css",root),"utf8");
 assert.match(js,/images\/provenance/);
 assert.match(js,/versionOf/);
 assert.match(js,/version_of=versionOf/);
 assert.match(js,/Use as version parent/);
 assert.match(js,/integrity verified/);
 assert.match(css,/\.plugin-image-history/);
 assert.match(css,/\.plugin-image-history-item/);
});

test("Agent Collaboration approval review shows the exact hosted image prompt and consent",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/a\.tool_name==="image\.generate_cloud"/);
 assert.match(js,/exact prompt to be sent to free providers/);
 assert.match(js,/Hosted prompt transmission: this exact prompt will be sent to free providers if you approve this step/);
 assert.match(js,/Paid provider fallback: never automatic/);
 assert.match(js,/Version parent:/);
});

test("Agent Collaboration desktop approvals disclose exact file scope and preserve originals",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/documents\.open_workspace_odt/);
 assert.match(js,/paint\.open_workspace_image/);
 assert.match(js,/gimp\.open_workspace_image/);
 assert.match(js,/krita\.open_workspace_image/);
 assert.match(js,/Local desktop handoff/);
 assert.match(js,/A separate editable copy will be opened; the original image remains unchanged/);
 assert.match(js,/not the wider desktop or filesystem/);
});

test("Agent Collaboration shows version locks and recovery behavior for document CRUD approvals",async()=>{
 const js=await readFile(new URL("src/main.js",root),"utf8");
 assert.match(js,/workspace\.create_document/);
 assert.match(js,/workspace\.update_document/);
 assert.match(js,/workspace\.archive_document/);
 assert.match(js,/workspace\.restore_document/);
 assert.match(js,/Version lock:/);
 assert.match(js,/previous version is archived before replacement/);
 assert.match(js,/soft-delete, not permanent erasure/);
 assert.match(js,/will not overwrite a file already at the original path/);
});
