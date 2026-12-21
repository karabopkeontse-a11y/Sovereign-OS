"""Workspace-scoped publishing adapters for WordPress, Blogger and Facebook Pages.

Credentials live only in an approved native OS credential vault. This module never
publishes from a profile/personal Facebook account, follows redirects, accepts arbitrary
API hosts, or treats a queued draft as a successful publication.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .plugin_lifecycle import PluginLifecycleStore
from .plugin_runtime import PluginAdapter, PluginExecutionContext, PluginRuntime

PLUGIN_ID = "sovereign.publishing"
PLUGIN_NAME = "Sovereign Publishing Studio"
PLUGIN_VERSION = "1.0.0"
_SERVICE = "SovereignOS-Publishing"
_PROVIDERS = {"wordpress", "blogger", "facebook"}
_CAPABILITIES = [
    {"capability_id": "publishing.post.create_draft", "version": "1",
     "execution_target": "cloud", "risk_level": "medium",
     "contract": {"input": "object", "required": ["provider", "title", "content"],
                  "description": "Create a draft on one connected, workspace-owned publishing destination."}},
    {"capability_id": "publishing.post.publish", "version": "1",
     "execution_target": "cloud", "risk_level": "high",
     "contract": {"input": "object", "required": ["provider", "title", "content"],
                  "human_approval_required": True,
                  "description": "Publish one approved article or Facebook Page post and verify the remote record."}},
    {"capability_id": "publishing.post.schedule", "version": "1",
     "execution_target": "cloud", "risk_level": "high",
     "contract": {"input": "object", "required": ["provider", "title", "content", "scheduled_at"],
                  "human_approval_required": True,
                  "description": "Schedule one approved post on a connected destination and verify its scheduled state."}},
]


class PublishingSecurityError(RuntimeError):
    """Safe publishing connection or remote execution failure."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublishingCredentialVault:
    """Workspace/provider secrets stored only in a supported OS credential manager."""

    def __init__(self, keyring_module=None):
        if keyring_module is None:
            try:
                import keyring as keyring_module
            except ImportError as exc:
                raise PublishingSecurityError(
                    "Secure OS credential storage is unavailable; publishing connections are disabled."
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
                raise PublishingSecurityError(
                    "No approved native credential vault is available; publishing is disabled."
                )
        except PublishingSecurityError:
            raise
        except Exception as exc:
            raise PublishingSecurityError("The operating-system credential vault could not be opened.") from exc

    @staticmethod
    def _account(workspace_id: str, provider: str) -> str:
        if not isinstance(workspace_id, str) or not workspace_id or len(workspace_id) > 128:
            raise ValueError("Invalid workspace identity.")
        if provider not in _PROVIDERS:
            raise ValueError("Unsupported publishing provider.")
        return workspace_id + ":" + provider

    def put(self, workspace_id: str, provider: str, value: dict) -> None:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 12_000:
            raise ValueError("Publishing credentials exceed the secure-storage limit.")
        try:
            self.keyring.set_password(_SERVICE, self._account(workspace_id, provider), encoded)
        except Exception as exc:
            raise PublishingSecurityError("The OS credential vault could not store the publishing credential.") from exc

    def get(self, workspace_id: str, provider: str) -> dict | None:
        try:
            encoded = self.keyring.get_password(_SERVICE, self._account(workspace_id, provider))
            value = json.loads(encoded) if encoded else None
        except PublishingSecurityError:
            raise
        except Exception as exc:
            raise PublishingSecurityError("The OS credential vault is unavailable or contains invalid data.") from exc
        if value is not None and not isinstance(value, dict):
            raise PublishingSecurityError("The stored publishing credential is invalid; reconnect this provider.")
        return value

    def delete(self, workspace_id: str, provider: str) -> None:
        try:
            self.keyring.delete_password(_SERVICE, self._account(workspace_id, provider))
        except Exception as exc:
            missing = getattr(getattr(self.keyring, "errors", None), "PasswordDeleteError", ())
            if missing and isinstance(exc, missing):
                return
            raise PublishingSecurityError("The OS credential vault could not delete this publishing credential.") from exc


def _validate_public_site(site_url: str) -> str:
    if not isinstance(site_url, str) or len(site_url) > 500 or site_url != site_url.strip():
        raise ValueError("Provide the public HTTPS address of the WordPress site.")
    try:
        parsed = urllib.parse.urlsplit(site_url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("WordPress site URL is malformed.") from exc
    if (parsed.scheme.casefold() != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or port not in (None, 443)
            or parsed.hostname.casefold() in {"localhost"}):
        raise ValueError("WordPress must use a public HTTPS site URL without credentials, query strings or custom ports.")
    host = parsed.hostname.encode("idna").decode("ascii").casefold()
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise PublishingSecurityError("The WordPress site could not be resolved for a safe connection check.") from exc
    if not addresses or any(not ipaddress.ip_address(item[4][0].split("%", 1)[0]).is_global
                            for item in addresses):
        raise ValueError("WordPress site must resolve only to public IP addresses.")
    return urllib.parse.urlunsplit(("https", host, parsed.path.rstrip("/"), "", ""))


def _json_request(url: str, *, method: str = "GET", payload: dict | None = None,
                  headers: dict | None = None, timeout: int = 20) -> dict:
    if not url.startswith("https://") or len(url) > 2048:
        raise PublishingSecurityError("Publishing API URL failed HTTPS validation.")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    if body is not None and len(body) > 600_000:
        raise ValueError("Publishing payload exceeds 600 KB.")
    request = Request(url, data=body, headers={
        "Accept": "application/json",
        "User-Agent": "SovereignOS-Publishing/1",
        **({"Content-Type": "application/json; charset=utf-8"} if body is not None else {}),
        **(headers or {}),
    }, method=method)
    try:
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise PublishingSecurityError("Publishing provider returned an oversized response.")
            data = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(data, dict):
                raise PublishingSecurityError("Publishing provider returned an invalid response.")
            return data
    except HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            raise PublishingSecurityError("Publishing provider redirected the request; redirects are blocked.") from exc
        if exc.code in (401, 403):
            raise PublishingSecurityError("Publishing provider rejected the credential or required permissions.") from exc
        if exc.code == 404:
            raise PublishingSecurityError("The connected publishing destination or API endpoint was not found.") from exc
        raise PublishingSecurityError("Publishing provider request failed (HTTP " + str(exc.code) + ").") from exc
    except (URLError, TimeoutError, ValueError, UnicodeError) as exc:
        raise PublishingSecurityError("Publishing provider could not be reached or returned invalid data.") from exc


class PublishingService:
    """Workspace-isolated connection manager and fixed provider API clients."""

    def __init__(self, lifecycle: PluginLifecycleStore, vault=None):
        self.lifecycle = lifecycle
        self.vault = vault

    def _vault(self):
        if self.vault is None:
            self.vault = PublishingCredentialVault()
        return self.vault

    def _install(self, workspace_id: str) -> None:
        if self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID) is None:
            self.lifecycle.install(workspace_id, PLUGIN_ID)

    def connect_wordpress(self, workspace_id: str, site_url: str,
                          username: str, app_password: str) -> dict:
        site = _validate_public_site(site_url)
        if (not isinstance(username, str) or not username.strip() or len(username) > 160
                or not isinstance(app_password, str) or len(app_password.strip()) < 12
                or len(app_password) > 256):
            raise ValueError("WordPress username and an application password are required.")
        secret = {"username": username.strip(), "app_password": app_password.strip()}
        auth = base64.b64encode((secret["username"] + ":" + secret["app_password"]).encode()).decode()
        identity = _json_request(site + "/wp-json/wp/v2/users/me?context=edit",
                                 headers={"Authorization": "Basic " + auth})
        if not isinstance(identity.get("id"), int):
            raise PublishingSecurityError("WordPress did not verify an authenticated editor account.")
        self._install(workspace_id)
        self.lifecycle.update_config(workspace_id, PLUGIN_ID, {
            "wordpress": {"site_url": site, "account": str(identity.get("name", ""))[:120]},
        })
        self._vault().put(workspace_id, "wordpress", secret)
        return {"connected": True, "provider": "wordpress",
                "site_url": site, "account": str(identity.get("name", ""))[:120]}

    def connect_blogger(self, workspace_id: str, blog_id: str,
                        client_id: str, client_secret: str, refresh_token: str) -> dict:
        if not isinstance(blog_id, str) or not re.fullmatch(r"[0-9]{1,32}", blog_id):
            raise ValueError("Provide the numeric Blogger blog ID.")
        values = (client_id, client_secret, refresh_token)
        if any(not isinstance(v, str) or not v.strip() or len(v) > 4096 for v in values):
            raise ValueError("Blogger OAuth client ID, client secret and refresh token are required.")
        secret = {"client_id": client_id, "client_secret": client_secret,
                  "refresh_token": refresh_token}
        token = self._blogger_access_token(secret)
        blog = _json_request("https://www.googleapis.com/blogger/v3/blogs/"
                             + urllib.parse.quote(blog_id, safe=""),
                             headers={"Authorization": "Bearer " + token})
        if str(blog.get("id")) != blog_id:
            raise PublishingSecurityError("Google did not verify the selected Blogger blog.")
        self._install(workspace_id)
        self.lifecycle.update_config(workspace_id, PLUGIN_ID, {
            "blogger": {"blog_id": blog_id, "blog_name": str(blog.get("name", ""))[:160],
                        "url": str(blog.get("url", ""))[:500]},
        })
        self._vault().put(workspace_id, "blogger", secret)
        return {"connected": True, "provider": "blogger",
                "blog_id": blog_id, "blog_name": str(blog.get("name", ""))[:160],
                "url": str(blog.get("url", ""))[:500]}

    def connect_facebook(self, workspace_id: str, page_id: str,
                         page_access_token: str, graph_version: str = "v24.0") -> dict:
        if not isinstance(page_id, str) or not re.fullmatch(r"[0-9]{5,30}", page_id):
            raise ValueError("Provide a Facebook Page ID, not a personal profile.")
        if (not isinstance(page_access_token, str) or len(page_access_token) < 30
                or len(page_access_token) > 4096):
            raise ValueError("A Facebook Page access token is required.")
        if not isinstance(graph_version, str) or not re.fullmatch(r"v[0-9]{1,2}\.[0-9]", graph_version):
            raise ValueError("Facebook Graph API version must use a vNN.N format.")
        token = page_access_token.strip()
        page = _json_request("https://graph.facebook.com/" + graph_version + "/"
                             + page_id + "?fields=id,name",
                             headers={"Authorization": "Bearer " + token})
        if str(page.get("id")) != page_id:
            raise PublishingSecurityError("Meta did not verify the selected Facebook Page.")
        self._install(workspace_id)
        self.lifecycle.update_config(workspace_id, PLUGIN_ID, {
            "facebook": {"page_id": page_id, "page_name": str(page.get("name", ""))[:160],
                         "graph_version": graph_version},
        })
        self._vault().put(workspace_id, "facebook", {"page_access_token": token})
        return {"connected": True, "provider": "facebook",
                "page_id": page_id, "page_name": str(page.get("name", ""))[:160]}

    def _blogger_access_token(self, secret: dict) -> str:
        payload = urllib.parse.urlencode({
            "client_id": secret["client_id"], "client_secret": secret["client_secret"],
            "refresh_token": secret["refresh_token"], "grant_type": "refresh_token",
        }).encode()
        request = Request("https://oauth2.googleapis.com/token", data=payload,
                          headers={"Content-Type": "application/x-www-form-urlencoded",
                                   "Accept": "application/json"},
                          method="POST")
        try:
            with build_opener(_NoRedirect()).open(request, timeout=20) as response:
                data = json.loads(response.read(64_001).decode("utf-8"))
        except Exception as exc:
            raise PublishingSecurityError("Google could not refresh the Blogger publishing credential.") from exc
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise PublishingSecurityError("Google did not issue a valid Blogger access token.")
        return token

    def status(self, workspace_id: str) -> dict:
        installation = self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID)
        config = self.lifecycle.get_workspace_plugin_config(workspace_id, PLUGIN_ID) if installation else {}
        providers = {}
        for provider in sorted(_PROVIDERS):
            try:
                secret = self._vault().get(workspace_id, provider)
                available = bool(secret)
                reason = "" if available else "Not connected."
            except PublishingSecurityError:
                available, reason = False, "Native OS credential vault unavailable."
            providers[provider] = {
                "connected": available,
                "account": (config.get(provider) or {}).get("account")
                           or (config.get(provider) or {}).get("page_name")
                           or (config.get(provider) or {}).get("blog_name"),
                "destination": (config.get(provider) or {}).get("site_url")
                               or (config.get(provider) or {}).get("url")
                               or (config.get(provider) or {}).get("page_id")
                               or (config.get(provider) or {}).get("blog_id"),
                "reason": reason,
            }
        return {"plugin_installed": bool(installation),
                "plugin_status": installation.get("status") if installation else "not_installed",
                "providers": providers}

    def disconnect(self, workspace_id: str, provider: str) -> dict:
        if provider not in _PROVIDERS:
            raise ValueError("Unsupported publishing provider.")
        self._vault().delete(workspace_id, provider)
        installation = self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID)
        if installation:
            config = self.lifecycle.get_workspace_plugin_config(workspace_id, PLUGIN_ID)
            config.pop(provider, None)
            self.lifecycle.update_config(workspace_id, PLUGIN_ID, config)
            # Revoke every capability that could use the disconnected destination.
            for capability in installation.get("capabilities", []):
                capability_id = capability["capability_id"]
                if installation.get("permissions", {}).get(capability_id) is True:
                    self.lifecycle.set_permission(
                        workspace_id, PLUGIN_ID, capability_id, False,
                        note=provider + " destination disconnected",
                    )
            current = self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID)
            if current and current.get("status") == "enabled":
                self.lifecycle.set_enabled(workspace_id, PLUGIN_ID, False)
        return {"provider": provider, "disconnected": True,
                "permissions_revoked": True, "plugin_disabled": True}

    @staticmethod
    def _validate_post(capability_id: str, payload: dict) -> dict:
        required = {"provider", "title", "content"}
        allowed = required | {"excerpt", "link", "labels", "scheduled_at", "featured_image_path"}
        if not required.issubset(payload) or set(payload) - allowed:
            raise ValueError("Publishing requires provider, title and content, with only supported optional fields.")
        provider = payload["provider"]
        if provider not in _PROVIDERS:
            raise ValueError("Choose one connected WordPress, Blogger or Facebook Page destination.")
        title, content = payload["title"], payload["content"]
        if not isinstance(title, str) or not title.strip() or len(title) > 300:
            raise ValueError("Post title must contain 1 to 300 characters.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 100_000:
            raise ValueError("Post content must contain up to 100 KB of text.")
        if provider == "facebook" and len(content) > 63_000:
            raise ValueError("Facebook Page post text exceeds the supported limit.")
        excerpt = payload.get("excerpt", "")
        if not isinstance(excerpt, str) or len(excerpt) > 1000:
            raise ValueError("Post excerpt exceeds 1000 characters.")
        link = payload.get("link")
        if link is not None:
            parsed = urllib.parse.urlsplit(link) if isinstance(link, str) else None
            if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or len(link) > 2048:
                raise ValueError("Post links must be public HTTPS URLs.")
        labels = payload.get("labels", [])
        if not isinstance(labels, list) or len(labels) > 20 or any(not isinstance(x, str) or len(x) > 80 for x in labels):
            raise ValueError("Post labels must be a list of at most 20 short strings.")
        image_path = payload.get("featured_image_path")
        if image_path is not None:
            if (not isinstance(image_path, str) or not image_path or len(image_path) > 240
                    or image_path.startswith("/") or chr(92) in image_path or chr(0) in image_path
                    or any(part in {"", ".", ".."} for part in image_path.split("/"))
                    or image_path.rsplit(".", 1)[-1].casefold() not in {"jpg", "jpeg", "png", "webp"}):
                raise ValueError("Featured image must be a workspace-relative JPG, PNG or WebP file path.")
            if provider != "wordpress":
                raise ValueError("Local featured-image upload is currently supported only for WordPress.");

        if capability_id == "publishing.post.schedule":
            stamp = payload.get("scheduled_at")
            if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)", stamp):
                raise ValueError("Scheduled posts require a timezone-aware ISO 8601 timestamp.")
        elif "scheduled_at" in payload:
            raise ValueError("scheduled_at is valid only for the schedule capability.")
        return payload

    def execute(self, context: PluginExecutionContext, payload: dict) -> dict:
        capability = context.capability_id
        if capability not in {item["capability_id"] for item in _CAPABILITIES}:
            raise ValueError("Unsupported publishing capability.")
        data = self._validate_post(capability, payload)
        provider = data["provider"]
        secret = self._vault().get(context.workspace_id, provider)
        if not secret:
            raise PermissionError("Connect this publishing destination in the active workspace first.")
        config = self.lifecycle.get_workspace_plugin_config(context.workspace_id, PLUGIN_ID)
        destination = config.get(provider) or {}
        if provider == "facebook" and capability == "publishing.post.create_draft":
            return self._save_local_facebook_draft(context.workspace_id, data)
        if provider == "wordpress":
            return self._wordpress(context.workspace_id, secret, destination, capability, data)
        if provider == "blogger":
            return self._blogger(secret, destination, capability, data)
        return self._facebook(secret, destination, capability, data)

    def _save_local_facebook_draft(self, workspace_id, data):
        from datetime import datetime, timezone
        from uuid import uuid4
        from .agent_tools import workspace_root
        root = workspace_root(self.lifecycle.db_path, workspace_id)
        folder = root / "publishing" / "drafts"
        current = root
        for part in ("publishing", "drafts"):
            current = current / part
            if current.is_symlink():
                raise ValueError("Publishing draft folder cannot cross symbolic links.")
        folder.mkdir(parents=True, exist_ok=True)
        draft_id = "local-draft-" + uuid4().hex
        target = folder / (draft_id + ".json")
        record = {
            "id": draft_id, "provider": "facebook", "title": data["title"],
            "content": data["content"], "link": data.get("link"),
            "labels": data.get("labels", []),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "state": "local_draft_not_published",
        }
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True),
                              encoding="utf-8")
        temporary.replace(target)
        return {"verified": True, "provider": "facebook", "post_id": draft_id,
                "status": "draft", "local_only": True,
                "path": target.relative_to(root).as_posix()}

    def _upload_wordpress_media(self, workspace_id, site, auth, relative_path):
        import mimetypes
        from pathlib import PurePosixPath
        from .agent_tools import workspace_root
        root = workspace_root(self.lifecycle.db_path, workspace_id)
        relative = PurePosixPath(relative_path)
        target = root
        for part in relative.parts:
            target = target / part
            if target.is_symlink():
                raise ValueError("Featured image cannot cross a symbolic link.")
        resolved = target.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError("Featured image escaped the active workspace.") from exc
        if not resolved.is_file():
            raise FileNotFoundError("Featured image does not exist in this workspace.")
        size = resolved.stat().st_size
        if size < 1 or size > 10 * 1024 * 1024:
            raise ValueError("WordPress featured images must be between 1 byte and 10 MB.")
        content_type = mimetypes.guess_type(resolved.name)[0]
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError("WordPress featured image format is unsupported.")
        data = resolved.read_bytes()
        valid_signature = (
            (content_type == "image/png" and data.startswith(b"\\x89PNG\\r\\n\\x1a\\n"))
            or (content_type == "image/jpeg" and data.startswith(b"\\xff\\xd8\\xff"))
            or (content_type == "image/webp" and len(data) >= 12
                and data.startswith(b"RIFF") and data[8:12] == b"WEBP")
        )
        if not valid_signature:
            raise ValueError("Featured image content does not match its declared image format.")
        safe_filename = re.sub(r"[^A-Za-z0-9._-]", "_", resolved.name)[:120] or "featured-image"
        request = Request(site + "/wp-json/wp/v2/media", data=data, headers={
            "Authorization": "Basic " + auth,
            "Content-Type": content_type,
            "Content-Disposition": 'attachment; filename="' + safe_filename + '"',
            "Accept": "application/json",
        }, method="POST")
        try:
            with build_opener(_NoRedirect()).open(request, timeout=30) as response:
                result = json.loads(response.read(128_001).decode("utf-8"))
        except Exception as exc:
            raise PublishingSecurityError("WordPress featured image upload failed or could not be verified.") from exc
        if not isinstance(result, dict) or not isinstance(result.get("id"), int):
            raise PublishingSecurityError("WordPress did not confirm the featured image upload.")
        return {"id": result["id"], "url": result.get("source_url")}

    def _wordpress(self, workspace_id, secret, destination, capability, data):
        site = destination.get("site_url")
        if not site:
            raise PublishingSecurityError("WordPress destination configuration is missing.")
        auth = base64.b64encode((secret["username"] + ":" + secret["app_password"]).encode()).decode()
        status = "draft" if capability == "publishing.post.create_draft" else (
            "future" if capability == "publishing.post.schedule" else "publish")
        post = {"title": data["title"], "content": data["content"],
                "excerpt": data.get("excerpt", ""), "status": status}
        media = None
        if data.get("featured_image_path"):
            media = self._upload_wordpress_media(
                workspace_id, site, auth, data["featured_image_path"]
            )
            post["featured_media"] = media["id"]
        if data.get("link"):
            post["meta"] = {"_sovereign_source_link": data["link"]}
        if capability == "publishing.post.schedule":
            post["date"] = data["scheduled_at"]
        result = _json_request(site + "/wp-json/wp/v2/posts", method="POST",
                               payload=post, headers={"Authorization": "Basic " + auth})
        if not isinstance(result.get("id"), int) or not result.get("link"):
            raise PublishingSecurityError("WordPress did not confirm the created post.")
        return {"verified": True, "provider": "wordpress", "post_id": result["id"],
                "status": result.get("status"), "url": result.get("link"),
                "operation": "draft" if status == "draft" else status,
                **({"featured_media_id": media["id"]} if media else {})}

    def _blogger(self, secret, destination, capability, data):
        blog_id = destination.get("blog_id")
        if not blog_id:
            raise PublishingSecurityError("Blogger destination configuration is missing.")
        token = self._blogger_access_token(secret)
        is_draft = capability == "publishing.post.create_draft"
        post = {"title": data["title"], "content": data["content"],
                "labels": data.get("labels", [])}
        if capability == "publishing.post.schedule":
            post["published"] = data["scheduled_at"]
        url = ("https://www.googleapis.com/blogger/v3/blogs/"
               + urllib.parse.quote(str(blog_id), safe="") + "/posts/"
               + ("?isDraft=true" if is_draft else ""))
        result = _json_request(url, method="POST", payload=post,
                               headers={"Authorization": "Bearer " + token})
        if not result.get("id") or not result.get("url"):
            raise PublishingSecurityError("Blogger did not confirm the created post.")
        if capability == "publishing.post.schedule":
            from datetime import datetime, timezone
            published = result.get("published")
            try:
                scheduled_for = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
                if scheduled_for.tzinfo is None or scheduled_for <= datetime.now(timezone.utc):
                    raise ValueError("not a future publication date")
            except (TypeError, ValueError) as exc:
                raise PublishingSecurityError(
                    "Blogger did not verify that the post is scheduled for the requested future date."
                ) from exc
            return {"verified": True, "provider": "blogger", "post_id": str(result["id"]),
                    "url": result["url"], "status": "scheduled", "scheduled_at": published}
        return {"verified": True, "provider": "blogger", "post_id": str(result["id"]),
                "url": result["url"], "status": "draft" if is_draft else "published"}

    def _facebook(self, secret, destination, capability, data):
        page_id = destination.get("page_id")
        version = destination.get("graph_version", "v24.0")
        if not page_id:
            raise PublishingSecurityError("Facebook Page destination configuration is missing.")
        token = secret["page_access_token"]
        if capability == "publishing.post.create_draft":
            raise ValueError("Facebook Pages API does not provide a private post-draft endpoint; save the draft in SovereignOS instead.")
        if capability == "publishing.post.schedule":
            stamp = data["scheduled_at"]
            from datetime import datetime
            scheduled = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            import time
            unix_time = int(scheduled.timestamp())
            now = int(time.time())
            if unix_time < now + 600:
                raise ValueError("Facebook scheduled posts must be at least ten minutes in the future.")
            if unix_time > now + 75 * 24 * 3600:
                raise ValueError("Facebook scheduled posts cannot be more than 75 days ahead.")
            fields = {"message": data["content"], "published": "false",
                      "scheduled_publish_time": str(unix_time)}
        else:
            fields = {"message": data["content"]}
        if data.get("link"):
            fields["link"] = data["link"]
        url = "https://graph.facebook.com/" + version + "/" + page_id + "/feed"
        body = urllib.parse.urlencode(fields).encode("utf-8")
        request = Request(url, data=body, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }, method="POST")
        try:
            with build_opener(_NoRedirect()).open(request, timeout=20) as response:
                result = json.loads(response.read(64_001).decode("utf-8"))
        except Exception as exc:
            raise PublishingSecurityError("Facebook Page publishing failed or could not be verified.") from exc
        post_id = result.get("id") if isinstance(result, dict) else None
        if not isinstance(post_id, str) or not post_id:
            raise PublishingSecurityError("Meta did not confirm the created Facebook Page post.")
        return {"verified": True, "provider": "facebook", "post_id": post_id,
                "status": "scheduled" if capability == "publishing.post.schedule" else "published"}

    def health_check(self, workspace_id: str | None = None) -> dict:
        if not workspace_id:
            return {"available": False, "reason": "Workspace context is required."}
        status = self.status(workspace_id)
        connected = [name for name, item in status["providers"].items() if item["connected"]]
        return {"available": bool(connected), "connected_providers": connected,
                "reason": "" if connected else "Connect at least one publishing destination in this workspace."}


class PublishingAdapter(PluginAdapter):
    execution_targets = frozenset({"cloud"})

    def __init__(self, service: PublishingService):
        self.service = service

    def health_check(self, workspace_id: str | None = None) -> dict:
        return self.service.health_check(workspace_id)

    def execute(self, context: PluginExecutionContext, payload):
        context.check_cancelled()
        return self.service.execute(context, dict(payload))


def register_builtin_publishing_plugin(lifecycle: PluginLifecycleStore,
                                       runtime: PluginRuntime,
                                       service: PublishingService | None = None) -> PublishingService:
    existing = lifecycle.get_registry_plugin(PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=PLUGIN_ID, name=PLUGIN_NAME, version=PLUGIN_VERSION,
            source_type="builtin", capabilities=_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "providers": ["wordpress", "blogger", "facebook"],
                      "credentials": "native_os_vault"},
        )
    expected = {item["capability_id"]: item for item in _CAPABILITIES}
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    if (existing.get("source_type") != "builtin" or existing.get("version") != PLUGIN_VERSION
            or set(actual) != set(expected)
            or any(actual[key].get("version") != expected[key]["version"]
                   or actual[key].get("execution_target") != "cloud"
                   or actual[key].get("risk_level") != expected[key]["risk_level"]
                   for key in expected)):
        raise PublishingSecurityError("Publishing plugin metadata does not match its trusted adapter contract.")
    manager = service or PublishingService(lifecycle)
    adapter = PublishingAdapter(manager)
    for capability_id in expected:
        runtime.register_builtin(PLUGIN_ID, capability_id, adapter)
    return manager
