export function updateFirstRunGuide({
  document,
  apiConnected,
  active,
  workspaces,
  intelligenceConversation,
}) {
  const get = (id) => document.getElementById(id);
  const steps = [
    {
      check: "first-run-core-check",
      status: "first-run-core-status",
      done: apiConnected,
      waiting: "Waiting for the local engine.",
      ready: "Your local intelligence is connected.",
    },
    {
      check: "first-run-workspace-check",
      status: "first-run-workspace-status",
      done: Boolean(apiConnected && active),
      waiting: "Your projects stay separate.",
      ready: (workspaces.find((workspace) => workspace.id === active)?.name || "Workspace") + " is selected.",
    },
    {
      check: "first-run-chat-check",
      status: "first-run-chat-status",
      done: Boolean(intelligenceConversation),
      waiting: "Ask a question or give Sovereign a task.",
      ready: "Your first conversation has started.",
    },
  ];

  let count = 0;
  for (const [index, step] of steps.entries()) {
    const check = get(step.check);
    const status = get(step.status);
    if (!check || !status) continue;
    if (step.done) {
      count += 1;
      check.textContent = "✓";
      check.classList.add("is-done");
    } else {
      check.textContent = String(index + 1);
      check.classList.remove("is-done");
    }
    status.textContent = step.done ? step.ready : step.waiting;
  }
  const progress = get("first-run-progress");
  if (progress) progress.textContent = count + " of 3 ready";
  return count;
}
