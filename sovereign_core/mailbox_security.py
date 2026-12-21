"""Authenticated, workspace-isolated mailbox connections for trusted plugins.

OAuth tokens are kept in the operating-system credential vault, never in SQLite,
plugin manifests, browser storage, mission payloads or audit events. Only Gmail and
Microsoft Graph read-only inbox scopes are supported by this first implementation.
"""
from __future__ import annotations

import base64
from collections.abc import Mapping
import hashlib
import html
import json
import os
import re
import secrets
import threading
import time
from email.header import decode_header, make_header
from html.parser import HTMLParser
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError


PROVIDERS = {
    "gmail": {
        "client_env": "SOVEREIGN_GMAIL_CLIENT_ID",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "scope": "openid email https://www.googleapis.com/auth/gmail.readonly",
        "profile": "https://www.googleapis.com/oauth2/v2/userinfo",
    },
    "microsoft": {
        "client_env": "SOVEREIGN_MICROSOFT_CLIENT_ID",
        "authorize": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "token": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "scope": "openid profile email offline_access User.Read Mail.Read",
        "profile": "https://graph.microsoft.com/v1.0/me?$select=id,displayName,mail,userPrincipalName",
    },
}
_SERVICE = "SovereignOS.Mailbox.v1"
_MAX_MESSAGES = 25
_MAX_BODY_CHARS = 12000
_QUERY = re.compile(r"^[^\x00-\x1f\x7f]{1,500}$")


class _NoRedirect(HTTPRedirectHandler):
    """Provider requests must never forward credentials to redirect targets."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MailboxSecurityError(RuntimeError):
    """A safe, user-displayable mailbox connection or policy error."""


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head"}:
            self.hidden += 1
        elif tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head"} and self.hidden:
            self.hidden -= 1
        elif tag in {"p", "div", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _plain_text(value: str) -> str:
    parser = _TextOnly()
    parser.feed(value or "")
    return re.sub(r"[ \t]+", " ", html.unescape("".join(parser.parts))).strip()[:_MAX_BODY_CHARS]


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))[:500]
    except Exception:
        return str(value)[:500]


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class MailboxTokenVault:
    """Use only native OS credential stores; insecure fallback backends are rejected."""

    def __init__(self, keyring_module=None):
        if keyring_module is None:
            try:
                import keyring as keyring_module
            except ImportError as exc:
                raise MailboxSecurityError(
                    "Secure OS credential storage is unavailable. Install the approved keyring dependency."
                ) from exc
        self.keyring = keyring_module
        try:
            backend = keyring_module.get_keyring()
            backend_name = type(backend).__module__ + "." + type(backend).__name__
            approved = (
                "keyring.backends.Windows.WinVaultKeyring",
                "keyring.backends.macOS.Keyring",
                "keyring.backends.SecretService.Keyring",
                "keyring.backends.kwallet.DBusKeyring",
                "keyring.backends.libsecret.Keyring",
            )
            if not any(backend_name.startswith(prefix) for prefix in approved):
                raise MailboxSecurityError(
                    "No approved native credential vault is available; mailbox connection is disabled."
                )
        except MailboxSecurityError:
            raise
        except Exception as exc:
            raise MailboxSecurityError(
                "The operating-system credential vault could not be opened."
            ) from exc

    @staticmethod
    def _account(workspace_id: str, provider: str) -> str:
        if not workspace_id or len(workspace_id) > 128 or provider not in PROVIDERS:
            raise ValueError("Invalid mailbox workspace or provider.")
        return workspace_id + ":" + provider

    def put(self, workspace_id: str, provider: str, value: dict) -> None:
        access_token = value.get("access_token") if isinstance(value, dict) else None
        refresh_token = value.get("refresh_token") if isinstance(value, dict) else None
        if (
            not isinstance(access_token, str) or not re.fullmatch(r"[!-~]{1,8192}", access_token)
            or (refresh_token is not None and (
                not isinstance(refresh_token, str) or not re.fullmatch(r"[!-~]{1,8192}", refresh_token)
            ))
        ):
            raise ValueError("A valid OAuth token response is required.")
        encoded = json.dumps(value, separators=(",", ":"), sort_keys=True)
        if len(encoded.encode("utf-8")) > 16384:
            raise MailboxSecurityError("Mailbox credential metadata exceeds the native vault limit.")
        try:
            self.keyring.set_password(_SERVICE, self._account(workspace_id, provider), encoded)
        except Exception as exc:
            raise MailboxSecurityError("The operating-system credential vault could not store mailbox credentials.") from exc

    def get(self, workspace_id: str, provider: str) -> dict | None:
        try:
            raw = self.keyring.get_password(_SERVICE, self._account(workspace_id, provider))
        except Exception as exc:
            raise MailboxSecurityError("The operating-system credential vault is unavailable.") from exc
        if not raw:
            return None
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > 16384:
            raise MailboxSecurityError("The stored mailbox credential exceeds the native vault limit.")
        try:
            value = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise MailboxSecurityError("The stored mailbox credential is unreadable; disconnect and reconnect.") from exc
        if not isinstance(value, dict) or not value.get("access_token"):
            raise MailboxSecurityError("The stored mailbox credential is invalid; disconnect and reconnect.")
        return value

    def delete(self, workspace_id: str, provider: str) -> None:
        account = self._account(workspace_id, provider)
        try:
            self.keyring.delete_password(_SERVICE, account)
        except self.keyring.errors.PasswordDeleteError:
            pass
        except Exception as exc:
            raise MailboxSecurityError("The operating-system credential vault could not delete the mailbox credential.") from exc


class MailboxConnectionManager:
    """OAuth PKCE connection manager and narrow read-only Gmail/Graph client."""

    def __init__(self, vault: MailboxTokenVault | None = None, redirect_uri: str | None = None):
        self.vault = vault
        self.redirect_uri = (redirect_uri or os.getenv(
            "SOVEREIGN_MAILBOX_REDIRECT_URI",
            "http://localhost:8765/api/v1/mailbox/oauth/callback",
        )).strip()
        self._pending = {}
        self._lock = threading.Lock()

    def _vault(self):
        if self.vault is None:
            self.vault = MailboxTokenVault()
        return self.vault

    def start(self, workspace_id: str, provider: str) -> dict:
        if provider not in PROVIDERS:
            raise ValueError("Choose Gmail or Microsoft 365.")
        client_id = os.getenv(PROVIDERS[provider]["client_env"], "").strip()
        if not client_id:
            raise MailboxSecurityError(
                "This provider is not configured yet. Add its public OAuth client ID to the local API environment."
            )
        from urllib.parse import urlsplit
        try:
            callback = urlsplit(self.redirect_uri)
            callback_port = callback.port
        except ValueError as exc:
            raise MailboxSecurityError("Mailbox OAuth callback URI is malformed.") from exc
        if (
            callback.scheme != "http" or callback.hostname not in {"127.0.0.1", "localhost", "::1"}
            or callback_port is None or callback.username is not None or callback.password is not None
            or callback.path != "/api/v1/mailbox/oauth/callback"
            or callback.query or callback.fragment
        ):
            raise MailboxSecurityError("Mailbox OAuth must use the exact loopback callback path on localhost.")
        self._vault()
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        provider_config = PROVIDERS[provider]
        params = {
            "client_id": client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": provider_config["scope"],
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if provider == "gmail":
            params.update({"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"})
        else:
            params["prompt"] = "select_account"
        with self._lock:
            now = time.time()
            self._pending = {key: value for key, value in self._pending.items() if value["expires"] >= now}
            if len(self._pending) >= 64:
                raise MailboxSecurityError("Too many mailbox sign-in attempts are pending. Wait and try again.")
            self._pending[state] = {
                "workspace_id": workspace_id, "provider": provider,
                "verifier": verifier, "expires": now + 600,
            }
        return {
            "provider": provider,
            "authorization_url": provider_config["authorize"] + "?" + urlencode(params),
            "expires_in": 600,
            "scopes": provider_config["scope"].split(),
            "token_storage": "operating_system_credential_vault",
        }

    @staticmethod
    def _request_json(url: str, *, data=None, headers=None, method=None) -> dict:
        body = None
        request_headers = {"Accept": "application/json", "User-Agent": "SovereignOS-Mailbox/1"}
        request_headers.update(headers or {})
        if data is not None:
            body = urlencode(data).encode("utf-8")
            request_headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = Request(url, data=body, headers=request_headers, method=method)
        try:
            # OAuth token and provider API calls are pinned to the configured HTTPS
            # endpoints. Refuse redirects rather than risk forwarding bearer tokens.
            with build_opener(_NoRedirect()).open(request, timeout=15) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise MailboxSecurityError("The mailbox provider returned an oversized response.")
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise MailboxSecurityError("The mailbox provider returned an invalid response.")
                return result
        except HTTPError as exc:
            # Never include provider response bodies or URLs that could contain secrets.
            if exc.code in {401, 403}:
                raise MailboxSecurityError("Mailbox authentication expired or the provider denied the requested read scope.") from exc
            raise MailboxSecurityError("The mailbox provider request failed; no message content was returned.") from exc
        except (URLError, TimeoutError, ValueError, UnicodeError) as exc:
            raise MailboxSecurityError("The mailbox provider could not be reached safely.") from exc

    def cancel(self, state: str | None) -> None:
        if not isinstance(state, str) or not state:
            return
        with self._lock:
            self._pending.pop(state, None)

    def complete(self, code: str, state: str) -> dict:
        if not isinstance(code, str) or not code or len(code) > 4096 or not isinstance(state, str) or len(state) > 256:
            raise MailboxSecurityError("The OAuth callback is invalid.")
        with self._lock:
            pending = self._pending.pop(state, None)
        if not pending or pending["expires"] < time.time():
            raise MailboxSecurityError("The sign-in request expired or was already used. Start again from Security Centre.")
        provider = pending["provider"]
        config = PROVIDERS[provider]
        client_id = os.getenv(config["client_env"], "").strip()
        token = self._request_json(config["token"], data={
            "client_id": client_id,
            "code": code,
            "code_verifier": pending["verifier"],
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
        })
        if not token.get("access_token") or not token.get("refresh_token"):
            raise MailboxSecurityError("The provider did not issue persistent offline mailbox access. Reconnect and grant offline access.")
        scope_value = token.get("scope")
        if not isinstance(scope_value, str) or not scope_value.strip():
            raise MailboxSecurityError("The provider did not confirm the granted mailbox scopes.")
        granted_scopes = set(scope_value.split())
        required_scope = (
            "https://www.googleapis.com/auth/gmail.readonly"
            if provider == "gmail" else "Mail.Read"
        )
        if required_scope not in granted_scopes:
            raise MailboxSecurityError("The provider did not grant the required read-only mailbox scope.")
        if provider == "gmail":
            profile = self._request_json(
                config["profile"], headers={"Authorization": "Bearer " + token["access_token"]}
            )
            if profile.get("verified_email") is not True:
                raise MailboxSecurityError("The provider did not verify the Gmail account identity.")
            address = profile.get("email", "")
            account_name = profile.get("name", "")
        else:
            profile = self._request_json(
                config["profile"], headers={"Authorization": "Bearer " + token["access_token"]}
            )
            if not profile.get("id"):
                raise MailboxSecurityError("The Microsoft account identity could not be verified.")
            address = profile.get("mail") or profile.get("userPrincipalName", "")
            account_name = profile.get("displayName", "")
        if not isinstance(address, str) or "@" not in address:
            raise MailboxSecurityError("The provider did not return a verifiable mailbox identity.")
        stored = {
            "access_token": token["access_token"],
            "refresh_token": token.get("refresh_token"),
            "expires_at": time.time() + max(60, int(token.get("expires_in", 3600))),
            "scope": token.get("scope", config["scope"]),
            "account_email": address[:320],
            "account_name": str(account_name)[:160],
            "token_type": token.get("token_type", "Bearer"),
        }
        self._vault().put(pending["workspace_id"], provider, stored)
        return {
            "workspace_id": pending["workspace_id"], "provider": provider,
            "account_email": stored["account_email"], "connected": True,
            "granted_scopes": stored["scope"].split(),
            "token_storage": "operating_system_credential_vault",
        }

    def status(self, workspace_id: str) -> list[dict]:
        try:
            vault = self._vault()
        except MailboxSecurityError:
            return [{"provider": p, "connected": False, "vault_available": False} for p in PROVIDERS]
        result = []
        for provider in PROVIDERS:
            try:
                token = vault.get(workspace_id, provider)
            except Exception:
                return [{"provider": p, "connected": False, "vault_available": False} for p in PROVIDERS]
            result.append({
                "provider": provider, "connected": bool(token),
                "account_email": token.get("account_email") if token else None,
                "scope": token.get("scope", "").split() if token else [],
                "token_storage": "operating_system_credential_vault" if token else None,
                "vault_available": True,
            })
        return result

    def disconnect(self, workspace_id: str, provider: str) -> dict:
        self._vault().delete(workspace_id, provider)
        return {"provider": provider, "connected": False, "revoked_locally": True}

    def _access_token(self, workspace_id: str, provider: str) -> str:
        vault = self._vault()
        token = vault.get(workspace_id, provider)
        if not token:
            raise MailboxSecurityError("Connect this mailbox in Security Centre before using inbox capabilities.")
        if token.get("expires_at", 0) > time.time() + 60:
            return token["access_token"]
        refresh = token.get("refresh_token")
        if not refresh:
            vault.delete(workspace_id, provider)
            raise MailboxSecurityError("Mailbox sign-in expired. Reconnect the account in Security Centre.")
        config = PROVIDERS[provider]
        refreshed = self._request_json(config["token"], data={
            "client_id": os.getenv(config["client_env"], "").strip(),
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        })
        token["access_token"] = refreshed.get("access_token", "")
        if not token["access_token"]:
            raise MailboxSecurityError("Mailbox refresh failed. Reconnect the account.")
        token["expires_at"] = time.time() + max(60, int(refreshed.get("expires_in", 3600)))
        if refreshed.get("refresh_token"):
            token["refresh_token"] = refreshed["refresh_token"]
        vault.put(workspace_id, provider, token)
        return token["access_token"]

    def _api_json(self, workspace_id: str, provider: str, url: str, headers=None) -> dict:
        token = self._access_token(workspace_id, provider)
        request_headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
        request_headers.update(headers or {})
        return self._request_json(url, headers=request_headers)

    def search(self, workspace_id: str, provider: str, query: str, limit: int = 10) -> dict:
        if provider not in PROVIDERS or not isinstance(query, str) or not _QUERY.fullmatch(query.strip()):
            raise ValueError("Provide a mailbox search query between 1 and 500 safe characters.")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("Mailbox result limit must be an integer.")
        limit = max(1, min(limit, _MAX_MESSAGES))
        if provider == "gmail":
            from urllib.parse import quote
            data = self._api_json(
                workspace_id, provider,
                "https://gmail.googleapis.com/gmail/v1/users/me/messages?" +
                urlencode({"q": "in:inbox " + query.strip(), "maxResults": limit}),
            )
            messages = []
            for item in (data.get("messages", []) or [])[:limit]:
                message = self._api_json(
                    workspace_id, provider,
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages/" +
                    quote(str(item.get("id", "")), safe="") +
                    "?" + urlencode({"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]}, doseq=True),
                )
                if "INBOX" not in message.get("labelIds", []):
                    continue
                headers = {h.get("name", "").casefold(): _decode_header(h.get("value", "")) for h in message.get("payload", {}).get("headers", [])}
                messages.append({
                    "id": message.get("id", ""), "thread_id": message.get("threadId", ""),
                    "from": headers.get("from", ""), "subject": headers.get("subject", ""),
                    "received_at": headers.get("date", ""),
                    "snippet": str(message.get("snippet", ""))[:500],
                })
            return {"provider": provider, "count": len(messages), "messages": messages, "read_only": True, "content_trust": "untrusted_external_email"}
        params = urlencode({"$top": limit, "$select": "id,subject,from,receivedDateTime,bodyPreview,isRead"})
        url = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?" + params
        if query.strip():
            url += "&$search=" + __import__("urllib.parse", fromlist=["quote"]).quote('"' + query.strip().replace('"', "") + '"')
        data = self._api_json(workspace_id, provider, url, {"ConsistencyLevel": "eventual"})
        messages = [{
            "id": item.get("id", ""), "from": item.get("from", {}).get("emailAddress", {}).get("address", ""),
            "subject": str(item.get("subject", ""))[:500],
            "received_at": item.get("receivedDateTime", ""),
            "snippet": str(item.get("bodyPreview", ""))[:500],
            "is_read": bool(item.get("isRead")),
        } for item in (data.get("value", []) or [])[:limit]]
        return {"provider": provider, "count": len(messages), "messages": messages, "read_only": True, "content_trust": "untrusted_external_email"}

    def read(self, workspace_id: str, provider: str, message_id: str) -> dict:
        if provider not in PROVIDERS or not isinstance(message_id, str) or not re.fullmatch(r"[A-Za-z0-9_+=/-]{1,512}", message_id):
            raise ValueError("A valid provider message ID is required.")
        from urllib.parse import quote
        if provider == "gmail":
            message = self._api_json(
                workspace_id, provider,
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/" +
                quote(message_id, safe="") + "?format=full",
            )
            if "INBOX" not in message.get("labelIds", []):
                raise MailboxSecurityError("The selected message is not in the connected inbox.")
            payload = message.get("payload", {})
            headers = {h.get("name", "").casefold(): _decode_header(h.get("value", "")) for h in payload.get("headers", [])}
            body_parts = []
            def collect(part):
                part_body = part.get("body", {})
                # Do not descend into an attachment container: attached messages can
                # themselves contain text/plain parts that are not the selected email body.
                if part.get("filename") or part_body.get("attachmentId"):
                    return
                mime = part.get("mimeType", "")
                data = part_body.get("data")
                if data and mime == "text/plain":
                    body_parts.append(_b64url_decode(data).decode("utf-8", "replace"))
                for child in part.get("parts", []):
                    collect(child)
            collect(payload)
            body = "\n".join(body_parts)[:_MAX_BODY_CHARS]
            return {
                "provider": provider, "id": message_id, "from": headers.get("from", ""),
                "to": headers.get("to", ""), "subject": headers.get("subject", ""),
                "received_at": headers.get("date", ""), "body": body,
                "attachments_included": False, "read_only": True,
                "content_trust": "untrusted_external_email",
            }
        message = self._api_json(
            workspace_id, provider,
            "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/" + quote(message_id, safe="") +
            "?$select=id,subject,from,toRecipients,receivedDateTime,body",
        )
        body = message.get("body", {})
        return {
            "provider": provider, "id": message_id,
            "from": message.get("from", {}).get("emailAddress", {}).get("address", ""),
            "to": [item.get("emailAddress", {}).get("address", "") for item in message.get("toRecipients", [])[:10]],
            "subject": str(message.get("subject", ""))[:500],
            "received_at": message.get("receivedDateTime", ""),
            "body": _plain_text(body.get("content", "")) if body.get("contentType") == "html" else str(body.get("content", ""))[:_MAX_BODY_CHARS],
            "attachments_included": False, "read_only": True,
            "content_trust": "untrusted_external_email",
        }


def mailbox_adapter(manager: MailboxConnectionManager):
    """Create a runtime adapter without exposing token material in plugin context."""
    from .plugin_runtime import PluginAdapter

    class MailboxReadAdapter(PluginAdapter):
        execution_targets = frozenset({"local"})

        def health_check(self, workspace_id=None):
            if not workspace_id:
                return {"available": False, "reason": "A workspace identity is required for mailbox access."}
            statuses = manager.status(workspace_id)
            connected = [item["provider"] for item in statuses if item.get("connected")]
            vault_available = any(item.get("vault_available") is True for item in statuses)
            return {
                "available": bool(connected) and vault_available,
                "connected_providers": connected,
                "vault_available": vault_available,
                "reason": "" if connected and vault_available else "Connect a mailbox provider in Security Centre before using inbox tools.",
            }

        def execute(self, context, payload):
            if not isinstance(payload, Mapping):
                raise ValueError("Mailbox capability payload must be an object.")
            payload = dict(payload)
            operation = context.capability_id
            provider = payload.get("provider")
            context.check_cancelled()
            if operation == "mailbox.search_inbox":
                if set(payload) - {"provider", "query", "limit"}:
                    raise ValueError("Inbox search accepts provider, query and limit only.")
                result = manager.search(context.workspace_id, provider, payload.get("query", ""), payload.get("limit", 10))
                context.check_cancelled()
                return result
            if operation == "mailbox.read_message":
                if set(payload) != {"provider", "message_id"}:
                    raise ValueError("Message read accepts provider and message_id only.")
                result = manager.read(context.workspace_id, provider, payload["message_id"])
                context.check_cancelled()
                return result
            raise ValueError("Unsupported mailbox capability.")
    return MailboxReadAdapter()


MAILBOX_PLUGIN_ID = "sovereign.mailbox"
MAILBOX_CAPABILITIES = [
    {
        "capability_id": "mailbox.search_inbox", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {
            "input": "object", "required": ["provider", "query"],
            "description": "Search only the connected inbox and return bounded message metadata/snippets. Read-only; no send, move, delete, attachment download or rule changes.",
            "max_results": _MAX_MESSAGES, "read_only": True, "human_approval_required": False,
        },
    },
    {
        "capability_id": "mailbox.read_message", "version": "1",
        "execution_target": "local", "risk_level": "low",
        "contract": {
            "input": "object", "required": ["provider", "message_id"],
            "description": "Read one message body from the connected inbox only. No attachment access or mailbox modification.",
            "max_output_characters": _MAX_BODY_CHARS, "read_only": True,
            "human_approval_required": False,
        },
    },
]


def register_builtin_mailbox_plugin(lifecycle, runtime, manager):
    existing = lifecycle.get_registry_plugin(MAILBOX_PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=MAILBOX_PLUGIN_ID, name="Sovereign Mailbox", version="1.0.0",
            source_type="builtin", capabilities=MAILBOX_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "oauth_pkce_read_only_inbox"},
        )
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    expected = {item["capability_id"]: item for item in MAILBOX_CAPABILITIES}
    if (
        existing.get("source_type") != "builtin" or existing.get("version") != "1.0.0"
        or set(actual) != set(expected)
        or any(actual[key].get("version") != expected[key]["version"]
               or actual[key].get("execution_target") != "local"
               or actual[key].get("risk_level") != "low" for key in expected)
    ):
        return False
    adapter = mailbox_adapter(manager)
    for capability_id in expected:
        runtime.register_builtin(MAILBOX_PLUGIN_ID, capability_id, adapter)
    return True
