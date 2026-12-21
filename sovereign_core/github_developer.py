"""Permissioned GitHub development integration for SovereignOS.

Credentials live only in an approved native OS vault. Repository access is
workspace-scoped and allowlisted. Mutating operations are dispatched only
through PluginRuntime, which enforces the workspace grant and durable approval.
No operation merges pull requests or deploys software.
"""
from __future__ import annotations

import base64
import json
import re
from collections.abc import Mapping
import urllib.parse
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .plugin_lifecycle import PluginLifecycleStore
from .plugin_runtime import PluginAdapter, PluginExecutionContext, PluginRuntime


PLUGIN_ID = "sovereign.github.developer"
PLUGIN_NAME = "Sovereign GitHub Development"
PLUGIN_VERSION = "1.0.0"
_SERVICE = "SovereignOS-GitHub"
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")
_BRANCH = re.compile(r"sovereignos/[a-z0-9][a-z0-9._/-]{1,100}\Z")
_TOKEN = re.compile(r"github_pat_[A-Za-z0-9_]{20,255}\Z")
_CAPABILITIES = [
    {"capability_id": "github.repository.inspect", "version": "1",
     "execution_target": "cloud", "risk_level": "low",
     "contract": {"input": "object", "required": ["repository"],
                  "description": "Read repository metadata for one explicitly allowlisted repository."}},
    {"capability_id": "github.repository.tree", "version": "1",
     "execution_target": "cloud", "risk_level": "low",
     "contract": {"input": "object", "required": ["repository", "ref"],
                  "description": "List bounded, non-secret repository paths for an allowlisted repository and ref."}},
    {"capability_id": "github.file.read", "version": "1",
     "execution_target": "cloud", "risk_level": "low",
     "contract": {"input": "object", "required": ["repository", "path", "ref"],
                  "description": "Read one bounded UTF-8 source or documentation file while excluding credentials and secret paths."}},
    {"capability_id": "github.checks.read", "version": "1",
     "execution_target": "cloud", "risk_level": "low",
     "contract": {"input": "object", "required": ["repository", "ref"],
                  "description": "Read GitHub Actions check summaries for an allowlisted repository and ref."}},
    {"capability_id": "github.branch.create", "version": "1",
     "execution_target": "cloud", "risk_level": "medium",
     "contract": {"input": "object", "required": ["repository", "branch", "base_ref"],
                  "human_approval_required": True,
                  "description": "Create an isolated sovereignos/* development branch from an existing ref."}},
    {"capability_id": "github.commit.create", "version": "1",
     "execution_target": "cloud", "risk_level": "high",
     "contract": {"input": "object", "required": ["repository", "branch", "message", "files"],
                  "human_approval_required": True,
                  "description": "Commit bounded text-file changes to an existing sovereignos/* branch; never force-push or write to the default branch."}},
    {"capability_id": "github.pull_request.create", "version": "1",
     "execution_target": "cloud", "risk_level": "medium",
     "contract": {"input": "object", "required": ["repository", "head", "base", "title"],
                  "human_approval_required": True,
                  "description": "Open a draft pull request from a sovereignos/* branch. Never merge or deploy."}},
]


class GitHubSecurityError(RuntimeError):
    """Safe, user-displayable GitHub connection or execution failure."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _validate_repository_file_path(path: str) -> list[str]:
    if not isinstance(path, str) or not path or len(path) > 240 or path.startswith("/") or chr(92) in path or chr(0) in path:
        raise ValueError("GitHub file paths must be safe relative repository paths.")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("GitHub file paths cannot contain traversal segments.")
    lower_parts = [part.casefold() for part in parts]
    forbidden = {".git", ".ssh", "secrets", ".github"}
    sensitive_names = {
        ".npmrc", ".pypirc", ".netrc", "credentials", "credentials.json",
        "id_rsa", "id_ed25519", "id_ecdsa", "authorized_keys", "known_hosts",
        "kubeconfig", "service-account.json",
    }
    if any(part in forbidden or part in sensitive_names or part.startswith(".env")
           or "secret" in part or "credential" in part for part in lower_parts):
        raise ValueError("Credential, secret and workflow paths cannot be read by this integration.")
    lower = path.casefold()
    if lower.endswith((".pem", ".key", ".p12", ".pfx", ".sqlite", ".db", ".crt", ".cer", ".der", ".jks", ".keystore", ".ppk", ".gpg", ".pgp")):
        raise ValueError("Credential and database files cannot be read by this integration.")
    return parts


def _contains_secret_material(content: str) -> bool:
    patterns = (
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        r"\bgithub_pat_[A-Za-z0-9_]{20,}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
        r"\bAKIA[0-9A-Z]{16}\b",
    )
    return any(re.search(pattern, content) for pattern in patterns)


def validate_github_tool_input(capability_id: str, arguments) -> dict:
    """Validate every agent/plugin GitHub payload before it reaches the network adapter."""
    if not isinstance(arguments, Mapping):
        raise ValueError("GitHub tool arguments must be an object.")
    payload = dict(arguments)
    schemas = {
        "github.repository.inspect": {"repository"},
        "github.repository.tree": {"repository", "ref"},
        "github.file.read": {"repository", "path", "ref"},
        "github.checks.read": {"repository", "ref"},
        "github.branch.create": {"repository", "branch", "base_ref"},
        "github.commit.create": {"repository", "branch", "message", "files"},
        "github.pull_request.create": {"repository", "head", "base", "title", "body"},
    }
    required = {
        "github.repository.inspect": {"repository"},
        "github.repository.tree": {"repository", "ref"},
        "github.file.read": {"repository", "path", "ref"},
        "github.checks.read": {"repository", "ref"},
        "github.branch.create": {"repository", "branch", "base_ref"},
        "github.commit.create": {"repository", "branch", "message", "files"},
        "github.pull_request.create": {"repository", "head", "base", "title"},
    }
    if capability_id not in schemas:
        raise ValueError("GitHub capability is not registered.")
    if not required[capability_id].issubset(payload) or set(payload) - schemas[capability_id]:
        raise ValueError("GitHub capability arguments do not match the registered contract.")
    repository = payload.get("repository")
    if not isinstance(repository, str) or not _REPO.fullmatch(repository):
        raise ValueError("Provide a valid owner/repository identifier.")
    owner, name = repository.split("/", 1)
    if owner in {"", ".", ".."} or name in {"", ".", ".."}:
        raise ValueError("Repository identifiers cannot contain traversal segments.")
    if capability_id in {"github.repository.tree", "github.file.read", "github.checks.read"}:
        ref = payload["ref"]
        if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", ref) or ".." in ref or "//" in ref:
            raise ValueError("Provide a valid branch or commit reference.")
    if capability_id == "github.file.read":
        _validate_repository_file_path(payload["path"])
    if capability_id == "github.checks.read":
        ref = payload["ref"]
        if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", ref) or ".." in ref or "//" in ref:
            raise ValueError("Provide a valid branch or commit reference.")
    if capability_id == "github.branch.create":
        branch, base_ref = payload["branch"], payload["base_ref"]
        if not isinstance(branch, str) or not _BRANCH.fullmatch(branch) or ".." in branch or "//" in branch or branch.endswith("/"):
            raise ValueError("New branches must use a safe sovereignos/<task-name> name.")
        if not isinstance(base_ref, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", base_ref) or ".." in base_ref or "//" in base_ref:
            raise ValueError("Provide a valid base branch or commit reference.")
    if capability_id == "github.commit.create":
        branch, message, files = payload["branch"], payload["message"], payload["files"]
        if not isinstance(branch, str) or not _BRANCH.fullmatch(branch) or ".." in branch or "//" in branch or branch.endswith("/"):
            raise ValueError("Commits are restricted to sovereignos/* development branches.")
        if not isinstance(message, str) or not message.strip() or len(message) > 200:
            raise ValueError("Provide a commit message up to 200 characters.")
        if not isinstance(files, list) or not 1 <= len(files) <= 30:
            raise ValueError("A commit must contain between one and thirty text files.")
        forbidden_parts = {".github/workflows", ".github/actions", ".git", ".ssh", "secrets", "node_modules", ".venv"}
        forbidden_suffixes = (".pem", ".key", ".p12", ".pfx", ".sqlite", ".db", ".crt", ".cer", ".der", ".jks", ".keystore", ".ppk")
        seen, total = set(), 0
        for item in files:
            if not isinstance(item, dict) or set(item) != {"path", "content"}:
                raise ValueError("Each commit file requires only path and text content.")
            file_path, content = item["path"], item["content"]
            if not isinstance(file_path, str) or not file_path or len(file_path) > 240 or file_path.startswith("/") or chr(92) in file_path or chr(0) in file_path:
                raise ValueError("Commit file paths must be safe relative repository paths.")
            parts = file_path.split("/")
            if any(part in {"", ".", ".."} for part in parts) or any("/".join(parts[:n]) in forbidden_parts for n in range(1, len(parts)+1)):
                raise ValueError("This path is protected from automated self-development.")
            lower = file_path.casefold()
            lower_parts = [part.casefold() for part in parts]
            sensitive_names = {".npmrc", ".pypirc", ".netrc", "credentials", "id_rsa", "id_ed25519", "id_ecdsa", "authorized_keys", "known_hosts", "kubeconfig"}
            if (
                lower.endswith(forbidden_suffixes)
                or any(part.startswith(".env") or part in sensitive_names or "secret" in part or "credential" in part for part in lower_parts)
            ):
                raise ValueError("Credential, secret and database files cannot be committed by this integration.")
            if file_path in seen or not isinstance(content, str) or chr(0) in content or _contains_secret_material(content) or len(content.encode("utf-8")) > 40_000:
                raise ValueError("Commit paths must be unique and each text file must be no larger than 40 KB.")
            seen.add(file_path)
            total += len(content.encode("utf-8"))
            if total > 48_000:
                raise ValueError("The total self-development commit is limited to 48 KB to fit the trusted plugin-runtime payload ceiling.")
    if capability_id == "github.pull_request.create":
        head, base, title = payload["head"], payload["base"], payload["title"]
        body = payload.get("body", "")
        if not isinstance(head, str) or not _BRANCH.fullmatch(head) or ".." in head or "//" in head:
            raise ValueError("Pull requests must use a sovereignos/* development branch.")
        if not isinstance(base, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", base) or ".." in base or "//" in base:
            raise ValueError("Provide a valid base branch.")
        if not isinstance(title, str) or not title.strip() or len(title) > 256:
            raise ValueError("Pull request title must contain 1 to 256 characters.")
        if not isinstance(body, str) or len(body) > 8000:
            raise ValueError("Pull request body exceeds the 8 KB limit.")
        payload["body"] = body
    return payload


class GitHubTokenVault:
    """Store fine-grained GitHub tokens only in an approved native credential vault."""

    def __init__(self, keyring_module=None):
        if keyring_module is None:
            try:
                import keyring as keyring_module
            except ImportError as exc:
                raise GitHubSecurityError(
                    "Secure OS credential storage is unavailable; GitHub connection is disabled."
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
                raise GitHubSecurityError(
                    "No approved native credential vault is available; GitHub connection is disabled."
                )
        except GitHubSecurityError:
            raise
        except Exception as exc:
            raise GitHubSecurityError("The operating-system credential vault could not be opened.") from exc

    @staticmethod
    def _account(workspace_id: str) -> str:
        if not isinstance(workspace_id, str) or not workspace_id or len(workspace_id) > 128:
            raise ValueError("Invalid GitHub workspace identity.")
        return workspace_id + ":github"

    def put(self, workspace_id: str, token: str) -> None:
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            raise ValueError("Use a GitHub fine-grained personal access token.")
        try:
            self.keyring.set_password(_SERVICE, self._account(workspace_id), token)
        except Exception as exc:
            raise GitHubSecurityError("The operating-system credential vault could not store the GitHub token.") from exc

    def get(self, workspace_id: str) -> str | None:
        try:
            token = self.keyring.get_password(_SERVICE, self._account(workspace_id))
        except Exception as exc:
            raise GitHubSecurityError("The operating-system credential vault is unavailable.") from exc
        if token is not None and (not isinstance(token, str) or not _TOKEN.fullmatch(token)):
            raise GitHubSecurityError("The stored GitHub credential is invalid; disconnect and reconnect.")
        return token

    def delete(self, workspace_id: str) -> None:
        try:
            self.keyring.delete_password(_SERVICE, self._account(workspace_id))
        except Exception as exc:
            errors = getattr(self.keyring, "errors", None)
            missing = getattr(errors, "PasswordDeleteError", ())
            if missing and isinstance(exc, missing):
                return
            raise GitHubSecurityError("The operating-system credential vault could not delete the GitHub token.") from exc


class GitHubDeveloperService:
    """Workspace allowlist, credential lifecycle and bounded GitHub API client."""

    def __init__(self, lifecycle: PluginLifecycleStore, vault: GitHubTokenVault | None = None):
        self.lifecycle = lifecycle
        self.vault = vault

    def _vault(self):
        if self.vault is None:
            self.vault = GitHubTokenVault()
        return self.vault

    @staticmethod
    def _request(token: str, method: str, path: str, payload: dict | None = None) -> dict:
        if not isinstance(path, str) or not path.startswith("/repos/") and path != "/user":
            raise GitHubSecurityError("The GitHub request path is not permitted.")
        if "://" in path or chr(92) in path or chr(0) in path:
            raise GitHubSecurityError("The GitHub request path is invalid.")
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8") if payload is not None else None
        if body is not None and len(body) > 600_000:
            raise GitHubSecurityError("The GitHub request payload exceeds the safety limit.")
        request = Request(
            "https://api.github.com" + path,
            data=body,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + token,
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "SovereignOS-GitHub-Developer/1",
                **({"Content-Type": "application/json"} if body is not None else {}),
            },
            method=method,
        )
        try:
            with build_opener(_NoRedirect()).open(request, timeout=20) as response:
                raw = response.read(1_000_001)
                if len(raw) > 1_000_000:
                    raise GitHubSecurityError("GitHub returned an oversized response.")
                if not raw:
                    return {}
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise GitHubSecurityError("GitHub returned an invalid response.")
                return result
        except HTTPError as exc:
            if exc.code == 401:
                raise GitHubSecurityError("GitHub authentication expired or the token was revoked.") from exc
            if exc.code == 403:
                raise GitHubSecurityError("GitHub denied this operation; check fine-grained token permissions and repository access.") from exc
            if exc.code == 404:
                raise GitHubSecurityError("The GitHub repository, branch or resource was not found or is not accessible.") from exc
            if exc.code == 422:
                raise GitHubSecurityError("GitHub rejected this change; the branch may have moved or the resource may already exist.") from exc
            raise GitHubSecurityError("The GitHub API request failed safely (HTTP " + str(exc.code) + ").") from exc
        except (URLError, TimeoutError, ValueError, UnicodeError) as exc:
            raise GitHubSecurityError("GitHub could not be reached or returned invalid data.") from exc

    @staticmethod
    def _validate_repositories(repositories) -> list[str]:
        if not isinstance(repositories, list) or not 1 <= len(repositories) <= 20:
            raise ValueError("Choose between one and twenty GitHub repositories.")
        result = []
        for value in repositories:
            if not isinstance(value, str):
                raise ValueError("Each repository must use owner/repository form.")
            value = value.strip()
            owner, name = value.split("/", 1) if value.count("/") == 1 else ("", "")
            if (
                not _REPO.fullmatch(value)
                or owner in {"", ".", ".."} or name in {"", ".", ".."}
                or value in result
            ):
                raise ValueError("Repository names must be unique owner/repository identifiers.")
            result.append(value)
        return result

    def connect(self, workspace_id: str, token: str, repositories: list[str]) -> dict:
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            raise ValueError("Use a GitHub fine-grained personal access token.")
        allowed = self._validate_repositories(repositories)
        identity = self._request(token, "GET", "/user")
        login = identity.get("login")
        if not isinstance(login, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,39}", login):
            raise GitHubSecurityError("GitHub did not return a valid authenticated account identity.")
        for repository in allowed:
            owner, name = repository.split("/", 1)
            self._request(token, "GET", "/repos/" + urllib.parse.quote(owner, safe="") + "/" + urllib.parse.quote(name, safe=""))
        installation = self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID)
        if installation is None:
            self.lifecycle.install(workspace_id, PLUGIN_ID)
        else:
            # A changed token or allowlist invalidates every prior capability grant.
            for capability in installation.get("capabilities", []):
                capability_id = capability["capability_id"]
                if installation.get("permissions", {}).get(capability_id) is True:
                    self.lifecycle.set_permission(
                        workspace_id, PLUGIN_ID, capability_id, False,
                        note="GitHub credential or repository allowlist changed",
                    )
            if installation.get("status") == "enabled":
                self.lifecycle.set_enabled(workspace_id, PLUGIN_ID, False)
        self.lifecycle.update_config(
            workspace_id, PLUGIN_ID,
            {"account": login, "repositories": allowed, "credential_storage": "native_os_vault"},
        )
        self._vault().put(workspace_id, token)
        return {
            "connected": True, "account": login, "repositories": allowed,
            "token_storage": "operating_system_credential_vault",
            "note": "Connection verified. Enable only the required GitHub capabilities in Security Centre.",
        }

    def status(self, workspace_id: str) -> dict:
        try:
            token = self._vault().get(workspace_id)
            vault_available = True
        except GitHubSecurityError:
            token, vault_available = None, False
        installation = self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID)
        config = self.lifecycle.get_workspace_plugin_config(workspace_id, PLUGIN_ID) if installation else {}
        return {
            "connected": bool(token),
            "vault_available": vault_available,
            "account": config.get("account") if token else None,
            "repositories": config.get("repositories", []) if token else [],
            "plugin_installed": bool(installation),
            "plugin_status": installation.get("status") if installation else "not_installed",
            "token_storage": "operating_system_credential_vault" if token else None,
        }

    def disconnect(self, workspace_id: str) -> dict:
        credential_deleted = True
        try:
            self._vault().delete(workspace_id)
        except GitHubSecurityError:
            credential_deleted = False
        installation = self.lifecycle.get_workspace_plugin(workspace_id, PLUGIN_ID)
        if installation:
            for capability in installation.get("capabilities", []):
                capability_id = capability["capability_id"]
                if installation.get("permissions", {}).get(capability_id) is True:
                    self.lifecycle.set_permission(
                        workspace_id, PLUGIN_ID, capability_id, False,
                        note="GitHub connection disconnected",
                    )
            if installation.get("status") == "enabled":
                self.lifecycle.set_enabled(workspace_id, PLUGIN_ID, False)
            self.lifecycle.update_config(
                workspace_id, PLUGIN_ID,
                {"account": "", "repositories": [], "credential_storage": "native_os_vault"},
            )
        return {
            "connected": False if credential_deleted else None,
            "credential_deleted": credential_deleted,
            "permissions_revoked": True,
            "plugin_disabled": True,
            **({"warning": "The plugin is disabled and all grants are revoked, but the operating-system vault could not confirm token deletion. Retry disconnect after restoring vault access."} if not credential_deleted else {}),
        }

    def _token_and_repo(self, workspace_id: str, payload: dict):
        repository = payload.get("repository")
        if not isinstance(repository, str) or not _REPO.fullmatch(repository):
            raise ValueError("Provide a valid owner/repository identifier.")
        config = self.lifecycle.get_workspace_plugin_config(workspace_id, PLUGIN_ID)
        if repository not in config.get("repositories", []):
            raise PermissionError("This repository is not allowlisted for the active workspace.")
        token = self._vault().get(workspace_id)
        if not token:
            raise GitHubSecurityError("Connect GitHub in this workspace before using development tools.")
        return token, repository

    def execute(self, context: PluginExecutionContext, payload: dict) -> dict:
        payload = validate_github_tool_input(context.capability_id, payload)
        token, repository = self._token_and_repo(context.workspace_id, payload)
        encoded_repo = "/repos/" + "/".join(urllib.parse.quote(part, safe="") for part in repository.split("/"))
        capability = context.capability_id
        if capability == "github.repository.inspect":
            data = self._request(token, "GET", encoded_repo)
            return {
                "verified": True, "repository": repository,
                "default_branch": data.get("default_branch"),
                "private": bool(data.get("private")),
                "description": (data.get("description") or "")[:500],
                "html_url": data.get("html_url"),
            }
        if capability == "github.repository.tree":
            ref = payload["ref"]
            data = self._request(token, "GET", encoded_repo + "/git/trees/" + urllib.parse.quote(ref, safe="") + "?recursive=1")
            entries = []
            for item in data.get("tree", [])[:150]:
                if item.get("type") != "blob":
                    continue
                path = item.get("path")
                try:
                    _validate_repository_file_path(path)
                except ValueError:
                    continue
                if len(path.encode("utf-8")) > 200:
                    continue
                entries.append({
                    "path": path, "size": item.get("size"),
                    "sha": item.get("sha"),
                })
            return {
                "verified": True, "repository": repository, "ref": ref,
                "entries": entries, "total_count": len(data.get("tree", [])),
                "truncated": bool(data.get("truncated")) or len(data.get("tree", [])) > 150,
            }
        if capability == "github.file.read":
            ref, path = payload["ref"], payload["path"]
            parts = _validate_repository_file_path(path)
            encoded_path = "/".join(urllib.parse.quote(part, safe="") for part in parts)
            data = self._request(
                token, "GET",
                encoded_repo + "/contents/" + encoded_path + "?ref=" + urllib.parse.quote(ref, safe=""),
            )
            if data.get("type") != "file" or data.get("encoding") != "base64":
                raise GitHubSecurityError("The selected GitHub path is not a supported regular text file.")
            size = data.get("size")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > 40_000:
                raise GitHubSecurityError("GitHub file reads are limited to 40 KB.")
            encoded = data.get("content")
            if not isinstance(encoded, str) or len(encoded) > 60_000:
                raise GitHubSecurityError("GitHub returned an oversized file.")
            try:
                raw = base64.b64decode(encoded, validate=False)
                content = raw.decode("utf-8")
            except (ValueError, UnicodeError) as exc:
                raise GitHubSecurityError("The selected GitHub file is not bounded UTF-8 text.") from exc
            if len(raw) != size or chr(0) in content or _contains_secret_material(content):
                raise GitHubSecurityError("The selected GitHub file failed its size, text or credential-content validation.")
            return {
                "verified": True, "repository": repository, "ref": ref,
                "path": path, "content": content, "size": size,
                "sha": data.get("sha"),
            }
        if capability == "github.checks.read":
            ref = payload.get("ref")
            if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", ref) or ".." in ref:
                raise ValueError("Provide a valid branch or commit reference.")
            data = self._request(token, "GET", encoded_repo + "/commits/" + urllib.parse.quote(ref, safe="") + "/check-runs?per_page=50")
            checks = [
                {"name": (item.get("name") or "")[:160], "status": item.get("status"),
                 "conclusion": item.get("conclusion"), "html_url": (item.get("html_url") or "")[:300]}
                for item in data.get("check_runs", [])[:50]
            ]
            return {"verified": True, "repository": repository, "ref": ref,
                    "total_count": data.get("total_count", len(checks)), "checks": checks}
        if capability == "github.branch.create":
            branch_name, base_ref = payload.get("branch"), payload.get("base_ref")
            if not isinstance(branch_name, str) or not _BRANCH.fullmatch(branch_name) or ".." in branch_name or "//" in branch_name:
                raise ValueError("New branches must use a safe sovereignos/<task-name> name.")
            if not isinstance(base_ref, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", base_ref) or ".." in base_ref:
                raise ValueError("Provide a valid base branch or commit reference.")
            base = self._request(token, "GET", encoded_repo + "/commits/" + urllib.parse.quote(base_ref, safe=""))
            created = self._request(token, "POST", encoded_repo + "/git/refs", {
                "ref": "refs/heads/" + branch_name, "sha": base.get("sha"),
            })
            verified = self._request(token, "GET", encoded_repo + "/git/ref/heads/" + urllib.parse.quote(branch_name, safe="/"))
            passed = verified.get("object", {}).get("sha") == created.get("object", {}).get("sha") == base.get("sha")
            if not passed:
                raise GitHubSecurityError("The new GitHub branch could not be verified.")
            return {"verified": True, "repository": repository, "branch": branch_name,
                    "base_ref": base_ref, "commit_sha": base.get("sha")}
        if capability == "github.commit.create":
            branch_name, message, files = payload.get("branch"), payload.get("message"), payload.get("files")
            if not isinstance(branch_name, str) or not _BRANCH.fullmatch(branch_name) or ".." in branch_name or "//" in branch_name:
                raise ValueError("Commits are restricted to sovereignos/* development branches.")
            if not isinstance(message, str) or not message.strip() or len(message) > 200:
                raise ValueError("Provide a commit message up to 200 characters.")
            if not isinstance(files, list) or not 1 <= len(files) <= 30:
                raise ValueError("A commit must contain between one and thirty text files.")
            repository_info = self._request(token, "GET", encoded_repo)
            if branch_name == repository_info.get("default_branch"):
                raise ValueError("Self-development commits cannot target the repository default branch.")
            branch = self._request(token, "GET", encoded_repo + "/git/ref/heads/" + urllib.parse.quote(branch_name, safe="/"))
            parent_sha = branch.get("object", {}).get("sha")
            parent = self._request(token, "GET", encoded_repo + "/git/commits/" + urllib.parse.quote(parent_sha, safe=""))
            tree_entries, seen, total = [], set(), 0
            forbidden_parts = {".github/workflows", ".github/actions", ".git", ".ssh", "secrets", "node_modules", ".venv"}
            for item in files:
                if not isinstance(item, dict) or set(item) != {"path", "content"}:
                    raise ValueError("Each commit file requires only path and text content.")
                path, content = item["path"], item["content"]
                if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path or "\x00" in path:
                    raise ValueError("Commit file paths must be relative repository paths.")
                parts = path.split("/")
                if any(part in {"", ".", ".."} for part in parts) or any("/".join(parts[:n]) in forbidden_parts for n in range(1, len(parts)+1)):
                    raise ValueError("This path is protected from automated self-development.")
                lower = path.casefold()
                if lower.endswith((".pem", ".key", ".p12", ".pfx", ".sqlite", ".db")) or lower in {".env", ".env.local", ".env.production"} or "secret" in lower:
                    raise ValueError("Credential, secret and database files cannot be committed by this integration.")
                if path in seen or not isinstance(content, str) or len(content.encode("utf-8")) > 100_000:
                    raise ValueError("Commit paths must be unique and each text file must be no larger than 100 KB.")
                seen.add(path); total += len(content.encode("utf-8"))
                if total > 512_000:
                    raise ValueError("The total self-development commit is limited to 512 KB.")
                blob = self._request(token, "POST", encoded_repo + "/git/blobs", {"content": content, "encoding": "utf-8"})
                tree_entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob.get("sha")})
            tree = self._request(token, "POST", encoded_repo + "/git/trees", {
                "base_tree": parent.get("tree", {}).get("sha"), "tree": tree_entries,
            })
            commit = self._request(token, "POST", encoded_repo + "/git/commits", {
                "message": message.strip(), "tree": tree.get("sha"), "parents": [parent_sha],
            })
            updated = self._request(token, "PATCH", encoded_repo + "/git/refs/heads/" + urllib.parse.quote(branch_name, safe="/"), {
                "sha": commit.get("sha"), "force": False,
            })
            verified = self._request(token, "GET", encoded_repo + "/git/ref/heads/" + urllib.parse.quote(branch_name, safe="/"))
            if verified.get("object", {}).get("sha") != commit.get("sha") or updated.get("object", {}).get("sha") != commit.get("sha"):
                raise GitHubSecurityError("The GitHub commit update could not be verified.")
            return {"verified": True, "repository": repository, "branch": branch_name,
                    "commit_sha": commit.get("sha"), "parent_sha": parent_sha,
                    "files": sorted(seen), "file_count": len(seen)}
        if capability == "github.pull_request.create":
            head, base, title = payload.get("head"), payload.get("base"), payload.get("title")
            body = payload.get("body", "")
            if not isinstance(head, str) or not _BRANCH.fullmatch(head) or ".." in head:
                raise ValueError("Pull requests must use a sovereignos/* development branch.")
            if not isinstance(base, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,180}", base) or ".." in base:
                raise ValueError("Provide a valid base branch.")
            if not isinstance(title, str) or not title.strip() or len(title) > 256 or not isinstance(body, str) or len(body) > 8000:
                raise ValueError("Pull request title or body exceeds the allowed limits.")
            created = self._request(token, "POST", encoded_repo + "/pulls", {
                "title": title.strip(), "head": head, "base": base,
                "body": body, "draft": True,
            })
            if not created.get("number") or created.get("draft") is not True:
                raise GitHubSecurityError("GitHub did not confirm creation of a draft pull request.")
            return {"verified": True, "repository": repository, "number": created["number"],
                    "url": created.get("html_url"), "draft": True,
                    "head": head, "base": base}
        raise ValueError("GitHub capability is not implemented by this adapter.")


class GitHubDeveloperAdapter(PluginAdapter):
    execution_targets = frozenset({"cloud"})

    def __init__(self, service: GitHubDeveloperService):
        self.service = service

    def health_check(self, workspace_id: str | None = None) -> dict:
        if not workspace_id:
            return {"available": False, "application": "GitHub", "reason": "Workspace context is required."}
        status = self.service.status(workspace_id)
        repositories = status.get("repositories") or []
        available = bool(
            status.get("connected") and status.get("vault_available")
            and status.get("plugin_installed") and repositories
        )
        return {
            "available": available,
            "application": "GitHub",
            "account": status.get("account"),
            "allowlisted_repository_count": len(repositories),
            "reason": "" if available else (
                "Connect GitHub and allowlist at least one repository in this workspace."
                if status.get("vault_available") else
                "The operating-system credential vault is unavailable."
            ),
        }

    def execute(self, context: PluginExecutionContext, payload) -> dict:
        if not isinstance(payload, Mapping):
            raise ValueError("GitHub action payload must be an object.")
        context.check_cancelled()
        return self.service.execute(context, dict(payload))


def register_builtin_github_developer_plugin(
    lifecycle: PluginLifecycleStore,
    runtime: PluginRuntime,
    service: GitHubDeveloperService | None = None,
) -> GitHubDeveloperService:
    """Register fixed trusted GitHub adapters and return the connection manager."""
    existing = lifecycle.get_registry_plugin(PLUGIN_ID)
    if existing is None:
        existing = lifecycle.register(
            plugin_id=PLUGIN_ID, name=PLUGIN_NAME, version=PLUGIN_VERSION,
            source_type="builtin", capabilities=_CAPABILITIES,
            manifest={"publisher": "SovereignOS", "trust": "first_party",
                      "execution": "workspace_allowlisted_reviewed_self_development"},
        )
    expected = {item["capability_id"]: item for item in _CAPABILITIES}
    actual = {item["capability_id"]: item for item in existing.get("capabilities", [])}
    if (
        existing.get("source_type") != "builtin"
        or existing.get("version") != PLUGIN_VERSION
        or set(actual) != set(expected)
        or any(actual[key].get("version") != expected[key]["version"]
               or actual[key].get("execution_target") != "cloud"
               or actual[key].get("risk_level") != expected[key]["risk_level"]
               for key in expected)
    ):
        raise GitHubSecurityError("The registered GitHub plugin metadata does not match its trusted adapter contract.")
    manager = service or GitHubDeveloperService(lifecycle)
    adapter = GitHubDeveloperAdapter(manager)
    for capability_id in expected:
        runtime.register_builtin(PLUGIN_ID, capability_id, adapter)
    return manager
