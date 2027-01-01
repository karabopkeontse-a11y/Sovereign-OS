"""Authenticated-encryption object vault for private heritage source material.

This is encrypted-at-rest storage only. It is not an identity provider, role
system, consent manager, audit system, backup solution, or complete security
boundary. Do not accept real contributions until those controls are integrated.
"""
from __future__ import annotations

import base64
import csv
import json
import os
import secrets
import stat
import subprocess
import uuid
from pathlib import Path
from typing import Union

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

_MAGIC = b"SOHLV1\x00"
_CONFIG_NAME = "vault.json"
_CHECK_NAME = ".vault-check"
_OBJECT_DIR = "objects"
_MIN_PASSWORD_LENGTH = 12
_MAX_SCRYPT_N = 2**18


class VaultError(Exception):
    """Base error for vault operations."""


class VaultAuthenticationError(VaultError):
    """Incorrect passphrase or invalid authenticated ciphertext."""


class EncryptedVault:
    """Immutable AES-256-GCM object storage with scrypt key derivation.

    The passphrase is never persisted. Each object gets a fresh 96-bit nonce.
    Object IDs are random UUIDs and are validated before path construction.
    """

    def __init__(self, root: Path, config: dict, key: bytes):
        self.root = root
        self.config = config
        self._aes = AESGCM(key)
        self._vault_id = uuid.UUID(config["vault_id"]).bytes
        self._objects = root / _OBJECT_DIR

    @classmethod
    def create(cls, root: Union[str, Path], passphrase: str) -> "EncryptedVault":
        root = Path(root).expanduser().resolve()
        if len(passphrase) < _MIN_PASSWORD_LENGTH:
            raise ValueError(f"Passphrase must contain at least {_MIN_PASSWORD_LENGTH} characters")
        if root.exists() and (not root.is_dir() or any(root.iterdir())):
            raise FileExistsError("Vault directory must be new or empty")
        root.mkdir(parents=True, exist_ok=True)
        objects = root / _OBJECT_DIR
        objects.mkdir(mode=0o700, exist_ok=True)
        cls._restrict_permissions(root)

        salt = secrets.token_bytes(16)
        config = {
            "format": 1,
            "vault_id": str(uuid.uuid4()),
            "kdf": "scrypt",
            "scrypt_n": 2**15,
            "scrypt_r": 8,
            "scrypt_p": 1,
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "cipher": "AES-256-GCM",
        }
        key = cls._derive_key(passphrase, salt, config)
        vault = cls(root, config, key)
        vault._write_new_file(root / _CONFIG_NAME, json.dumps(config, indent=2).encode("utf-8"))
        nonce = secrets.token_bytes(12)
        aad = _MAGIC + b"vault-check" + vault._vault_id
        ciphertext = vault._aes.encrypt(nonce, b"SOVEREIGN-HERITAGE-VAULT-OK", aad)
        vault._write_new_file(root / _CHECK_NAME, _MAGIC + nonce + ciphertext)
        cls._restrict_permissions(root)
        return vault

    @classmethod
    def open(cls, root: Union[str, Path], passphrase: str) -> "EncryptedVault":
        root = Path(root).expanduser().resolve()
        try:
            config_path = root / _CONFIG_NAME
            check_path = root / _CHECK_NAME
            if config_path.is_symlink() or check_path.is_symlink():
                raise VaultError("Vault control files must not be symbolic links")
            config = json.loads(config_path.read_text(encoding="utf-8"))
            if config.get("format") != 1 or config.get("kdf") != "scrypt" or config.get("cipher") != "AES-256-GCM":
                raise VaultError("Unsupported vault format or cryptographic configuration")
            salt = base64.b64decode(config["salt_b64"], validate=True)
            if len(salt) != 16:
                raise VaultError("Invalid vault salt")
            key = cls._derive_key(passphrase, salt, config)
            vault = cls(root, config, key)
            raw = check_path.read_bytes()
            if not raw.startswith(_MAGIC) or len(raw) < len(_MAGIC) + 12 + 16:
                raise VaultAuthenticationError("Vault verifier is missing or malformed")
            nonce = raw[len(_MAGIC):len(_MAGIC) + 12]
            aad = _MAGIC + b"vault-check" + vault._vault_id
            plain = vault._aes.decrypt(nonce, raw[len(_MAGIC) + 12:], aad)
            if plain != b"SOVEREIGN-HERITAGE-VAULT-OK":
                raise VaultAuthenticationError("Vault verifier did not match")
            if not vault._objects.is_dir() or vault._objects.is_symlink():
                raise VaultError("Vault object directory is missing or unsafe")
            return vault
        except InvalidTag as exc:
            raise VaultAuthenticationError("Incorrect passphrase or damaged vault") from exc
        except VaultError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise VaultError(f"Unable to open vault: {exc}") from exc

    @staticmethod
    def _derive_key(passphrase: str, salt: bytes, config: dict) -> bytes:
        n = int(config.get("scrypt_n", 2**15))
        r = int(config.get("scrypt_r", 8))
        p = int(config.get("scrypt_p", 1))
        if n < 2**15 or n > _MAX_SCRYPT_N or n & (n - 1) or not 1 <= r <= 16 or not 1 <= p <= 4:
            raise VaultError("Unsafe or unsupported scrypt parameters")
        return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode("utf-8"))

    @staticmethod
    def _restrict_permissions(path: Path) -> None:
        """Restrict the vault tree; fail closed if platform ACL setup fails."""
        if os.name == "posix":
            os.chmod(path, stat.S_IRWXU)
            for child in path.iterdir():
                if child.is_dir():
                    os.chmod(child, stat.S_IRWXU)
                else:
                    os.chmod(child, stat.S_IRUSR | stat.S_IWUSR)
            return
        if os.name == "nt":
            # Use the account SID rather than a localized/display account name;
            # icacls accepts SID principals and avoids ambiguous name resolution.
            who = subprocess.run(
                ["whoami", "/user", "/fo", "csv", "/nh"],
                check=True, capture_output=True, text=True, timeout=10,
            )
            try:
                identity = next(csv.reader([who.stdout.strip()]))
                sid = identity[1].strip()
            except (StopIteration, IndexError, csv.Error) as exc:
                raise VaultError("Unable to identify the current Windows account SID") from exc
            if not sid.startswith("S-1-"):
                raise VaultError("Windows account SID was not returned by whoami")
            # Apply explicit ACLs to each existing node. icacls /T combined
            # with directory inheritance flags can leave files with an ACE
            # that is not usable as an explicit file permission on Windows.
            # Directories receive inheritable rights; files receive plain F.
            # This also makes already-created files readable by the current
            # account, while future objects inherit from the protected folder.
            nodes = [path]
            for current, dirnames, filenames in os.walk(path, topdown=True, followlinks=False):
                current_path = Path(current)
                safe_dirs = []
                for name in dirnames:
                    child = current_path / name
                    info = child.lstat()
                    if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
                        raise VaultError("Vault tree contains an unsafe reparse-point directory")
                    safe_dirs.append(name)
                    nodes.append(child)
                dirnames[:] = safe_dirs
                for name in filenames:
                    child = current_path / name
                    info = child.lstat()
                    if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & 0x400):
                        raise VaultError("Vault tree contains an unsafe reparse-point file")
                    nodes.append(child)

            for target in nodes:
                is_directory = target.is_dir()
                inheritance = "(OI)(CI)" if is_directory else ""
                grants = [
                    f"*{sid}:{inheritance}F",
                    f"*S-1-5-18:{inheritance}F",
                    f"*S-1-5-32-544:{inheritance}F",
                ]
                command = ["icacls", str(target), "/inheritance:r", "/grant:r", *grants]
                result = subprocess.run(command, capture_output=True, text=True, timeout=30)
                if result.returncode != 0:
                    detail = (result.stderr or result.stdout).strip()
                    raise VaultError(
                        "Could not apply restrictive Windows ACLs to the vault"
                        + (f": {detail[:300]}" if detail else "")
                    )
            return
        raise VaultError("Unsupported OS: cannot establish private vault permissions")

    @staticmethod
    def _write_new_file(path: Path, data: bytes) -> None:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _validate_id(record_id: str) -> str:
        try:
            return str(uuid.UUID(record_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("record_id must be a UUID") from exc

    def put_bytes(self, data: bytes, record_id: str | None = None) -> str:
        """Store bytes as a new immutable encrypted object; never overwrite."""
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        record_id = self._validate_id(record_id or str(uuid.uuid4()))
        nonce = secrets.token_bytes(12)
        aad = _MAGIC + self._vault_id + uuid.UUID(record_id).bytes
        ciphertext = self._aes.encrypt(nonce, data, aad)
        target = self._objects / f"{record_id}.obj"
        self._write_new_file(target, _MAGIC + nonce + ciphertext)
        if os.name == "posix":
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
        return record_id

    def get_bytes(self, record_id: str) -> bytes:
        """Decrypt and authenticate one object in memory."""
        record_id = self._validate_id(record_id)
        path = self._objects / f"{record_id}.obj"
        if path.is_symlink():
            raise VaultError("Vault objects must not be symbolic links")
        raw = path.read_bytes()
        if not raw.startswith(_MAGIC) or len(raw) < len(_MAGIC) + 12 + 16:
            raise VaultAuthenticationError("Encrypted object is malformed")
        nonce = raw[len(_MAGIC):len(_MAGIC) + 12]
        aad = _MAGIC + self._vault_id + uuid.UUID(record_id).bytes
        try:
            return self._aes.decrypt(nonce, raw[len(_MAGIC) + 12:], aad)
        except InvalidTag as exc:
            raise VaultAuthenticationError("Object authentication failed; data may be damaged or altered") from exc

    def put_json(self, value: dict, record_id: str | None = None) -> str:
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return self.put_bytes(payload, record_id)

    def get_json(self, record_id: str) -> dict:
        value = json.loads(self.get_bytes(record_id).decode("utf-8"))
        if not isinstance(value, dict):
            raise VaultError("Encrypted JSON record must contain an object")
        return value

    def list_ids(self) -> list[str]:
        """List opaque IDs only; titles and contributor data are not exposed."""
        return sorted(path.stem for path in self._objects.glob("*.obj") if path.is_file() and not path.is_symlink())

    def verify(self) -> dict:
        """Authenticate all stored objects without exporting plaintext."""
        ids = self.list_ids()
        for record_id in ids:
            self.get_bytes(record_id)
        return {"ok": True, "objects_verified": len(ids)}
