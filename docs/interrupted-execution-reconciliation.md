# Interrupted execution reconciliation

SovereignOS does not automatically repeat an action when execution stops after its outcome may have become externally visible. Such receipts appear in the workspace-scoped execution recovery queue and the Mission Control recovery panel.

## Operator procedure

1. Open the recovery item in the correct workspace and task.
2. Inspect the external system directly. Do not assume that a timeout or lost worker means the action failed.
3. Choose **verified** only when the intended effect is confirmed. Choose **failed** only when inspection confirms that the intended effect did not occur or did not succeed.
4. Record the verification criterion, the inspection method, and a durable evidence reference. A failure may also include an explanatory note.
5. Submit the reconciliation request. The API refuses while the associated worker still holds a live lease. Once the worker is no longer active, it atomically records verification, step state, receipt state, task audit history, and retires any queued/retryable mission so it cannot repeat the action.

Endpoint:

`POST /api/v1/workspaces/{workspace_id}/agent/tasks/{problem_id}/steps/{step_id}/reconcile-execution`

Example body:

```json
{
  "outcome": "verified",
  "criterion": "The published item is visible and correct",
  "method": "Opened the public item and inspected its contents",
  "evidence_reference": "evidence://audit/confirmed-publication",
  "note": "Inspected by the workspace operator"
}
```

The only accepted outcomes are `verified` and `failed`. Criterion, inspection method, and evidence reference are mandatory. The operation is authenticated and workspace-scoped; an already reconciled receipt cannot be reconciled again.

**Safety boundary:** this endpoint performs database reconciliation only. It never invokes the registered tool, schedules a retry, or repeats the external action. An active worker lease blocks reconciliation; an expired associated mission is moved to a terminal state in the same transaction. If this was the final outstanding step, the transaction advances the task through verification to completed only after confirming every step has a passing verification and every execution receipt is verified. A failed reconciliation leaves the step failed and, when its task was running or verifying, moves the task to failed in the same transaction so it cannot remain falsely active. The task can then enter the normal diagnosis and replanning path.
