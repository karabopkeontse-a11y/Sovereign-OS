# Workspace Operations Runtime

## Scope

The first-party `sovereign.workspace-operations` plugin exposes workspace-scoped operations through the trusted plugin runtime. It is registered by the built-in workspace plugin bootstrap, but it is not automatically installed or granted to any workspace.

## Capabilities and risk

| Capability | Risk | Behaviour |
|---|---|---|
| `workspace.search_files` | low | Filename-only search; does not read file contents |
| `workspace.create_note` | medium | Creates a new Markdown note; never overwrites |
| `workspace.create_document` | medium | Creates a new ODT document in the workspace documents folder |
| `workspace.update_note` | medium | Updates a Markdown note using a server-captured SHA-256 version |
| `workspace.delete_note` | high | Moves a Markdown note to recoverable workspace trash |
| `workspace.draw_illustration` | medium | Creates a bounded BMP illustration in the workspace Paint folder |
| `workspace.pencil_sketch` | medium | Creates a separate verified sketch and preserves the source |

## Authorization and execution

1. The workspace owner installs the plugin and grants only the capabilities that workspace needs.
2. The agent step must have a persisted approval decision when its mission permission level requires approval.
3. The execution service preflights the workspace plugin grant before claiming a new execution receipt.
4. For elevated-risk operations, the service creates a payload-bound plugin approval and delegates the already-persisted owner approval to that exact request.
5. The plugin runtime rechecks the grant and policy immediately before adapter dispatch.
6. The operation executes only inside the active workspace and is verified by server-side read-back checks.
7. Execution receipts and plugin audit events preserve the result and prevent blind repetition after uncertain failures.

## Desktop access

Paint and document-editor launch actions remain separate built-in desktop plugins. They continue to require their own workspace capability grants and approval-gated runtime invocation; workspace file creation does not itself launch an application.

## Acceptance checks

- No workspace operation runs without the matching installed, enabled, granted capability.
- Elevated writes cannot run without a persisted owner-approved mission step.
- Plugin approval is bound to the exact workspace, capability, payload hash, plugin version, execution target and contract hash.
- Note deletion is recoverable, not permanent.
- Document creation verifies the ODT package and checksum.
- Illustration and sketch outputs are saved and verified inside the active workspace.
- Workspace boundaries remain enforced for all reads and writes.
