import secrets
import tempfile
import unittest
from pathlib import Path

from scripts.account_migration import export_account_bundle, verify_account_bundle
from services.account_bootstrap import (
    bootstrap_account_bundle,
    bootstrap_account_status,
    decrypt_bundle,
    encrypt_bundle,
)
from test_account_migration import _create_runtime, _insert_account, _insert_work


class AccountBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        source = self.root / "source"
        source_db, source_works = _create_runtime(source)
        self.user_id = "a" * 32
        _insert_account(source_db, self.user_id, "bootstrap@example.com", "bootstrap-hash")
        _insert_work(source_db, source_works, self.user_id, "1" * 32, "2" * 32, "迁移作品")
        self.bundle = self.root / "account.zip"
        export_account_bundle(source, "bootstrap@example.com", self.bundle)
        self.key = secrets.token_hex(32)
        self.encrypted = self.root / "account_bundle.smenc"

    def tearDown(self):
        self.temporary.cleanup()

    def test_encrypt_roundtrip_hides_content_and_rejects_wrong_key(self):
        encrypt_bundle(self.bundle, self.encrypted, self.key)
        ciphertext = self.encrypted.read_bytes()
        self.assertNotIn(b"bootstrap@example.com", ciphertext)
        self.assertEqual(decrypt_bundle(self.encrypted, self.key), self.bundle.read_bytes())
        with self.assertRaises(ValueError):
            decrypt_bundle(self.encrypted, secrets.token_hex(32))

    def test_startup_imports_once_and_preserves_other_accounts(self):
        encrypt_bundle(self.bundle, self.encrypted, self.key)
        target = self.root / "target"
        target_db, target_works = _create_runtime(target)
        _insert_account(target_db, "c" * 32, "other@example.com", "other-hash")
        _insert_work(target_db, target_works, "c" * 32, "7" * 32, "8" * 32, "其他用户作品")

        first = bootstrap_account_bundle(
            bundle_path=self.encrypted,
            runtime_dir=target,
            key=self.key,
        )
        self.assertEqual(first["status"], "imported")
        self.assertEqual(first["works"], 1)
        self.assertEqual(first["filesChecked"], 2)
        verification = verify_account_bundle(target, "bootstrap@example.com", self.bundle)
        self.assertTrue(verification["ok"], verification["errors"])
        self.assertEqual(verify_account_bundle(target, "other@example.com")["works"], 1)
        status = bootstrap_account_status(target)
        self.assertTrue(status["imported"])

        second = bootstrap_account_bundle(
            bundle_path=self.encrypted,
            runtime_dir=target,
            key=self.key,
        )
        self.assertEqual(second["status"], "already_imported")
        self.assertEqual(second["works"], 1)

    def test_missing_key_skips_without_touching_target(self):
        encrypt_bundle(self.bundle, self.encrypted, self.key)
        target = self.root / "untouched"
        result = bootstrap_account_bundle(
            bundle_path=self.encrypted,
            runtime_dir=target,
            key="",
        )
        self.assertEqual(result, {"status": "skipped", "reason": "key_missing"})
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
