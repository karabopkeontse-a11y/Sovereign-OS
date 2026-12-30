import uuid

import pytest

from heritage_library.vault import EncryptedVault, VaultAuthenticationError

PASSPHRASE = "correct horse battery staple 2027"


def test_round_trip_bytes_and_json(tmp_path):
    vault = EncryptedVault.create(tmp_path / "vault", PASSPHRASE)
    source_id = vault.put_bytes("Setswana oral recollection".encode())
    meta_id = vault.put_json({"language": "Setswana", "status": "private"})
    reopened = EncryptedVault.open(tmp_path / "vault", PASSPHRASE)
    assert reopened.get_bytes(source_id) == b"Setswana oral recollection"
    assert reopened.get_json(meta_id) == {"language": "Setswana", "status": "private"}
    assert reopened.verify() == {"ok": True, "objects_verified": 2}


def test_wrong_passphrase_fails_closed(tmp_path):
    EncryptedVault.create(tmp_path / "vault", PASSPHRASE)
    with pytest.raises(VaultAuthenticationError):
        EncryptedVault.open(tmp_path / "vault", "wrong passphrase 2027")


def test_objects_are_immutable(tmp_path):
    vault = EncryptedVault.create(tmp_path / "vault", PASSPHRASE)
    record_id = str(uuid.uuid4())
    vault.put_bytes(b"original", record_id)
    with pytest.raises(FileExistsError):
        vault.put_bytes(b"replacement", record_id)
    assert vault.get_bytes(record_id) == b"original"


def test_tampering_is_detected(tmp_path):
    root = tmp_path / "vault"
    vault = EncryptedVault.create(root, PASSPHRASE)
    record_id = vault.put_bytes(b"source")
    path = root / "objects" / f"{record_id}.obj"
    raw = bytearray(path.read_bytes())
    raw[-1] ^= 1
    path.write_bytes(raw)
    with pytest.raises(VaultAuthenticationError):
        vault.get_bytes(record_id)


def test_invalid_id_cannot_be_used_as_a_path(tmp_path):
    vault = EncryptedVault.create(tmp_path / "vault", PASSPHRASE)
    with pytest.raises(ValueError):
        vault.get_bytes("../../outside")


def test_weak_passphrase_rejected(tmp_path):
    with pytest.raises(ValueError):
        EncryptedVault.create(tmp_path / "vault", "short")


def test_nonempty_directory_rejected(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    (root / "keep.txt").write_text("do not overwrite")
    with pytest.raises(FileExistsError):
        EncryptedVault.create(root, PASSPHRASE)
