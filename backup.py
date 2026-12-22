"""Backup and restore of the school's data: the SQLite database and the uploaded photos, in one zip file."""
import json
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

NAME = re.compile(r"^school-backup-\d{8}-\d{6}-(manual|daily|before-restore)(-\d+)?\.zip$")
PHOTO_FOLDERS = {"students", "teachers"}
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
MAX_UNPACKED = 2 * 1024**3


class BackupError(Exception):
    """A message that can be shown to the administrator."""


def _need_sqlite():
    if connection.vendor != "sqlite":
        raise BackupError("This page backs up SQLite only. Use your database's own tool, for example pg_dump.")
    if connection.in_atomic_block:  # SQLite would wait for this very transaction, for ever
        raise BackupError("A backup cannot be made in the middle of another change.")


def folder():
    path = Path(settings.BACKUP_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_backups():
    """Newest first."""
    out, path = [], Path(settings.BACKUP_DIR)
    for p in path.iterdir() if path.is_dir() else ():
        m = NAME.match(p.name)
        if m:
            made = timezone.datetime.strptime(p.name[14:29], "%Y%m%d-%H%M%S")
            out.append({"name": p.name, "kind": m[1], "size": p.stat().st_size, "made": timezone.make_aware(made)})
    return sorted(out, key=lambda b: (b["made"], b["name"]), reverse=True)


def find(name):
    """Path of a listed backup. Anything else, such as ../settings.py, is refused."""
    path = folder() / name if NAME.match(name or "") else None
    if path is None or not path.is_file():
        raise BackupError("That backup was not found.")
    return path


def create(kind="manual"):
    _need_sqlite()
    now = timezone.localtime()
    base = f"school-backup-{now:%Y%m%d-%H%M%S}-{kind}"
    target, n = folder() / f"{base}.zip", 1
    while target.exists():
        n += 1
        target = folder() / f"{base}-{n}.zip"
    part = target.with_suffix(".part")
    media = Path(settings.MEDIA_ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "database.sqlite3"
        connection.ensure_connection()
        with closing(sqlite3.connect(copy)) as out:
            connection.connection.backup(out)  # a consistent copy, even while the site is in use
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(copy, "database.sqlite3")
                for sub in sorted(PHOTO_FOLDERS):
                    for photo in sorted((media / sub).rglob("*")) if (media / sub).is_dir() else ():
                        if photo.is_file():
                            z.write(photo, f"media/{photo.relative_to(media).as_posix()}")
                z.writestr("backup.json", json.dumps({"app": "ideal_sms", "made": now.isoformat(), "kind": kind}))
            _check(part)  # a backup that cannot be read back is not a backup
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
    return target


def make_daily():
    """One automatic backup a day; the newest BACKUP_KEEP automatic ones are kept. Manual ones stay."""
    today = timezone.localdate()
    if any(timezone.localtime(b["made"]).date() == today for b in list_backups() if b["kind"] == "daily"):
        return None
    made = create("daily")
    for old in [b for b in list_backups() if b["kind"] == "daily"][settings.BACKUP_KEEP:]:
        (folder() / old["name"]).unlink(missing_ok=True)
    return made


def _check(path, unpack_to=None):
    """Validate a backup file. With unpack_to, also leave the checked database there and return its path."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise BackupError("This is not a backup file made by this system.") from None
    with z, tempfile.TemporaryDirectory() as tmp:
        names = set(z.namelist())
        if not {"backup.json", "database.sqlite3"} <= names:
            raise BackupError("This is not a backup file made by this system.")
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
            raise BackupError("The backup is too large to open here.")
        db = Path(unpack_to or tmp) / "database.sqlite3"
        try:
            with z.open("database.sqlite3") as src, open(db, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if z.testzip():
                raise zipfile.BadZipFile
            with closing(sqlite3.connect(db)) as con:
                ok = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not ok or not {"sms_student", "auth_user", "django_migrations"} <= tables:
                    raise BackupError("The database in this backup is damaged or belongs to another program.")
                applied = {r[0] for r in con.execute("SELECT name FROM django_migrations WHERE app='sms'")}
                if con.execute("SELECT COUNT(*) FROM auth_user WHERE is_superuser AND is_active").fetchone()[0] == 0:
                    raise BackupError("This backup has no administrator account, so nobody could sign in after it.")
        except (sqlite3.DatabaseError, zipfile.BadZipFile, EOFError, RuntimeError):
            raise BackupError("The backup file is damaged.") from None
        known = {p.stem for p in (Path(__file__).parent / "migrations").glob("0*.py")}
        if applied - known:
            raise BackupError("This backup was made by a newer version of the system. Update the system first.")
        return db


def restore(source):
    """Replace all data with the backup. The current data is backed up first; returns that safety copy."""
    _need_sqlite()
    with tempfile.TemporaryDirectory() as tmp:
        db = _check(source, unpack_to=tmp)
        safety = create("before-restore")
        with closing(sqlite3.connect(db)) as src:
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='django_session'").fetchone():
                src.execute("DELETE FROM django_session")  # old sign-ins must not come back to life
                src.commit()
            connection.ensure_connection()
            src.backup(connection.connection)
        connection.close_if_unusable_or_obsolete()
        if MigrationRecorder(connection).has_table():
            call_command("migrate", interactive=False, verbosity=0)  # bring an older backup up to date
        _restore_photos(source)
    return safety


def _restore_photos(source):
    media = Path(settings.MEDIA_ROOT)
    with zipfile.ZipFile(source) as z:
        for info in z.infolist():
            parts = PurePosixPath(info.filename).parts
            safe = (
                len(parts) >= 3 and parts[0] == "media" and parts[1] in PHOTO_FOLDERS and ".." not in parts
                and "\\" not in info.filename and ":" not in info.filename
                and PurePosixPath(info.filename).suffix.lower() in PHOTO_TYPES
            )
            if not safe or info.is_dir():
                continue
            target = media.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
