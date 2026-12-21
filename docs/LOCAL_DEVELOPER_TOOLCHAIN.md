# Workspace-local developer tools

The first-party `sovereign.local.developer` plugin exposes a small set of real local development operations to Agent Collaboration. Every operation runs against an existing project folder inside the active workspace's `agent_workspace/<workspace-id>` directory. The agent supplies a workspace-relative `project_path`; it cannot supply an executable or shell command.

## Registered operations

| Capability | Operation | Risk / approval |
|---|---|---|
| `developer.git.init` | Initialize local Git metadata in an imported project, without remotes or network access | High; persisted human approval |
| `developer.git.status` | Read the branch and tracked/untracked-file status of a normal in-workspace Git repository | Low; read-only |
| `developer.python.syntax_check` | Parse up to 250 Python files without executing them | Low; read-only |
| `developer.python.tests` | Run the fixed `python -m unittest discover -s tests -p test*.py -v` command | High; persisted human approval required |
| `developer.node.syntax_check` | Run Node `--check` against one selected JS/MJS/CJS file | Low; syntax-only |

## Safety contract

- The selected project folder must already exist inside the active workspace. Absolute paths, traversal, symbolic links and linked Git worktrees are rejected.
- No arbitrary shell, command string, executable path, Git commit/push/remote mutation, package installation, deployment or network operation is exposed. Git initialization is the only Git write and requires persisted human approval.
- Git status disables terminal prompts, optional locks, system/global Git config and external diff helpers.
- Python and Node test runners use reduced environments that exclude application/provider credentials. Project test code is still arbitrary code: it may access the local machine or network. These capabilities are high risk, require persisted approval and have a 180-second time limit, a 2 MB output ceiling and cancellation checks. A test run must report at least one discovered test to be considered successful. Network isolation is not guaranteed.
- Node syntax checks parse one source file; they do not run it.
- Results are verified server-side before an Agent Collaboration step can be marked complete.
- Plugin installation, enabling and capability grants are workspace-specific. A detected Git/Python/Node executable is not treated as an installed or approved integration.
- The local developer plugin is version 1.2.0. Its additive upgrade from 1.0.0 preserves existing workspace enablement, configuration and permissions; the new Git initialization capability is deliberately not granted to any workspace automatically.

## Acceptance checks

1. Install **Sovereign Local Developer Tools** in the SovereignOS workspace.
2. Grant only the required capabilities and enable the plugin.
3. Import a project ZIP from Workspace Files and confirm its path is `projects/<name>`. The importer accepts up to 12 MB compressed, 20 MB expanded, 500 files and 2 MB per file; it filters secrets, symlinks, dependency caches and unsupported binaries.
4. Initialize local Git metadata through an approved mission, then run Git status, Python syntax, and Node syntax checks. Use the approved Python unittest or Node built-in test runner only after the corresponding mission approval; a zero-test run is reported as failed. Confirm the returned result matches the selected project.
5. Request Python tests and confirm an Approval Centre decision is required before any test process starts.
6. Deny the approval and confirm no test process starts. Approve a separate test mission and confirm its output, exit code and verification receipt are recorded.
7. Repeat from another workspace and confirm the first workspace's project files and plugin grants are not visible.

The Workspace Files surface imports a bounded ZIP archive into `projects/<name>` in the active workspace. The importer rejects traversal, symbolic links, secrets and unsupported file types, skips dependency/build caches, and never executes code or installs dependencies. Git metadata is intentionally not imported; the approved `developer.git.init` capability can initialize a local repository afterward, but does not configure a remote or clone/push. Package installation and Node build/test scripts remain separate follow-on work.
