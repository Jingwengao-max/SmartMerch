import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from db import SCHEMA
from scripts.account_migration import (
    MigrationError,
    export_account_bundle,
    import_account_bundle,
    verify_account_bundle,
)


def _create_runtime(runtime: Path) -> tuple[Path, Path]:
    data = runtime / "data"
    works = runtime / "works"
    data.mkdir(parents=True)
    works.mkdir(parents=True)
    db_path = data / "app.db"
    connection = sqlite3.connect(db_path)
    connection.executescript(SCHEMA)
    connection.commit()
    connection.close()
    return db_path, works


def _insert_account(db_path: Path, user_id: str, email: str, password_hash: str = "local-hash"):
    connection = sqlite3.connect(db_path)
    connection.execute(
        "INSERT INTO users (id, email, name, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, email, email.split("@")[0], password_hash, "2026-12-18T00:00:00+00:00"),
    )
    connection.commit()
    connection.close()


def _insert_work(db_path: Path, works: Path, user_id: str, work_id: str, version: str, title: str):
    version_dir = works / work_id / version
    version_dir.mkdir(parents=True)
    (version_dir / "preview.jpg").write_bytes(f"preview-{title}".encode())
    (version_dir / "asset_0.png").write_bytes(f"asset-{title}".encode())
    document = {
        "canvas": {"width": 300, "height": 400},
        "elements": [{
            "id": "product",
            "type": "image",
            "src": f"/works-static/{work_id}/{version}/asset_0.png",
        }],
    }
    preview_url = f"/works-static/{work_id}/{version}/preview.jpg"
    connection = sqlite3.connect(db_path)
    connection.execute(
        "INSERT INTO works (id, user_id, title, meta_json, document_json, preview_url, "
        "asset_version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            work_id,
            user_id,
            title,
            json.dumps({"copy": {"title": title}}, ensure_ascii=False),
            json.dumps(document, ensure_ascii=False),
            preview_url,
            version,
            "2026-12-18T00:00:00+00:00",
            "2026-12-18T00:01:00+00:00",
        ),
    )
    connection.commit()
    connection.close()


class AccountMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        source_db, source_works = _create_runtime(self.source)
        self.user_id = "a" * 32
        self.other_user_id = "b" * 32
        _insert_account(source_db, self.user_id, "owner@example.com", "owner-hash")
        _insert_account(source_db, self.other_user_id, "other@example.com", "other-hash")
        _insert_work(source_db, source_works, self.user_id, "1" * 32, "2" * 32, "作品一")
        _insert_work(source_db, source_works, self.user_id, "3" * 32, "4" * 32, "作品二")
        _insert_work(source_db, source_works, self.other_user_id, "5" * 32, "6" * 32, "别人的作品")
        self.bundle = self.root / "owner-bundle.zip"

    def tearDown(self):
        self.temporary.cleanup()

    def test_export_contains_only_selected_account_and_current_work_files(self):
        result = export_account_bundle(self.source, "owner@example.com", self.bundle)
        self.assertEqual(result["works"], 2)
        self.assertEqual(result["files"], 4)
        self.assertTrue(self.bundle.is_file())
        with zipfile.ZipFile(self.bundle) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["account"]["password_hash"], "owner-hash")
            self.assertNotIn("plaintext", json.dumps(manifest).lower())
            self.assertEqual(
                {work["id"] for work in manifest["works"]},
                {"1" * 32, "3" * 32},
            )
            self.assertEqual(
                {name for name in archive.namelist() if name.startswith("works/")},
                {
                    f"works/{'1' * 32}/{'2' * 32}/preview.jpg",
                    f"works/{'1' * 32}/{'2' * 32}/asset_0.png",
                    f"works/{'3' * 32}/{'4' * 32}/preview.jpg",
                    f"works/{'3' * 32}/{'4' * 32}/asset_0.png",
                },
            )

    def test_import_preserves_other_accounts_and_is_idempotent(self):
        export_account_bundle(self.source, "owner@example.com", self.bundle)
        target = self.root / "target"
        target_db, target_works = _create_runtime(target)
        _insert_account(target_db, "c" * 32, "teammate@example.com", "teammate-hash")
        _insert_work(target_db, target_works, "c" * 32, "7" * 32, "8" * 32, "队友作品")

        summary = import_account_bundle(target, self.bundle)
        self.assertEqual(summary["account"], "insert")
        self.assertEqual(summary["worksToInsert"], 2)
        self.assertEqual(summary["filesToCopy"], 4)
        self.assertTrue(Path(summary["backup"]).is_file())
        verified = verify_account_bundle(target, "owner@example.com", self.bundle)
        self.assertTrue(verified["ok"], verified["errors"])
        self.assertEqual(verified["works"], 2)
        self.assertEqual(verified["bundleFilesChecked"], 4)

        connection = sqlite3.connect(target_db)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], 2)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM works").fetchone()[0], 3)
        teammate = connection.execute(
            "SELECT title, user_id FROM works WHERE id = ?", ("7" * 32,)
        ).fetchone()
        self.assertEqual(teammate, ("队友作品", "c" * 32))
        connection.close()
        self.assertEqual(
            (target_works / ("1" * 32) / ("2" * 32) / "asset_0.png").read_bytes(),
            "asset-作品一".encode(),
        )

        again = import_account_bundle(target, self.bundle)
        self.assertEqual(again["account"], "identical")
        self.assertEqual(again["worksAlreadyIdentical"], 2)
        self.assertEqual(again["filesToCopy"], 0)

    def test_import_maps_same_email_to_existing_deployment_account(self):
        export_account_bundle(self.source, "owner@example.com", self.bundle)
        target = self.root / "target"
        target_db, _ = _create_runtime(target)
        remote_user_id = "d" * 32
        _insert_account(target_db, remote_user_id, "owner@example.com", "old-remote-hash")
        summary = import_account_bundle(target, self.bundle)
        self.assertEqual(summary["account"], "update")
        verified = verify_account_bundle(target, "owner@example.com", self.bundle)
        self.assertTrue(verified["ok"], verified["errors"])
        connection = sqlite3.connect(target_db)
        row = connection.execute(
            "SELECT id, password_hash FROM users WHERE email = ?", ("owner@example.com",)
        ).fetchone()
        evidence = connection.execute(
            "SELECT DISTINCT user_id FROM works"
        ).fetchall()
        connection.close()
        self.assertEqual(row, (remote_user_id, "owner-hash"))
        self.assertEqual(evidence, [(remote_user_id,)])

    def test_import_refuses_to_overwrite_same_work_id_with_different_content(self):
        export_account_bundle(self.source, "owner@example.com", self.bundle)
        target = self.root / "target"
        target_db, target_works = _create_runtime(target)
        _insert_work(target_db, target_works, self.user_id, "1" * 32, "9" * 32, "远程改动")
        _insert_account(target_db, self.user_id, "owner@example.com", "remote-hash")
        with self.assertRaises(MigrationError):
            import_account_bundle(target, self.bundle)
        connection = sqlite3.connect(target_db)
        works_count = connection.execute("SELECT COUNT(*) FROM works").fetchone()[0]
        password_hash = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?", (self.user_id,)
        ).fetchone()[0]
        connection.close()
        self.assertEqual(works_count, 1)
        self.assertEqual(password_hash, "remote-hash")


if __name__ == "__main__":
    unittest.main()
