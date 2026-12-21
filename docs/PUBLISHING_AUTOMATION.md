# Workspace publishing automation

Status: first-party WordPress, Google Blogger and Facebook Page adapters are implemented behind the workspace plugin runtime. Real account acceptance requires the operator's site URLs, app credentials and Page permissions.

## Workspace model

Yard Truths and Nikolai Creative Studio keep separate content, drafts, missions, plugin grants and audit trails. Yard Truths is published within the Nikolai Creative Studio Blogger setup and uses the Nikolai Creative Studio Facebook Page; there is no separate Yard Truths Facebook Page. To preserve workspace isolation, connect the shared NCS destination explicitly in each workspace that needs it rather than sharing workspace content or memory. Yard Truths content must retain its own editorial identity and official logo even when the NCS Page is the external destination.

The known Facebook publishing identities are Nikolai Creative Studio and Sephiri sa Masa. Connect each Page only to the workspace whose content is authorized to publish there. The plugin installs disabled; the operator grants only the exact publishing capabilities needed.

## Providers

### WordPress
- Connect the public HTTPS site URL, editor username and a WordPress Application Password.
- The connection is verified against the authenticated WordPress REST users/me endpoint.
- Draft, publish and future/scheduled post states are submitted through the WordPress REST API and the returned post ID, URL and state are checked.
- Application passwords are stored only in the native OS credential vault, never in workspace plugin configuration or browser storage.

### Google Blogger
- Connect the numeric blog ID and OAuth client ID, client secret and refresh token.
- The Google OAuth grant must include the Blogger scope: https://www.googleapis.com/auth/blogger.
- The refresh token is kept in the native OS credential vault. SovereignOS obtains short-lived access tokens as needed.
- Draft and publish requests are sent to Blogger API v3. Scheduled requests include a future publication date and are reported as scheduled only if Blogger returns a verifiable future publication timestamp.

### Facebook Pages
- Connect a Facebook Page ID and Page access token. Personal profiles are not supported.
- The Meta app/user grant needs the Page permissions required by the chosen operations, including pages_manage_posts; Page discovery/identity checks may also require pages_show_list and pages_read_engagement.
- Page identity is checked before saving the connection.
- Publishing and scheduling target the Page feed. Scheduled posts must be within Meta's supported time window and at least ten minutes in the future.
- Facebook does not expose a private post-draft endpoint through this adapter. Facebook drafts are therefore saved locally in the workspace; they are not represented as remote Facebook drafts.

## Human control and verification

- Prepare local or remote drafts before publication.
- Publishing and scheduling are high-risk capabilities and require a persisted approval of the exact mission step.
- The plugin runtime rechecks workspace installation, capability grants and approval immediately before execution.
- A successful result requires a provider-confirmed post ID and state. A timeout or ambiguous response is not reported as success.
- Disconnecting a provider deletes its local credential, revokes publishing grants and disables the publishing plugin. Existing remote posts are not deleted.

## Connection setup

Open Security Centre in the target workspace and use Publishing destinations. The website platform and account credentials must be confirmed by the operator; SovereignOS does not guess site URLs or scrape browser login sessions.

The provider connection form clears secret fields after submission. Credentials are stored in the approved native OS vault only. If the vault is unavailable, connection is disabled rather than falling back to plaintext storage.

## Current limits and next provider adapters

This release covers text posts and links. WordPress supports a featured image from an existing workspace JPG, PNG or WebP file, uploaded and attached to the created post. Video uploads, Facebook photo uploads, comment management, editing or deleting existing remote posts, and Instagram publishing are not yet implemented. Those actions need separate narrowly scoped capabilities and provider-specific verification. Additional CMS providers can implement the same PublishingService adapter contract after the actual website platform is identified.
