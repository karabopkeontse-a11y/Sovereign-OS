# SovereignOS GitHub self-development

## Purpose

The Sovereign GitHub Development plugin gives SovereignOS a native, workspace-scoped way to inspect and improve repositories without relying on a ChatGPT GitHub connector. It uses the same trusted plugin runtime, workspace grants and durable Approval Centre as other external integrations.

This is an initial, bounded engineering integration—not unrestricted autonomous repository administration.

## Connect a workspace

1. Open **Security Centre → GitHub self-development** in the intended workspace.
2. Create a GitHub fine-grained personal access token restricted to the exact repositories SovereignOS may access.
3. Grant only:
   - Metadata: read
   - Contents: read and write
   - Pull requests: read and write
   - Checks: read
4. Enter the token and the exact `owner/repository` allowlist.
5. Connect. SovereignOS verifies the GitHub account and that each repository is accessible.
6. Open **Plugins** and explicitly grant only the capabilities this workspace needs. Enable the plugin after granting at least one capability.
7. The workspace action centre performs a non-invasive GitHub connection preflight. Until the token is stored, the credential vault is available and at least one repository is allowlisted, GitHub capabilities are shown as unavailable—not ready.

The token is stored only in an approved native operating-system credential vault. Plugin configuration stores the authenticated account and repository allowlist, never the token. If a supported native vault is unavailable, connection fails closed.

## Registered capabilities

| Capability | Risk | Behaviour |
|---|---|---|
| `github.repository.inspect` | Low | Read repository metadata for an allowlisted repository |
| `github.repository.tree` | Low | List bounded, non-secret repository paths |
| `github.file.read` | Low | Read one bounded UTF-8 source or documentation file |
| `github.checks.read` | Low | Read check-run summaries for an allowlisted branch or commit |
| `github.branch.create` | Medium | Create an isolated `sovereignos/*` branch from an existing ref |
| `github.commit.create` | High | Commit bounded text-file changes to an existing `sovereignos/*` branch |
| `github.pull_request.create` | Medium | Open a draft pull request from an isolated development branch |

Read operations require a workspace grant and enabled plugin but do not require a one-time elevated approval. Branch creation, commits and pull requests require durable Approval Centre decisions.

## Self-development safeguards

- Every workspace has its own token, repository allowlist, plugin installation and capability grants.
- A repository outside the active workspace allowlist is denied.
- Mutations are restricted to branches prefixed `sovereignos/`; the default branch cannot be the commit target.
- Commits use the Git data API and a non-force reference update. Concurrent branch changes fail rather than being overwritten.
- One commit accepts 1–30 text files, at most 40 KB per file and 48 KB total so the complete approval payload remains within the trusted plugin-runtime limit.
- Repository tree results are capped at 150 entries per response. Individual source-file reads are capped at 40 KB and reject credential, database, `.github`, workflow and secret paths.
- The adapter rejects absolute paths, traversal, duplicate paths, credential/database files, `.github/workflows`, `.github/actions`, `.git`, `.ssh`, `secrets`, `node_modules` and `.venv`.
- Pull requests are always opened as drafts.
- There is no merge, release, deployment, secret-reading, workflow-writing or repository-administration capability.
- Disconnecting deletes the local token, clears the allowlist, revokes workspace grants and disables the plugin. Existing remote branches and pull requests are not deleted.
- API responses, audit events and plugin metadata never contain the token.

## Acceptance before production use

- Connect a fine-grained token in one workspace and confirm another workspace remains disconnected.
- Verify an unallowlisted repository is denied.
- Confirm the plugin is disabled and no capability is granted immediately after connection.
- Grant only repository inspection and checks first; confirm both read operations return real GitHub data.
- Approve branch creation and verify the new `sovereignos/*` branch exists at the selected base commit.
- Approve a harmless text-file commit and verify the branch head and file contents.
- Confirm commits to the default branch, protected paths, oversized payloads and force updates are rejected.
- Approve draft pull-request creation and verify GitHub reports a draft.
- Revoke a grant while an approval is pending and confirm dispatch is denied.
- Disconnect and confirm the vault token is removed, grants are revoked and the plugin is disabled.
- Test on the actual target OS credential vault and live GitHub account; CI tests do not prove provider-side token permissions or account configuration.

## Important boundary

SovereignOS can now be given a direct, controlled GitHub development route. It must still work from a trusted local checkout or a separately approved Git transport for build/test execution. GitHub API commits and pull requests alone do not run the repository's test suite; CI check results must be inspected and the target machine must still pass live acceptance.
