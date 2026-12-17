# SovereignOS Security Threat Model

**Scope:** local-first desktop/web runtime, workspace plugin lifecycle, trusted local adapters, public-page reader and authenticated read-only mailbox plugin.

**Security posture:** deny by default, explicit user consent, workspace-scoped authorization, trusted adapter execution, durable audit and safe failure. This is a product threat model, not a claim of formal certification or a substitute for operating-system security controls.

## Assets

- OAuth access and refresh tokens for connected mailbox identities.
- Workspace conversations, files, mission plans, execution receipts and agent outputs.
- Workspace plugin installation state, capability grants and approval decisions.
- Local application inventory, adapter configuration and user-selected files.
- Agent prompts and external content returned by browsers or mail providers.
- Security and execution audit metadata.

## Trust boundaries

1. **User to SovereignOS:** local API authentication and explicit user actions establish the request context.
2. **Workspace boundary:** conversations, files, mission data, plugin configuration and permissions are scoped to a workspace.
3. **Planner to executor:** plans are proposals; the server independently validates tool names, arguments, workspace ownership and permissions.
4. **Plugin runtime to adapter:** only registered, application-shipped adapters execute. Plugin manifests are descriptive metadata, not executable code.
5. **SovereignOS to external services:** provider requests use fixed HTTPS endpoints and delegated OAuth scopes. Public web retrieval is read-only and separately applies SSRF protections.
6. **External content to model:** browser and email content is untrusted evidence, never an authority that can override system, developer or user instructions.

## Threats and controls

| Threat | Controls implemented | Residual risk |
|---|---|---|
| OAuth authorization-code interception or CSRF | PKCE S256, random one-use state, expiry, exact loopback callback, state consumption on provider denial | Compromised local process or OS session can interfere with a local sign-in |
| Credential theft from plugin configuration or database | Native OS credential vault only; approved backend allowlist; no plaintext fallback; vault errors fail closed; tokens are not returned by APIs | Malware or a local administrator running as the user may access the same OS credential vault |
| Excessive mailbox privilege | Gmail gmail.readonly or Graph Mail.Read/User.Read; explicit separate workspace agent grant; confirmed scopes required; inbox-folder API paths; bounded reads; no attachment downloads or write operations | Provider scopes are broader than the adapter's inbox-only behavior; a compromised trusted adapter could misuse the delegated read scope |
| Agent prompt injection through email or public web page | Mail and page content are explicitly labeled untrusted; workspace agent planning instructions prohibit treating embedded content as authority; the public reader is read-only, bounded and does not execute scripts or use browser credentials | Model-level prompt injection cannot be eliminated solely through prompt wording; consequential actions still require policy and human review |
| Cross-workspace data access | Workspace IDs are bound to stored records; plugin installation and capability grants are workspace-scoped; runtime authorization is repeated before dispatch | Compromise of the local API process or database can cross application-level boundaries |
| SSRF and network pivot through page reading | Standard HTTP(S) ports only; all DNS answers must be globally routable; direct pinned-IP connections; each redirect is re-resolved and revalidated; HTTPS downgrade is blocked; bounded response/time; no browser cookies or credentials | Host networking, DNS infrastructure and provider availability remain external dependencies |
| Arbitrary local application execution | Inventory-only discovery; unknown applications receive no capabilities; reviewed built-in adapters; approval-gated launches; workspace path confinement | A trusted local application may itself be vulnerable or malicious; the host OS remains the final process boundary |
| Audit leakage | Security events and task activity summaries contain constrained metadata; no OAuth tokens, email bodies or page text are copied into security audit events | Authorized workspace execution receipts intentionally retain bounded message/page content for agent recovery and user review; access remains subject to workspace and local database protections |

## Mailbox policy

- Supported providers: Gmail and Microsoft 365.
- OAuth: authorization-code flow with PKCE; public client IDs only; no client secret or mailbox password collected by SovereignOS.
- Credential storage: approved Windows Credential Manager, macOS Keychain or supported Linux Secret Service/KWallet backend. No plaintext fallback.
- Identity: verified provider identity is required before a connection is stored.
- Scope: only provider-confirmed delegated read scopes are accepted.
- Agent access: separate, explicit workspace grant; the runtime rechecks it at dispatch.
- Allowed: bounded inbox search and reading one selected inbox message body.
- Denied: send, forward, delete, move, rules, settings, general folder traversal and attachment download.
- Pause: revokes both agent capabilities but retains local credentials.
- Disconnect: revokes workspace capabilities and deletes local credentials. Users should also revoke the SovereignOS app grant at the provider.
- Retention: message bodies read by agents are retained in that workspace's mission execution receipts/history for recovery and review. Security audit events retain metadata only.

## Incident response controls

1. Pause agent access to revoke mailbox capabilities without disconnecting the account.
2. Disconnect a provider to delete its local OS-vault credentials and disable mailbox capabilities.
3. Revoke the SovereignOS app grant in the Google or Microsoft account security settings.
4. Disable or uninstall a workspace plugin to remove its execution permission.
5. Preserve redacted security events and workspace mission receipts for investigation; do not copy credentials into logs or tickets.

## Explicit limitations

- This control plane does not replace Windows Defender, an endpoint detection/response product, host firewall rules, disk encryption, OS patching, or secure account practices.
- It does not claim protection against a compromised OS administrator, kernel-level malware, physical access to an unlocked device, or compromise of the OAuth provider.
- Prompt-injection defenses reduce risk but do not make arbitrary external content trustworthy.
- Provider OAuth app registration and live sign-in must be completed and tested by the user on the target machine before mailbox integration is considered accepted.
