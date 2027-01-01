# SovereignOS

SovereignOS is the shared intelligence and execution core for separate workspaces and client surfaces. Thothi is the SmartFlow BW-facing assistant powered by this core; NCS and Yard Truths retain separate workspace context.

## 2050 desktop shell

The existing NiceGUI desktop client now supports an optional native application window. Its command dock, command palette (`Ctrl+K`), workspace switcher, Memory Vault, Recent Files and Model Health remain part of the same SovereignOS core.

### Supported Windows desktop installation

For Windows, use the one-time setup and dedicated launcher rather than calling Python manually:

1. Run `INSTALL-SOVEREIGNOS-ONE-CLICK.bat`. It checks for Python 3.11 x64 and Node.js LTS and, when missing, attempts to install them through Microsoft's Windows Package Manager (winget). It then invokes the existing desktop setup, prepares the project-local `.venv`, installs dependencies, verifies the runtime, and creates Desktop and Start Menu shortcuts.
2. Open SovereignOS from the new desktop shortcut, or run `START-SOVEREIGNOS-DESKTOP.bat`.

The graphical installer validates installed Python 3.11, Node.js/npm and FFmpeg before attempting to install missing prerequisites. Working runtimes are accepted even when winget reports that no upgrade is available. Existing installations are upgraded/repaired in place without deleting workspace data or local configuration. Developer batch entry points remain available for diagnostics, not as the customer installation experience.

The Windows launcher always uses `.venv\\Scripts\\python.exe`, explicitly selects native WebView2 mode, checks required modules before startup, and records runtime output under `sovereign_workspace/logs/`. It does not change GPU settings or remove visual effects. See [Windows desktop launcher guide](docs/WINDOWS_DESKTOP_LAUNCHER.md).

For manual development or non-Windows use, `SOVEREIGN_NATIVE_WINDOW=auto` opens a native PyWebView window when the bridge is installed and otherwise falls back to the local browser. Set `SOVEREIGN_NATIVE_WINDOW=false` to force browser mode. Native mode requires a compatible platform webview runtime.

The desktop launcher builds the Vite production bundle before opening the interface, then serves it through Vite Preview on the local-only address `127.0.0.1:5173`. It does not launch the Vite development server. Build and preview diagnostics are retained under `sovereign_workspace/logs/web-build.log` and `sovereign_workspace/logs/vite-preview.log`. The first launch requires the web dependencies to be installed in `clients/web` (`npm install`); later launches rebuild when source files are newer than the production bundle.

The desktop header and core orb both load `clients/web/public/sovereign-os-mark.svg` directly. The web/PWA surfaces reference that same master asset; do not redraw or replace it with platform-specific variants. Package icons may be raster exports of the same SVG, never a different monogram.

## Games Centre

See [Games Centre runtime and trust model](docs/GAMES_CENTRE.md) for the detached-receipt inspection flow, explicit unsigned-build approval, isolated local play, and Windows/WebView2 integration.

## New REST API and web client

See [API and platform milestone](docs/NEXT_TEN_OBJECTIVES.md) and [web/PWA/Android guide](clients/web/README.md).

Install API dependencies:

```bat
py -3.11 -m pip install -r requirements-api.txt
```

Configure at least one model provider locally. Copy `.env.template` to `.env`, then add your own `GROQ_API_KEY` or `OPENROUTER_API_KEY`. The API loads `.env` and `.env.local` from the repository root without overriding environment variables already set by Windows. These files are excluded from Git; never commit provider keys.

```powershell
Copy-Item .env.template .env
notepad .env
```

Set a private random bearer token in your local environment file, then start the API:

```bat
py -3.11 -m uvicorn sovereign_core.api:app --host 127.0.0.1 --port 8765
```

The API refuses authenticated routes until `SOVEREIGN_API_TOKEN` is configured. CORS is disabled unless `SOVEREIGN_API_CORS_ORIGINS` is explicitly set. Do not expose it directly to the public internet.

### Live mailbox provider setup

The mailbox integration uses public OAuth clients; **do not create or paste a client secret**. Configure only the provider(s) you intend to test:

- **Gmail:** create an OAuth client of type Desktop app, enable the Gmail API, configure the OAuth consent screen and add your Google account as a test user if the app is in Testing. Copy the client ID to `SOVEREIGN_GMAIL_CLIENT_ID`. The requested delegated scope is `https://www.googleapis.com/auth/gmail.readonly` (plus OpenID identity scopes).
- **Microsoft 365:** register an application in Microsoft Entra ID, add a Mobile and desktop applications redirect URI matching `SOVEREIGN_MAILBOX_REDIRECT_URI` (default `http://localhost:8765/api/v1/mailbox/oauth/callback`), enable **Allow public client flows**, and copy the Application (client) ID to `SOVEREIGN_MICROSOFT_CLIENT_ID`. The requested delegated scopes are `User.Read` and `Mail.Read` with `offline_access` for refresh.

Keep the API bound to loopback (`127.0.0.1`). The callback must remain on loopback and use the exact `/api/v1/mailbox/oauth/callback` path. After sign-in, verify the connected provider identity in Security Centre, then explicitly enable agent access in that workspace. Test inbox search and selected-message reading only; send, forward, delete, move and attachment operations are intentionally unavailable. If the OS credential vault is unavailable, the connection must fail closed rather than storing tokens in a file or database.

Official setup references: [Google OAuth for desktop apps](https://developers.google.com/identity/protocols/oauth2/native-app) and [Microsoft desktop app registration](https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-registration).

## Core principles

- Free/open-source-first and no automatic paid model calls.
- Workspaces isolate conversations and memories.
- Provider credentials stay on the backend.
- External, financial, destructive and physical-device actions require explicit approval.
- IoT sample telemetry is labelled simulation; physical commands are blocked until a trusted gateway exists.
- Do not claim a web deployment or APK until its deployment/build workflow has succeeded.


## Model provider pool

The API router supports Groq, OpenRouter, Cloudflare Workers AI, Z.AI, SambaNova, NVIDIA NIM, local Ollama, and Mistral (explicit paid opt-in). Credentials remain in the API host environment.

OpenRouter can expose multiple model candidates through one existing `OPENROUTER_API_KEY`. The default fallback pool includes:
- `nvidia/nemotron-3.5-super-vl:free` for multimodal reasoning (text, images and video)
- `nvidia/nemotron-3-ultra-550b-a55b:free` for long-context reasoning
- `cohere/north-mini-code:free` for coding

These are third-party free endpoints and can be rate-limited. Do not send confidential or sensitive workspace content to free endpoints unless their data terms are acceptable to you. Set `OPENROUTER_FALLBACK_MODELS` to a comma-separated list of model IDs to customise the pool. A single OpenRouter key is reused; no new paid provider is enabled by this setting.


## Visual conversations and voice

The web Intelligence composer accepts up to four PNG, JPEG or WebP images (4 MB each). Image understanding requires manually selecting the OpenRouter Free vision candidate `nvidia/nemotron-3.5-super-vl:free` in Model health. Image data is sent to that provider for the current request and is not stored as an image in the conversation database; the text history records that an image was attached. Do not send sensitive images to a third-party free endpoint.

Call your AI remains a separate browser voice session with live recognition status, a call transcript, speech output and interruption. The current implementation uses browser speech recognition and speech synthesis with short voice-mode responses. It is not yet a PSTN telephone call or a low-latency full-duplex audio stream. Calling a deployed SovereignOS from a phone will require a secure public backend plus WebRTC or a telephony provider, authentication, session routing and abuse controls.
