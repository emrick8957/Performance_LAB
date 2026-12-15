"""Synthetic release bundles, concurrent writers and independent restore."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "deploy"), str(ROOT / "qa")]
import release_recovery as release
import test_ops_store
from operations import backup
from operations.store import Problem


class ReleaseRecoveryTests(unittest.TestCase):
    def setUp(self):
        fixture = test_ops_store.StoreTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.publish(fixture.candidate())
        # The release switch records canonical paths. TEMP may contain a Windows
        # short name, which would make this fixture look like an unrelated job.
        root = fixture.root.resolve()
        self.ops = fixture.store.root
        self.live = self.ops / "ops.sqlite"
        self.lab = root / "workspace.sqlite"
        with closing(sqlite3.connect(self.lab)) as db:
            db.execute("CREATE TABLE data(value)")
        self.old = root / "old"
        self.old.mkdir()
        self.prior = self.old / "lab-ops-recovery"
        backup.backup(self.lab, self.ops, self.prior)
        (self.old / "workspace.sqlite").touch()
        self.job = root / "new"
        self.job.mkdir()
        self.target = self.job / "lab-ops-recovery"
        (self.job / "previous-run.json").write_text(json.dumps(
            {"Backup": str(self.old / "workspace.sqlite")}), encoding="utf8")
        for folder in ("previous-app", "candidate-app"):
            for name in release.DISPLAY | {"operations/backup.py", "deploy/start_shared.ps1"}:
                f = self.job / folder / name
                f.parent.mkdir(exist_ok=True, parents=True)
                f.write_text(folder if name in release.DISPLAY else "same", encoding="utf8")

    def create(self):
        return release.create(self.lab, self.ops, self.job)

    def full(self):
        result = self.create()
        self.assertEqual(result["mode"], "full")
        self.assertFalse((self.target / "ops.sqlite").samefile(self.prior / "ops.sqlite"))
        backup.verify(self.target)
        return result

    def test_reuse_fresh_lab_and_independent_restore(self):
        with closing(sqlite3.connect(self.lab)) as db, db:
            db.execute("INSERT INTO data VALUES(42)")
        result = self.create()
        self.assertEqual(result["mode"], "reuse-ops")
        self.assertEqual(result["space"]["restore"] - result["space"]["additional"],
                         self.live.stat().st_size)
        linked = self.target / "ops.sqlite"
        self.assertTrue(linked.samefile(self.prior / "ops.sqlite"))
        self.assertFalse(linked.samefile(self.live))
        self.assertEqual(backup.verify(self.target)["files"]["ops.sqlite"],
                         backup.verify(self.prior)["files"]["ops.sqlite"])
        # Removing the older name must not break this release's restore.
        (self.prior / "ops.sqlite").unlink()
        backup.verify(self.target)
        restored = self.job / "restore"
        self.assertEqual(backup.restore(self.target, restored)["access"], "reset")
        self.assertFalse((restored / "ops/ops.sqlite").samefile(linked))
        with closing(backup.connect(restored / "lab.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT * FROM data").fetchall(), [(42,)])
        with closing(backup.connect(restored / "ops/ops.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM grants").fetchone()[0], 0)
        backup.verify(self.target)

    def test_backend_change(self):
        (self.job / "candidate-app/deploy/start_shared.ps1").write_text("new", encoding="utf8")
        self.assertEqual(self.full()["reason"], "non-display release")

    def test_added_file_is_not_display_only(self):
        (self.job / "candidate-app/new.py").touch()
        self.assertEqual(self.full()["reason"], "non-display release")

    def test_previous_outside_deployment_root(self):
        (self.job / "previous-run.json").write_text(json.dumps(
            {"Backup": str(self.lab)}), encoding="utf8")
        self.full()

    def test_missing_previous_record(self):
        (self.job / "previous-run.json").unlink()
        self.full()

    def test_unchanged_size_but_new_payload(self):
        size = self.live.stat().st_size
        with closing(sqlite3.connect(self.live)) as db, db:
            db.execute("UPDATE active SET acl_rev=17")
        self.assertEqual(size, self.live.stat().st_size)
        self.full()
        with closing(backup.connect(self.target / "ops.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT acl_rev FROM active").fetchone()[0], 17)

    def test_wal(self):
        with closing(sqlite3.connect(self.live)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("UPDATE active SET acl_rev=123")
            db.commit()
            self.full()
        with closing(backup.connect(self.target / "ops.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT acl_rev FROM active").fetchone()[0], 123)

    def test_previous_file_damaged(self):
        with (self.prior / "ops.sqlite").open("r+b") as f:
            f.write(b"bad")
        self.full()

    def test_previous_is_live(self):
        saved = self.prior / "ops.sqlite"
        saved.unlink()
        os.link(self.live, saved)
        self.full()

    def test_links_unavailable(self):
        with patch.object(os, "link", side_effect=OSError("not supported")):
            self.assertIn("hard links", self.full()["reason"])

    def test_space_rechecked_when_link_fails(self):
        small = type("Disk", (), {"free": self.lab.stat().st_size + 4096})
        with patch.object(release.shutil, "disk_usage", return_value=small), \
                patch.object(os, "link", side_effect=OSError("not supported")):
            with self.assertRaisesRegex(OSError, "Insufficient space"):
                self.create()
        self.assertFalse(self.target.exists())

    def test_immutable_digest_checked_again_before_publishing(self):
        link = os.link

        def damaged(*args):
            link(*args)
            with (self.prior / "ops.sqlite").open("r+b") as f:
                f.write(b"damaged")

        with patch.object(os, "link", side_effect=damaged):
            with self.assertRaises(Problem):
                self.create()
        self.assertFalse(self.target.exists())

    def test_late_commit_falls_back(self):
        link = os.link

        def concurrent(*args):
            with closing(sqlite3.connect(self.live)) as db, db:
                db.execute("UPDATE active SET acl_rev=35")
            link(*args)

        with patch.object(os, "link", side_effect=concurrent):
            self.assertIn("changed before", self.full()["reason"])
        with closing(backup.connect(self.target / "ops.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT acl_rev FROM active").fetchone()[0], 35)

    def test_missing_space_aborts_before_backup(self):
        empty = type("Disk", (), {"free": 0})
        with patch.object(release.shutil, "disk_usage", return_value=empty):
            with self.assertRaisesRegex(OSError, "Insufficient space"):
                self.create()
        self.assertFalse(self.target.exists())
        backup.verify(self.prior)

    def test_corrupt_current_object_rejected(self):
        next((self.ops / "objects").iterdir()).write_bytes(b"changed")
        with self.assertRaises(Problem):
            self.create()
        self.assertFalse(self.target.exists())
        backup.verify(self.prior)


if __name__ == "__main__":
    unittest.main(verbosity=2)
