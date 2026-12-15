"""Offline schema-1 archive compatibility for the last combined LAB installation.

This tool is never imported by the LAB service. A retired installation has no
ongoing dependency on the old database, runtime or credentials.
"""
import argparse
from contextlib import closing, ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

def require(condition, message, status=None):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(part)
        return digest.hexdigest()


def connect(path, mode):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=8)


def check_database(path):
    with closing(connect(path, "ro")) as db:
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "数据库完整性错误", 422)
        require(not db.execute("PRAGMA foreign_key_check").fetchone(), "数据库外键错误", 422)


def object_names(ops_db):
    with closing(connect(ops_db, "ro")) as db:
        names = [row[0] for row in db.execute("SELECT hash FROM objects ORDER BY hash")]
    for name in names:
        require(isinstance(name, str) and len(name) == 64 and all(c in "0123456789abcdef" for c in name),
                "对象清单损坏", 422)
    return names


def verify(bundle):
    require(not (bundle / "objects").is_symlink() and not (bundle / "manifest.json").is_symlink(),
            "归档清单及对象目录不可为符号链接")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf8"))
    require(manifest["schema"] == 1, "备份版本不受支持", 422)
    for name in ("lab.sqlite", "ops.sqlite"):
        path = bundle / name
        require(not path.is_symlink() and file_hash(path) == manifest["files"].get(name), "数据库指纹错误", 422)
        check_database(path)
    names = object_names(bundle / "ops.sqlite")
    require(names == manifest["objects"], "对象清单不完整", 422)
    for name in names:
        path = bundle / "objects" / name
        require(not path.is_symlink() and file_hash(path) == name, "对象指纹错误", 422)
    return manifest


def new_target(path):
    require(not path.is_symlink(), "目标目录不能是符号链接")
    path = path.resolve()
    require(path.parent.is_dir() and not path.exists(), "需要已有父目录中的全新目标")
    return path


def backup(lab, ops_root, target):
    target = new_target(target)
    ops_db = ops_root / "ops.sqlite"
    require(not lab.samefile(ops_db), "需要两个独立的数据库")
    with closing(connect(ops_db, "ro")) as db:
        object_bytes = db.execute("SELECT coalesce(sum(size),0) FROM objects").fetchone()[0]
    needed = lab.stat().st_size + ops_db.stat().st_size + object_bytes
    if shutil.disk_usage(target.parent).free < needed:
        raise OSError("Insufficient space for the final legacy archive")
    with TemporaryDirectory(dir=target.parent) as temp:
        bundle = Path(temp) / "bundle"
        (bundle / "objects").mkdir(parents=True)
        with ExitStack() as locks:
            for original in (lab, ops_db):
                locked = locks.enter_context(closing(connect(original, "rw")))
                locked.execute("BEGIN IMMEDIATE")
            for original, name in ((lab, "lab.sqlite"), (ops_db, "ops.sqlite")):
                with closing(connect(original, "ro")) as reader, closing(sqlite3.connect(bundle / name)) as dest:
                    reader.backup(dest)
            names = object_names(bundle / "ops.sqlite")
            for name in names:
                source = ops_root / "objects" / name
                require(source.is_file() and not source.is_symlink(), "对象缺失", 422)
                shutil.copyfile(source, bundle / "objects" / name)
        manifest = {"schema": 1, "objects": names, "files": {
            name: file_hash(bundle / name) for name in ("lab.sqlite", "ops.sqlite")}}
        (bundle / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
        verify(bundle)
        os.rename(bundle, target)
        return manifest


def restore(bundle, target):
    target = new_target(target)
    with TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "restored"
        ops = stage / "ops"
        ops.mkdir(parents=True)
        verify(bundle)
        # Verify private staged copies before materializing the two data domains.
        copy = Path(temp) / "verified"
        shutil.copytree(bundle, copy, symlinks=True)
        manifest = verify(copy)
        os.rename(copy / "lab.sqlite", stage / "lab.sqlite")
        os.rename(copy / "ops.sqlite", ops / "ops.sqlite")
        os.rename(copy / "objects", ops / "objects")
        with closing(connect(ops / "ops.sqlite", "rw")) as db, db:
            db.execute("DELETE FROM grants")
            db.execute("UPDATE active SET acl_rev=acl_rev+1")
            db.execute("INSERT INTO audit(action,subject) VALUES('restore','access-reset')")
        check_database(ops / "ops.sqlite")
        os.rename(stage, target)
        return {"objects": len(manifest["objects"]), "access": "reset"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    make = cmds.add_parser("backup")
    make.add_argument("lab", type=Path)
    make.add_argument("ops", type=Path)
    make.add_argument("target", type=Path)
    unpack = cmds.add_parser("restore")
    unpack.add_argument("bundle", type=Path)
    unpack.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.cmd == "backup":
        backup(args.lab, args.ops, args.target)
    else:
        restore(args.bundle, args.target)
