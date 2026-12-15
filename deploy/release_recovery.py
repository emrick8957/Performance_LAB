"""Build a complete schema-1 release bundle. Only immutable OPS backups may share storage."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    # The portable interpreter also searches the live app. Use the staged implementation.
    sys.path.insert(0, sys.argv[1])
from operations import backup as recovery


PAGES = {"dist/" + name + ".html" for name in
         ("index", "admin", "analysis", "analysis-guest", "operations-admin")}
DISPLAY = PAGES | {"build-support/nav-shell.json"}


def display_only(previous, candidate):
    def files(root):
        return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}

    paths = files(previous)
    return (paths == files(candidate) and DISPLAY <= paths and "operations/backup.py" in paths
            and all(recovery.file_hash(previous / p) == recovery.file_hash(candidate / p)
                    for p in paths - DISPLAY))


def previous_bundle(job):
    record = job / "previous-run.json"
    if not record.is_file():
        return None
    run = json.loads(record.read_text(encoding="utf-8-sig"))
    path = Path(run.get("Backup") or "")
    if (not path.is_absolute() or path.name != "workspace.sqlite" or not path.is_file()
            or path.parent.parent != job.parent or path.parent == job or path.resolve() != path):
        return None
    bundle = path.parent / "lab-ops-recovery"
    if bundle.resolve() != bundle:
        return None
    return bundle


def fingerprint(live, saved):
    # SQLite online backup can regenerate the change counter, schema cookie
    # and version-valid-for fields. Compare every other byte, including the
    # complete schema, user_version, free pages, audit and grant records.
    with saved.open("rb") as f:
        header = f.read(100)
    with live.open("rb") as f:
        data = bytearray(f.read(100))
        if len(data) != 100 or len(header) != 100 or data[18:20] != b"\x01\x01":
            return None
        for offset in (24, 40, 92):
            data[offset:offset + 4] = header[offset:offset + 4]
        digest = hashlib.sha256(data)
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
        return digest.hexdigest()


def generation(db, path):
    stat = path.stat()
    return (db.execute("PRAGMA data_version").fetchone()[0],
            stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def probe(db, live, prior):
    """Read-only test. Recheck the same connection's generation under the write lock."""
    if not prior:
        return None, "no previous release"
    saved = prior / "ops.sqlite"
    manifest = prior / "manifest.json"
    try:
        if (saved.resolve() != saved or manifest.resolve() != manifest
                or saved.samefile(live) or saved.stat().st_size != live.stat().st_size):
            return None, "invalid previous file or changed size"
        if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            return None, "requires rollback journal"
        if any(Path(str(p) + suffix).exists() for p in (saved, live)
               for suffix in ("-wal", "-journal", "-shm")):
            return None, "SQLite sidecar present"
        meta = json.loads(manifest.read_text(encoding="utf8"))
        if meta["schema"] != 1 or recovery.file_hash(saved) != meta["files"]["ops.sqlite"]:
            return None, "invalid previous fingerprint"
        token = generation(db, live)
        if fingerprint(live, saved) != meta["files"]["ops.sqlite"]:
            return None, "OPS changed"
        if token != generation(db, live):
            return None, "OPS changed during comparison"
        return (token, meta["files"]["ops.sqlite"]), "verified previous OPS"
    except (OSError, KeyError, TypeError, ValueError, sqlite3.Error):
        return None, "previous backup or comparison unavailable"


def estimate(lab, ops, parent, reuse):
    def size(path):
        with closing(recovery.connect(path, "ro")) as db:
            return (db.execute("PRAGMA page_count").fetchone()[0] *
                    db.execute("PRAGMA page_size").fetchone()[0])

    ops_db = ops / "ops.sqlite"
    objects = sum((ops / "objects" / name).stat().st_size for name in recovery.object_names(ops_db))
    fresh = size(lab) + objects
    logical = fresh + size(ops_db)
    additional = fresh if reuse else logical
    free = shutil.disk_usage(parent).free
    return dict(free=free, additional=additional, restore=logical,
                sameVolumeMargin=free - additional - logical)


def check_space(lab, ops, parent, reuse):
    space = estimate(lab, ops, parent, reuse)
    print("RECOVERY_SPACE " + json.dumps(space), flush=True)
    if space["free"] < space["additional"]:
        raise OSError("Insufficient space for release backup. No switch attempted.")
    if space["sameVolumeMargin"] < 0:
        print("WARNING: use another private volume for the restore drill.", flush=True)
    return space


def linked_backup(lab, ops, target, prior, db, token):
    live = ops / "ops.sqlite"
    version, expected = token
    with TemporaryDirectory(dir=target.parent) as directory:
        stage = Path(directory) / "bundle"
        (stage / "objects").mkdir(parents=True)
        saved = prior / "ops.sqlite"
        snapshot = stage / "ops.sqlite"
        try:
            os.link(saved, snapshot)
        except OSError:
            return "hard links unavailable"
        if snapshot.samefile(live) or snapshot.samefile(lab) or not snapshot.samefile(saved):
            raise RuntimeError("Unsafe OPS backup link")
        # Match the writer lock order in operations.backup. No large hash scan under lock.
        with closing(recovery.connect(lab, "rw")) as workspace, db:
            workspace.execute("BEGIN IMMEDIATE")
            db.execute("BEGIN IMMEDIATE")
            if version != generation(db, live) or db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                return "OPS changed before backup"
            with closing(recovery.connect(lab, "ro")) as src, closing(sqlite3.connect(stage / "lab.sqlite")) as dst:
                src.backup(dst)
            names = recovery.object_names(live)
            for name in names:
                source = ops / "objects" / name
                if not source.is_file() or source.is_symlink():
                    raise ValueError("Missing or unsafe OPS object")
                shutil.copyfile(source, stage / "objects" / name)
        manifest = {"schema": 1, "objects": names, "files": {
            "lab.sqlite": recovery.file_hash(stage / "lab.sqlite"), "ops.sqlite": expected}}
        (stage / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
        recovery.verify(stage)
        os.rename(stage, target)
    return None


def create(lab, ops, job):
    job = job.resolve()
    target = recovery.new_target(job / "lab-ops-recovery")
    if lab.samefile(ops / "ops.sqlite"):
        raise ValueError("LAB and OPS must be separate databases")
    reason = "non-display release"
    prior = None
    if display_only(job / "previous-app", job / "candidate-app"):
        prior = previous_bundle(job)
        with closing(recovery.connect(ops / "ops.sqlite", "rw")) as db:
            token, reason = probe(db, ops / "ops.sqlite", prior)
            if token:
                space = check_space(lab, ops, job, True)
                reason = linked_backup(lab, ops, target, prior, db, token)
    if reason:
        space = check_space(lab, ops, job, False)
        recovery.backup(lab, ops, target)
    result = dict(mode="full" if reason else "reuse-ops", reason=reason or "same OPS and runtime",
                  source=None if reason else prior.parent.name, space=space,
                  manifestSha256=recovery.file_hash(target / "manifest.json"))
    (job / "recovery-plan.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print("RELEASE_RECOVERY " + json.dumps(result), flush=True)
    return result


if __name__ == "__main__":
    create(*map(Path, sys.argv[2:]))
