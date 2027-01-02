# SAI local knowledge grounding

## Purpose

This slice adds a small, dependency-free retrieval layer for local SovereignOS
knowledge files and an authenticated API endpoint that can answer from retrieved
evidence using configured local model candidates only.

It is deliberately independent of the language model. The retrieval layer can
continue to work when the model is replaced.

## Retrieval design

- Reads only `.txt`, `.md` and `.rst` files.
- Reads only from the configured knowledge directory; it does not scan the
  computer or workspace tree.
- Refuses symlinks and paths that resolve outside the knowledge root.
- Limits discovery to 80 files, 512 KiB per file, 4 MiB total, and three
  directory levels.
- Splits documents into heading/paragraph passages and ranks them with bounded
  lexical scoring. No embeddings, model download, GPU, or network call is used.
- Returns relative source paths, section headings and the exact excerpts supplied
  to the model.
- Caps the number and total character count of passages per request.

Set `SOVEREIGN_KNOWLEDGE_DIR` to the user's local knowledge directory. For the
test installation used during development, that is:

```text
C:\\SovereignOS\\knowledge
```

If the setting is absent, the API checks `knowledge` under the application
project root.

## Local-only answer endpoint

Authenticated endpoint:

```http
POST /api/v1/intelligence/local/ask
Authorization: Bearer <SOVEREIGN_API_TOKEN>
Content-Type: application/json
```

Example request:

```json
{
  "question": "What does SAI stand for?",
  "max_tokens": 48,
  "max_passages": 3
}
```

The endpoint:
1. Retrieves relevant passages from the local knowledge directory.
2. Returns `insufficient_evidence` without invoking any model when no passage
   matches.
3. Selects only candidates whose runtime is explicitly marked `local`.
4. Calls the model router with that restricted candidate-index list and a
   bounded output-token limit.
5. Returns the answer, model identity and source excerpts.

Cloud candidates are excluded at the router invocation boundary. If no local
candidate is configured, the endpoint returns an error rather than falling
back to cloud. The response marks `offline_verified: false`: a loopback local
model response is not proof that the machine has been physically disconnected
from the internet.

The `grounding` field intentionally says
`retrieved_evidence_supplied_not_independently_verified`. A small language
model can still misread or overstate evidence. The returned excerpts let the
client display provenance, and later validation work must check answer claims
against those excerpts before this is treated as production-grade grounded Q&A.

## API response states

- `answered`: a local model returned text after receiving retrieved excerpts.
- `insufficient_evidence`: retrieval found no matching passage; no model call
  was made.
- HTTP 409: no explicitly configured local model candidate exists.
- HTTP 503: the local model invocation failed. No cloud fallback is attempted.

## Resource profile

The retrieval layer is designed for low-memory devices: standard-library only,
bounded file reads, lexical ranking, no vector database and no embedding model.
The local model remains the main memory consumer. Context and output sizes should
be tuned from measurements on the target hardware.

## Current boundary

This is an authenticated backend API slice. It does not yet replace the general
chat route or claim full SAI interface integration. UI integration, stronger
claim-level answer validation, physical-offline acceptance, and benchmarking
larger model candidates remain separate acceptance milestones.
