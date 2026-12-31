import tempfile
import unittest
import uuid
from pathlib import Path

from heritage_library.vault import EncryptedVault, VaultAuthenticationError

PASSPHRASE = "correct horse battery staple 2027"


class HeritageVaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_bytes_and_json(self):
        vault = EncryptedVault.create(self.root / "vault", PASSPHRASE)
        source_id = vault.put_bytes("Setswana oral recollection".encode())
        meta_id = vault.put_json({"language": "Setswana", "status": "private"})
        reopened = EncryptedVault.open(self.root / "vault", PASSPHRASE)
        self.assertEqual(reopened.get_bytes(source_id), b"Setswana oral recollection")
        self.assertEqual(reopened.get_json(meta_id), {"language": "Setswana", "status": "private"})
        self.assertEqual(reopened.verify(), {"ok": True, "objects_verified": 2})

    def test_wrong_passphrase_fails_closed(self):
        EncryptedVault.create(self.root / "vault", PASSPHRASE)
        with self.assertRaises(VaultAuthenticationError):
            EncryptedVault.open(self.root / "vault", "wrong passphrase 2027")

    def test_objects_are_immutable(self):
        vault = EncryptedVault.create(self.root / "vault", PASSPHRASE)
        record_id = str(uuid.uuid4())
        vault.put_bytes(b"original", record_id)
        with self.assertRaises(FileExistsError):
            vault.put_bytes(b"replacement", record_id)
        self.assertEqual(vault.get_bytes(record_id), b"original")

    def test_tampering_is_detected(self):
        root = self.root / "vault"
        vault = EncryptedVault.create(root, PASSPHRASE)
        record_id = vault.put_bytes(b"source")
        path = root / "objects" / f"{record_id}.obj"
        raw = bytearray(path.read_bytes())
        raw[-1] ^= 1
        path.write_bytes(raw)
        with self.assertRaises(VaultAuthenticationError):
            vault.get_bytes(record_id)

    def test_invalid_id_cannot_be_used_as_a_path(self):
        vault = EncryptedVault.create(self.root / "vault", PASSPHRASE)
        with self.assertRaises(ValueError):
            vault.get_bytes("../../outside")

    def test_weak_passphrase_rejected(self):
        with self.assertRaises(ValueError):
            EncryptedVault.create(self.root / "vault", "short")

    def test_nonempty_directory_rejected(self):
        root = self.root / "vault"
        root.mkdir()
        sentinel = root / "keep.txt"
        sentinel.write_text("do not overwrite", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            EncryptedVault.create(root, PASSPHRASE)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "do not overwrite")


if __name__ == "__main__":
    unittest.main()
