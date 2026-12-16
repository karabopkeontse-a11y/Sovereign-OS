# Local Tool Discovery and Security Centre

## Scope
SovereignOS performs a bounded local application inventory at startup. Discovery is
read-only: it does not launch programs, install packages, import third-party code,
inspect browser profiles, read credentials, or grant permissions.

Known applications receive conservative capability *candidates*. Unknown executables
remain unclassified with no capabilities. A detected path is not proof of publisher
identity or safety; integration requires a separate review and trusted adapter.

## Initial capability catalogue
- Browsers: the first-party `sovereign.browser` plugin can open one user-approved HTTP/HTTPS URL in the system default browser. It is medium risk and requires the workspace grant plus a durable human approval for each launch. It cannot read page contents, click controls, submit forms or access browser credentials.\n- Microsoft Paint: the first-party `sovereign.paint` plugin can open one verified BMP from the active workspace's `paint/` folder. It reuses the existing path-confinement and BMP-integrity checks, requires a workspace grant and a durable approval per launch, and opens a uniquely named editable copy so the source image remains intact.
- Paint and image editors: open a workspace-owned image for manual editing.
- Office applications: open a workspace-owned document for manual editing.
- Communication applications: application presence only until a provider-specific,
  authenticated and permissioned adapter exists.
- Developer and media tools: presence/diagnostic discovery only.

## Security Centre
The Security Centre should expose discovery inventory, trust and signature status,
workspace grants, approval history, plugin audit events, active sessions, and recovery
actions. Security-sensitive controls must fail closed. Unknown tools are never enabled
automatically. Plugin manifests remain descriptive data; only application-shipped,
reviewed adapters can execute.

## Known limitations
Local tool discovery is an inventory foundation, not a universal plugin installer. The browser URL opener is a narrow working adapter, not a full browser agent. The Paint adapter opens a verified workspace BMP for manual editing; it does not yet import arbitrary uploaded image formats or perform automated pencil-sketch transformations.
It does not claim that Facebook, Blogger, YouTube, WhatsApp, email, or game automation
is available merely because a browser or application is installed. Those integrations
need explicit provider adapters, account consent, narrow scopes, and user approval for
publishing, messaging, purchases, or competitive multiplayer actions.
