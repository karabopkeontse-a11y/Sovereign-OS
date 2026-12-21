# SovereignOS Extension SDK and dependency toolchain

## Purpose

SovereignOS must support tools that were not known when the base installer shipped. A tool integration is a versioned capability contract plus a trusted adapter—not merely an executable found on PATH or a plugin card in the UI.

## Extension lifecycle

1. Discover a local application or remote service without launching it or reading credentials.
2. Request the exact workflow the user wants. Discovery never grants access.
3. Describe the extension using a declarative manifest: stable plugin ID, version, capability IDs, risk levels, execution targets and input/output contracts.
4. Review the adapter source, publisher identity, permissions, network destinations, file scope and failure behavior.
5. Prepare dependencies through Sovereign Extension Manager. Each workspace and extension version receives a separate virtual environment.
6. Verify dependencies using a SHA-256-pinned lock file, binary wheels only, pip check, time limits and bounded output.
7. Register trusted adapter code through the explicit SovereignOS adapter registry. A manifest cannot import arbitrary Python modules or register executable handlers.
8. Install disabled, then grant capabilities individually per workspace.
9. Execute through the plugin runtime with cancellation, approval, audit and server-side verification.
10. Update or remove through a reviewed versioned lifecycle with recovery of the previous known-good environment.

## Dependency installation contract

sovereign.extensions.manager provides:
- extensions.environment.inspect — inspect a Python dependency environment.
- extensions.dependencies.install — high-risk, approval-gated Python wheel installation.
- extensions.environment.remove — high-risk, approval-gated Python environment removal.
- extensions.node.environment.inspect — inspect an npm dependency environment.
- extensions.node.dependencies.install — high-risk, approval-gated npm installation.
- extensions.node.environment.remove — high-risk, approval-gated npm environment removal.

Python requirements must be pinned and include SHA-256 hashes, for example:

    requests==2.32.3 --hash=sha256:REPLACE_WITH_64_HEX_WHEEL_DIGEST

Only 1–12 unique pinned packages are accepted per install. URLs, editable installs, unpinned versions and source distributions are rejected. Installation uses a private venv under the active workspace's .sovereign/extensions/plugin-id/version directory; it does not modify the base SovereignOS Python environment. The install is complete only after pip check passes and an ownership marker is atomically written.

Important: installed dependencies are not activated code. SovereignOS does not import third-party extension modules just because their dependencies were installed. A separately reviewed trusted adapter is required. This avoids treating arbitrary package metadata as executable instructions.

## Runtime adapter contract

Adapters must:
- expose declared capabilities and strict JSON input/output schemas;
- receive only the active workspace identity and scoped paths;
- use no shell command strings or model-supplied executable paths;
- declare local/cloud execution targets and risk levels;
- use explicit network host allowlists and credential-vault references;
- enforce cancellation, deadlines, bounded output and idempotency where possible;
- never log secrets or raw private payloads;
- return evidence that the requested effect occurred;
- fail closed if the runtime, grant, adapter or dependency health check is unavailable.

Node dependencies are installed with npm ci and npm ls verification. The lock file must match package.json, resolve packages only from registry.npmjs.org and include integrity hashes. npm lifecycle scripts, audit and automatic funding prompts are disabled. Python uses binary wheels only and requires hashes.

The current SDK is a trusted-adapter extension point, not an unrestricted arbitrary-code sandbox. A virtual environment isolates Python packages but does not by itself isolate filesystem access, network access or operating-system privileges. Do not claim otherwise. Untrusted third-party code requires a platform sandbox backend before it can be activated.

## Local developer workflow

The current first-party local developer adapter provides bounded Git status/init, Python syntax/tests and Node syntax checks. Python tests require persisted approval because project tests are executable code and are not guaranteed to be network-isolated. Package installation and build/test actions for arbitrary projects must use a reviewed extension adapter and an explicit approval flow; never expose a general shell.

## Capability readiness

A capability is not READY merely because its executable exists. Readiness must consider:
- adapter registered and healthy;
- dependency environment verified where required;
- application/service installed and reachable;
- workspace plugin installed and enabled;
- exact capability grant present;
- required credential connection present;
- required resource and platform permissions available.

If any prerequisite is missing, show the precise blocker and a repair action. Never silently skip a step or report success based on process launch alone.
