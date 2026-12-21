# SovereignOS consolidated Windows acceptance checklist

**Candidate branch:** `fix/production-preview-readiness`  
**Implementation revision reviewed while preparing this checklist:** `2fb7c356fd2ecfd9412415b3a4ea4edf7cfd422e`  
**Purpose:** One controlled SSD acceptance pass for the current cumulative product candidate. CI is necessary but does not replace this pass.

**GitHub integration stack:** Draft PRs #65–#70 are maintained in dependency order. PR #69 was rebuilt on the current #68 revision, and PR #70 was rebuilt on the updated #69 revision. Verify the exact branch-tip Actions results before synchronizing; this branch is an integration candidate, not a claim of completed live acceptance.

## 0. Protect the SSD before synchronizing

Run from the existing SovereignOS repository root in PowerShell.

```powershell
git status --short
git branch --show-current
git fetch origin
```

Do not run `git clean`, `git reset --hard`, or delete backups, logs, generated files, application folders, or `node_modules` as part of synchronization.

Check whether any currently untracked local file would be overwritten by the candidate branch:

```powershell
$target = "origin/fix/production-preview-readiness"
$targetFiles = @(git ls-tree -r --name-only $target)
$untracked = @(git ls-files --others --exclude-standard)
$collisions = @(
  foreach ($path in $untracked) {
    if (($targetFiles -contains $path) -or
        ($targetFiles | Where-Object {
          $_.StartsWith($path.TrimEnd("/") + "/") -or
          $path.StartsWith($_.TrimEnd("/") + "/")
        })) {
      $path
    }
  }
)
if ($collisions.Count -gt 0) {
  "STOP: resolve these untracked-path collisions before switching:"
  $collisions
} else {
  "No untracked-path collisions detected."
}
```

If any collision is reported, stop and make a separate copy of only those paths before proceeding. Do not overwrite them.

Confirm tracked work is clean before switching:

```powershell
git diff --quiet
if ($LASTEXITCODE -ne 0) { throw "Tracked working-tree changes exist; stop and preserve them." }
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { throw "Staged changes exist; stop and preserve them." }
```

Switch only after the preflight succeeds:

```powershell
if (git show-ref --verify --quiet refs/heads/fix/production-preview-readiness) {
  git switch fix/production-preview-readiness
  if ($LASTEXITCODE -ne 0) { throw "Could not switch to the candidate branch." }
  git pull --ff-only origin fix/production-preview-readiness
} else {
  git switch --track -c fix/production-preview-readiness origin/fix/production-preview-readiness
}
if ($LASTEXITCODE -ne 0) { throw "Candidate branch synchronization failed; do not force the update." }
git rev-parse HEAD
```

Record the actual branch tip with `git rev-parse HEAD`. The implementation revision above is the reviewed baseline, not a permanent branch-head pin. If the branch has advanced, verify the Actions runs for the exact new SHA before acceptance.

## 1. Automated evidence already checked

For implementation revision `2fb7c356fd2ecfd9412415b3a4ea4edf7cfd422e`, the following GitHub Actions checks completed successfully on 14 December 2026:

- Offline SovereignOS suite: **280 tests passed**.
- SovereignOS CI: Python and web jobs passed.
- API/workspace platform validation passed.
- Windows desktop shell static validation passed.
- Web/PWA production build passed.

A Windows desktop validation workflow was also running during checklist preparation; its result must be checked before treating the Windows CI gate as complete. A previous revision (`70e7b71`) produced an Android debug APK artifact named `sovereignos-android-debug-apk`; that artifact is not evidence of a signed production release or a build of every later revision. Re-check Actions for the exact branch tip.

## 2. Desktop launch and recovery

- [ ] Launch the normal desktop entry point from the repository root: `py -3.11 sovereign_os_ultimate.py`.
- [ ] Confirm the production-built SovereignOS interface opens; it must not show a directory listing, blank page, stale bundle, or Vite development screen.
- [ ] Confirm native WebView2 launch works where available; browser fallback remains acceptable when explicitly selected.
- [ ] Confirm the API connects without a manual token prompt.
- [ ] Confirm the active workspace, active model, model health and mission-worker status are visible and truthful.
- [ ] Restart SovereignOS and confirm workspace data, saved conversations, mission history and approvals remain consistent.
- [ ] If startup fails, preserve and inspect `sovereign_workspace/logs/web-build.log`, `sovereign_workspace/logs/vite-preview.log`, `sovereign_workspace/logs/collaboration-diagnostics.log`, and `sovereign-startup.log` where present.

## 3. Workspace isolation and privacy

Use two disposable test workspaces and harmless test content.

- [ ] Confirm the active workspace is unmistakable in the interface.
- [ ] Create separate conversations and files in each test workspace.
- [ ] Switch workspaces and confirm conversations, memories, files, identities, discussions, missions, schedules, plugin configuration/grants, approvals and UI state remain scoped.
- [ ] Attempt direct cross-workspace reads and mutations through supported API paths; confirm the server rejects or returns no unauthorized data.
- [ ] Confirm background mission execution, file discovery, plugin invocation and collaboration history retain the originating workspace.
- [ ] Confirm logs and briefings do not expose prompts, file contents, credentials, private memory context, raw tool payloads or idempotency keys.
- [ ] Confirm no cloud model or cloud speech request occurs without the applicable explicit permission/consent.

## 4. Agent Collaboration and mission lifecycle

- [ ] Open Agent Collaboration as a primary destination; the former Group Mission capability must remain available within this unified experience.
- [ ] Select at least two specialists and start a real mission.
- [ ] Confirm the discussion shows distinct user, specialist and Sovereign Lead messages in chronological order, sourced from persisted discussion records rather than fabricated checkpoint summaries.
- [ ] Confirm proposals, peer reviews, direct replies and the Leader synthesis are distinguishable.
- [ ] Navigate away, return, refresh and reopen the mission; confirm discussion history and the saved Leader report persist.
- [ ] Confirm the stage/checkpoint inspector remains available as a diagnostic view.
- [ ] Test a short/empty primary-model reply and verify a permitted configured fallback continues the same stage without losing workspace context.
- [ ] Test malformed planner output and confirm no partial task is persisted; a valid permitted fallback may produce the plan.
- [ ] Confirm Qwen remains available in the configured candidate pool.
- [ ] Confirm a queued mission is not described as running unless a worker has actually claimed it.
- [ ] Confirm completed, failed, cancelled, blocked and awaiting-approval states have truthful user-visible explanations and recovery actions.

## 5. Approval Centre and trusted plugins

- [ ] Create a harmless approval-gated task and confirm the approval is bound to the exact workspace/action payload.
- [ ] Approve once and verify the task reaches a visible execution result.
- [ ] Reject once and verify no action executes.
- [ ] Complete or cancel a task while an approval is pending; confirm startup/runtime reconciliation removes the stale approval.
- [ ] Attempt to decide a closed approval; confirm the UI explains it is no longer active, says no action ran, and refreshes the Approval Centre and task list.
- [ ] Confirm a closed task is never reopened by a stale approval decision.
- [ ] Confirm the Plugins catalogue distinguishes registered metadata from an executable trusted adapter.
- [ ] Install a first-party workspace plugin in one test workspace; verify it is not installed in another.
- [ ] Grant only the required low-risk capability, enable it, invoke it and verify the durable mission result.
- [ ] Revoke the grant or disable the plugin before dispatch; confirm queued work fails closed and cannot execute.
- [ ] Confirm elevated-risk actions require the persistent Approval Centre flow.
- [ ] Confirm there is no arbitrary package loading, manifest-driven code execution, shell execution, or blind retry of uncertain side effects.

## 6. Workspace files and recoverable edits

- [ ] Search filenames in the active workspace and confirm search does not disclose file contents.
- [ ] List and read only supported files inside the dedicated workspace agent folder.
- [ ] Confirm paths outside the active workspace and external symlink escapes are rejected.
- [ ] Create a harmless Markdown note.
- [ ] Update it through the agent workflow; confirm approval is required and the prior version is preserved in private history.
- [ ] Change the file after planning but before execution; confirm stale-write detection prevents overwriting newer content.
- [ ] Delete through the approved workflow; confirm the file moves to recoverable trash rather than being permanently deleted.
- [ ] Confirm history/trash are hidden from ordinary listing and search and remain workspace-scoped.

## 7. Voice and model reliability

- [ ] Test Call Your Agent with the microphone and confirm visible listening, processing, speaking and interruption states.
- [ ] Test normal speech, natural pauses, a longer utterance, keyboard noise and a genuine spoken interruption.
- [ ] Confirm keyboard activity and UI focus do not interrupt Sovereign's speech.
- [ ] Confirm replay-last-answer works and does not restart microphone capture unexpectedly.
- [ ] Confirm there is no mojibake and punctuation is not read aloud awkwardly.
- [ ] Test Southern African English recognition and inspect which locale actually handled the turn.
- [ ] Test Mandarin speech if available; do not infer accuracy from locale selection alone.
- [ ] Confirm Setswana is not represented as natively supported where only regional-English fallback is available.
- [ ] Confirm cloud speech processing requires the explicit consent path and recordings are not silently persisted.
- [ ] Confirm model health distinguishes configured-but-untested, ready, stale, offline and cooldown states.
- [ ] Confirm a quota/cooldown/provider failure triggers a permitted fallback where possible and the user receives a clear brain-switched/recovery message, not a raw provider stack trace.
- [ ] Confirm model switching preserves the conversation context and does not silently drop earlier turns.
- [ ] Confirm no paid model is enabled or called without explicit user authorization.

## 8. Chat, Paint and practical work

- [ ] Verify long responses and code are not silently truncated; continuation preserves context.
- [ ] Verify Markdown headings, lists, tables, blockquotes, links and code blocks render correctly.
- [ ] Verify copy, local edit/cancel, share and code-copy actions behave as described without silently rewriting server history.
- [ ] Verify safe image and direct-video previews; unsafe HTML or embedded scripts must never execute.
- [ ] Ask Agent Collaboration to create a harmless original illustration in the active workspace.
- [ ] Review and approve the proposed drawing step; verify the saved image is workspace-confined and an existing image is not overwritten.
- [ ] Open the generated image in Microsoft Paint and confirm it can be edited and saved.
- [ ] Treat this as bounded Paint-file generation/opening, not full mouse/keyboard automation of Paint.

## 9. Morning Intelligence, schedules and mission timeline

- [ ] Confirm Morning Intelligence is workspace-scoped and derives status from persisted records.
- [ ] Confirm it does not claim revenue, opportunity validity or external action completion without evidence.
- [ ] Open a mission timeline and verify it shows bounded lifecycle metadata only, not raw prompts, results or private payloads.
- [ ] Create, inspect and cancel a pending schedule where the UI supports it.
- [ ] Confirm timezone and UTC-offset validation, idempotency and workspace isolation.
- [ ] Confirm a promoted or running schedule cannot be cancelled as if it were still pending.
- [ ] Confirm scheduled low-risk plugin actions are re-authorized at dispatch and run at most once.
- [ ] Do not count a capability as VERIFIED merely because its endpoint, UI or automated tests exist.

## 10. Release boundary

Keep this candidate in draft until the consolidated SSD acceptance pass is recorded. Capture the candidate SHA, test date, failed checks and relevant redacted logs.

Still separate from this acceptance pass:

- Multi-user OAuth/tenant identity; the current API uses a single operator bearer-token model.
- Public hosting/domain and production TLS/reverse-proxy operations.
- Signed production Android APK and Play Store publication; signing keys remain owner-controlled.
- Real IoT sensors, MQTT gateway, firmware and physical actuators.
- Apple client and billing/paid entitlement work.

A successful debug APK build is not a signed release. A green CI run is not proof of microphone quality, Paint usability, native WebView2 behavior or end-to-end desktop reliability. Mark only what has actually passed on the target machine.


## 8. Deliverables, workspace files and local creative tools

- Open **Workspace files** from the primary navigation. Confirm the list is scoped to the selected workspace and refreshes after a mission creates an artifact.
- Open a Markdown deliverable, inspect the preview, and use **Save to computer**. Confirm the downloaded copy matches the workspace file.
- Submit a business-building goal in Hustle Pack BW with essential information deliberately omitted. Confirm Sovereign asks up to two focused outcome questions and does not save speculative task steps before answers are supplied.
- Answer the questions and continue planning. Confirm the plan reflects the supplied budget, skills/assets, customer/location and intended outcome rather than inventing them.
- Create an editable ODT document through the Agent Planner. Confirm the document step waits for explicit approval, is saved under the active workspace's `documents` folder, and passes package verification.
- Select the ODT in Workspace files and open it in LibreOffice. Confirm LibreOffice opens the selected workspace document, not a fixed test file or an unrelated personal document.
- Ask Agent Collaboration to create a business launch package. Confirm proposals, peer reviews, agent replies and Leader synthesis are persisted with distinct agent names and roles; confirm the generated Markdown deliverable appears in Workspace files and opens from the mission result.
- Submit an explicitly read-only mission. Confirm it does not create a deliverable file.
- Ask a specialist to create an illustration. Confirm the BMP is saved in the active workspace's `paint` folder and can be opened in Paint.
- Repeat document and illustration tests in a second workspace. Confirm neither workspace can list, read, overwrite or open the other's artifacts.

## 9. Response completion and interface quality

- In Intelligence, request a multi-section answer that is likely to exceed one provider output window. Confirm the response continues from the last visible text without restarting, duplicating or silently truncating sections.
- Repeat in Agent Collaboration with long specialist proposals, peer reviews, direct replies and Leader synthesis. Confirm each saved checkpoint contains the complete response.
- Inspect the UI at desktop and narrow widths. Confirm spacing, readable line length, no overlapping controls, no clipped mission messages, no hidden file actions and no unnecessary card clutter.
- Confirm that a provider ending at its output-token limit is continued where supported; if completion cannot be recovered, the interface must say so rather than imply the answer is complete.

- Select a local-only Specialist team and confirm collaboration stays within the selected local models, including fallback; no cloud provider is silently substituted.
- Select a cloud Specialist and confirm the interface identifies the provider/runtime and asks for explicit cloud-processing consent before queuing the mission. Declining must queue nothing.
- Confirm the Agent Council transcript refreshes its identity roster after the asynchronous worker creates specialist identities, so every proposal, review and reply displays the correct agent name and role.
