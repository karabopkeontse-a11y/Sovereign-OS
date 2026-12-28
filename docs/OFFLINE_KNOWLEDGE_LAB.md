# SovereignOS Offline Knowledge Lab

## Purpose

The Offline Knowledge Lab provides a repeatable, entirely local workflow for
curating workspace-specific procedures, decisions, facts and preferences,
then testing whether the local retrieval layer can find them. It requires only
Python's standard library and the existing SovereignOS SQLite database.

**This is not neural-network fine-tuning.** It trains the local knowledge base
through reviewed examples and evaluates deterministic retrieval. It does not
claim to update model weights or create a general-purpose language model.
That distinction is important on low-memory devices where loading a model may
be unsafe or impossible.

## Import curated examples

Create a UTF-8 JSONL file with one record per line:

```json
{"content":"Run Python unit tests with python -m unittest discover -s tests -v.","kind":"procedure","confidence":0.95}
{"content":"Cloud processing remains disabled unless explicitly authorised.","kind":"decision","confidence":1.0}
```

Import into one existing workspace:

```powershell
python -m sovereign_core.offline_learning --database sovereign_workspace/sovereign_tasks.sqlite3 import --workspace-id YOUR_WORKSPACE_ID --dataset .\training\examples.jsonl
```

Limits: 5 MB per dataset, 5,000 records, and 4,000 characters per record.
Duplicate content within a workspace is skipped. Imports are always unverified;
they do not silently become trusted assistant context. Review and verify them
in the Memory Vault before they are used as trusted conversational context.
No workspace can retrieve another workspace's records.

## Evaluate retrieval

Create a UTF-8 JSON file:

```json
[
  {
    "query": "local Python unit tests",
    "expected_contains": ["python -m unittest"],
    "verified_only": true
  }
]
```

Run:

```powershell
python -m sovereign_core.offline_learning --database sovereign_workspace/sovereign_tasks.sqlite3 evaluate --workspace-id YOUR_WORKSPACE_ID --cases .\training\retrieval-eval.json
```

The report includes passed/failed cases, pass rate and missing expected
phrases. Verified-only retrieval is the default. This is a transparent
retrieval benchmark, not a measure of language-model reasoning quality.

## Export and portability

```powershell
python -m sovereign_core.offline_learning --database sovereign_workspace/sovereign_tasks.sqlite3 export --workspace-id YOUR_WORKSPACE_ID --output .\training\workspace-knowledge.jsonl
```

Exports preserve source, confidence, verification state, status and revision.
Keep exported files in the matching workspace or a protected backup location.
Do not combine unrelated workspaces into one training set unless the user
intentionally reviews and approves that data flow.

## Offline operating boundary

- No HTTP requests, cloud providers, model downloads or API keys are used.
- No automatic chat harvesting occurs.
- Imported examples are unverified until a person reviews them.
- Knowledge remains local and workspace-scoped in the existing SQLite store.
- This lab does not execute shell commands, build software, or fine-tune model
  weights. Use SovereignOS's separately permissioned mission and local-tool
  workflows for approved project actions.
- Back up the SQLite workspace database before large imports or migrations.
