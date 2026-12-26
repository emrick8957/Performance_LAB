"""Final combined-version archive and offline recovery. No old service required."""
from contextlib import closing
import hashlib
import io
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import release_recovery as archive
import release_pipeline as pipeline


def legacy_fixture(root):
    """Only the schema and bytes needed to prove preservation and revocation."""
    objects = root / "objects"
    objects.mkdir(parents=True)
    content = b"private fixture"
    key = hashlib.sha256(content).hexdigest()
    (objects / key).write_bytes(content)
    with closing(sqlite3.connect(root / "ops.sqlite")) as db, db:
        db.executescript("""
            CREATE TABLE objects(hash TEXT PRIMARY KEY, size INTEGER);
            CREATE TABLE grants(role TEXT);
            CREATE TABLE audit(action TEXT, subject TEXT);
            CREATE TABLE active(acl_rev INTEGER);
            INSERT INTO active VALUES (8);
            INSERT INTO grants VALUES ('guest');
            CREATE TABLE reports(confirmed INTEGER, body TEXT);
            INSERT INTO reports VALUES (1, 'retained');
        """)
        db.execute("INSERT INTO objects VALUES (?,?)", (key, len(content)))
    return objects / key


class TeamReleaseTests(unittest.TestCase):
    @patch.object(pipeline, "run_command")
    def test_version_checks_match_both_consoles(self, run):
        tree = Path(__file__).resolve().parents[1]
        env = {"LAB_QA_NODE": "node"}
        for browser in (False, True):
            run.reset_mock()
            pipeline.run_version_checks(sys.executable, tree, env, io.BytesIO(), browser=browser)
            expected = pipeline.VERSION_JS + pipeline.VERSION_UNIT + (pipeline.SCENE_TESTS if browser else ())
            self.assertEqual([cmd.args[0][-1].name for cmd in run.call_args_list], list(expected))
        run.side_effect = pipeline.ReleaseError("failed")
        with self.assertRaises(pipeline.ReleaseError):
            pipeline.run_version_checks(sys.executable, tree, env, io.BytesIO(), browser=True)

    @patch.object(pipeline, "run_command")
    def test_staged_groups_match_full_suite(self, run):
        log = io.BytesIO()
        tree = Path(__file__).resolve().parents[1]
        pipeline.run_team_tests(sys.executable, tree, {}, log)
        separate = run.call_args_list[:]
        self.assertEqual(len(separate), 7)
        run.reset_mock()
        for group in ("gateway", "work"):
            pipeline.run_team_tests(sys.executable, tree, {}, log, group=group)
        self.assertEqual(run.call_args_list, separate)
        self.assertEqual(log.getvalue().count(b"TEAM_CHECK_OK"), 14)

    @patch.object(pipeline, "run_command", side_effect=pipeline.ReleaseError("failed"))
    def test_team_failure_stops_acceptance(self, run):
        log = io.BytesIO()
        with self.assertRaises(pipeline.ReleaseError):
            pipeline.run_team_tests(sys.executable, Path("."), {}, log, group="gateway")
        self.assertEqual(run.call_count, 1)
        self.assertNotIn(b"TEAM_CHECK_OK", log.getvalue())


class PipelineCleanupTests(unittest.TestCase):
    @patch.object(pipeline, "TemporaryDirectory")
    @patch.object(pipeline.time, "sleep")
    def test_cleanup_error_keeps_original_failure(self, sleep, temporary):
        log = io.BytesIO()
        temporary.return_value.cleanup.side_effect = PermissionError("driver busy")
        with self.assertRaisesRegex(pipeline.ReleaseError, "original"):
            with pipeline.pipeline_directory(log):
                raise pipeline.ReleaseError("original")
        self.assertIn(b"driver busy", log.getvalue())
        with self.assertRaises(PermissionError):
            with pipeline.pipeline_directory(log):
                pass

    @patch.object(pipeline, "TemporaryDirectory")
    @patch.object(pipeline.time, "sleep")
    def test_retry_only_cleanup(self, sleep, temporary):
        cleanup = temporary.return_value.cleanup
        cleanup.side_effect = [PermissionError("driver busy"), None]
        with patch.object(pipeline.os, "name", "nt"):
            with pipeline.pipeline_directory(io.BytesIO()):
                self.assertFalse(cleanup.called)
        self.assertEqual(cleanup.call_count, 2)


class RetirementArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lab = self.root / "workspace.sqlite"
        self.ops = self.root / "legacy"
        self.target = self.root / "archive"
        self.obj = legacy_fixture(self.ops)
        with closing(sqlite3.connect(self.lab)) as db, db:
            db.execute("CREATE TABLE runs(id TEXT)")
            db.execute("INSERT INTO runs VALUES ('kept')")

    def create(self):
        return archive.backup(self.lab, self.ops, self.target)

    def test_offline_restore_keeps_originals_reports_and_resets_access(self):
        original = [archive.file_hash(p) for p in (self.lab, self.ops / "ops.sqlite", self.obj)]
        self.create()
        dest = self.root / "isolated"
        archive.restore(self.target, dest)
        with closing(archive.connect(dest / "lab.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT * FROM runs").fetchall(), [("kept",)])
        with closing(archive.connect(dest / "ops/ops.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT * FROM reports").fetchall(), [(1, "retained")])
            self.assertEqual(db.execute("SELECT * FROM grants").fetchall(), [])
            self.assertEqual(db.execute("SELECT acl_rev FROM active").fetchone(), (9,))
        self.assertEqual((dest / "ops/objects" / self.obj.name).read_bytes(), self.obj.read_bytes())
        self.assertEqual(original, [archive.file_hash(p) for p in (self.lab, self.ops / "ops.sqlite", self.obj)])
        archive.verify(self.target)
        with self.assertRaises(ValueError):
            archive.restore(self.target, dest)
        with self.assertRaises(ValueError):
            self.create()

    def test_wal_and_independent_copy(self):
        with closing(archive.connect(self.lab, "rw")) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("INSERT INTO runs VALUES ('committed')")
            db.commit()
            self.create()
        with closing(archive.connect(self.target / "lab.sqlite", "ro")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], 2)
        self.assertFalse((self.target / "ops.sqlite").samefile(self.ops / "ops.sqlite"))
        self.assertFalse((self.target / "objects" / self.obj.name).samefile(self.obj))

    def test_no_partial_archive(self):
        self.obj.write_bytes(b"corruption")
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse(self.target.exists())

    def test_damaged_backup_fails_closed(self):
        self.create()
        (self.target / "objects" / self.obj.name).write_bytes(b"changed")
        dest = self.root / "recovery"
        with self.assertRaises(ValueError):
            archive.restore(self.target, dest)
        self.assertFalse(dest.exists())

    def test_space_and_database_overlap(self):
        with patch.object(archive.shutil, "disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaises(OSError):
                self.create()
        with self.assertRaises(ValueError):
            archive.backup(self.ops / "ops.sqlite", self.ops, self.target)
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
