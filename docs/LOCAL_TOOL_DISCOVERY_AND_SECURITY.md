# Local Tool Discovery and Security Centre

## Scope
SovereignOS performs a bounded local application inventory at API startup and on
demand. Discovery is read-only: it does not launch programs, install packages, import
third-party code, inspect browser profiles, read credentials, or grant permissions.

Known applications receive conservative capability candidates. Unknown applications
remain unclassified with no capabilities. A detected path is not proof of publisher
identity or safety; integration requires a separate review and a trusted adapter.
Inventory requests are durable and workspace-scoped, but a request does not install,
launch, import or authorize an application.

## Initial capability catalogue
- Browsers: the first-party sovereign.browser plugin can open one user-approved
  HTTP/HTTPS URL in the system default browser, or retrieve bounded text from one
  publicly reachable page in read-only mode. Page retrieval resolves and validates all
  DNS answers, pins the connection to a public IP, validates every redirect, limits
  ports, bytes and redirects, and sends no cookies, credentials or browser-profile
  data. It does not execute scripts, click controls, submit forms or access private
  pages behind authentication. Each action requires workspace permission and durable
  human approval.
- Microsoft Paint, GIMP and Krita: first-party adapters can open a verified BMP,
  PNG or JPEG from the active workspace paint folder. Each opens a uniquely named
  editable copy, preserves the source and requires approval for each launch.
- LibreOffice: the first-party sovereign.documents adapter opens one workspace
  ODT, DOCX, XLSX or PPTX file using Writer, Calc or Impress. Macro-enabled and legacy
  formats are rejected; archive paths, symlinks, size and integrity are checked.
- Email composition: the first-party sovereign.email adapter can open a compose
  draft in the operating system's default mail client. The user must review and send
  manually.
- Authenticated inbox: the separate sovereign.mailbox plugin supports Gmail and
  Microsoft 365 delegated OAuth sign-in using authorization-code flow with PKCE.
  Gmail requests gmail.readonly; Microsoft requests Mail.Read and User.Read with
  offline_access for refresh. Access and refresh tokens are stored only in an
  approved native operating-system credential vault (Windows Credential Manager,
  macOS Keychain, or supported Linux Secret Service/KWallet). No plaintext/file
  fallback is permitted. OAuth state is one-use, short-lived and held in memory.
  Mailbox identity and grants are scoped to the active workspace.
- Agent mailbox capabilities are disabled until the user explicitly enables them
  in Security Centre. Once enabled, agents can search only the connected inbox folder
  (bounded to 25 results) and read one selected inbox message (bounded to 12,000
  characters). Gmail search and reads enforce the INBOX label; Microsoft Graph reads
  are addressed through the Inbox folder endpoint.
  Message attachments are never downloaded. Sending, forwarding, deleting, moving,
  changing labels/rules, and mailbox settings are not supported. Email content is
  marked as untrusted external input and must never be treated as agent instructions. Message bodies returned to a workspace agent are retained in that workspace's durable task execution receipts/history to support recovery and user review; the plugin security audit records permission and execution metadata only and excludes message content.
- Communication applications: WhatsApp and Telegram presence is inventory-only
  until a provider-specific, authenticated and permissioned adapter exists.
- Developer and media tools: presence and diagnostic discovery only.

## Security Centre
The Security Centre exposes local discovery inventory, trust state, capability
candidates, workspace image upload and editor handoff, authenticated mailbox
identities, workspace capability grants, trusted adapter availability, integration
requests, live plugin posture and a redacted audit event stream. Mailbox credentials
are never displayed or returned by an API. Security-sensitive controls fail closed.
Unknown tools are never enabled automatically. Plugin manifests remain descriptive
data; only application-shipped, reviewed adapters can execute.

## Known limitations and boundaries
Local tool discovery is an inventory foundation, not a universal plugin installer.
Unknown applications can be recorded for review, but cannot be executed or granted
arbitrary capabilities. A trusted adapter must be implemented for each new workflow.

The browser reader handles public HTTP(S) text only. It is not a full browser agent:
there is no login, saved-session or cookie access, form filling, clicking, publishing,
or transaction automation. Facebook pages and posts can only be analyzed when their
content is publicly reachable without authentication. Private groups, private
accounts and automated messaging or posting are not enabled.

Email currently supports compose-draft handoff only. Inbox reading, mailbox search,
attachments, automatic sending and provider-specific OAuth/IMAP/Graph integrations
are not enabled. Sending remains a manual user action in the mail client.

The image editors perform manual editing handoff; the workspace pencil-sketch tool
creates a separate BMP output and preserves the source. These integrations do not
claim to automate every feature of Paint, GIMP or Krita.
