"""All-or-nothing file publication for saves, builds and exports."""

import os
import re
import secrets
import shutil
import stat
import time
from contextlib import suppress
from pathlib import Path

# Staging left by a killed process is removed once it is this old.
STALE_SECONDS = 3600

# Staging names this module and tempfile create: ``.<name>.<token>.partial``
# for files and ``<prefix><8 random characters>`` for TemporaryDirectory.
_TOKEN = r"(?:[0-9a-f]{12}|[a-z0-9_]{8})"
_STAGE_DIR = re.compile(r"[a-z0-9_]{8}")
_STAGE_CHILDREN = {"new", "previous"}

_BINARY = getattr(os, "O_BINARY", 0)


class OutputRefused(PermissionError):
    """The path cannot be replaced safely. ``str()`` starts with an error code."""


class OutputExists(FileExistsError):
    """An exclusive write found the path taken. ``str()`` starts with the code."""


class PublishRollbackError(OSError):
    """Rolling back a failed ``publish_set`` did not restore every entry.

    ``recovery`` is the folder that keeps the previous entries that were not
    put back; ``failures`` lists ``(name, error)``. The original error is the
    ``__cause__``.
    """

    def __init__(self, recovery, failures):
        names = ", ".join(name for name, _ in failures)
        where = recovery.name if recovery else "not kept"
        super().__init__(
            f"PUBLISH_ROLLBACK_FAILED: {names} not restored; previous files in {where}"
        )
        self.recovery = recovery
        self.failures = failures


def sync_dir(folder):
    """Flush a folder entry so a completed rename survives power loss.

    Windows and some network file systems cannot open or sync a folder; there
    the rename is already as durable as the platform allows.
    """
    if os.name == "nt":
        return
    with suppress(OSError):
        fd = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _old(entry, cutoff):
    info = entry.lstat()
    return not stat.S_ISLNK(info.st_mode) and info.st_mtime <= cutoff


def sweep(folder, prefix):
    """Remove stale staging folders ``prefix`` + 8 random characters.

    Only folders that TemporaryDirectory could have made, that are older than
    STALE_SECONDS and that hold nothing but the ``new``/``previous`` staging
    folders are removed. Anything else that happens to share the prefix is a
    user's and is left alone.
    """
    cutoff = time.time() - STALE_SECONDS
    with suppress(OSError):
        for entry in Path(folder).iterdir():
            name = entry.name
            if not (name.startswith(prefix) and _STAGE_DIR.fullmatch(name[len(prefix) :])):
                continue
            with suppress(OSError):
                if not _old(entry, cutoff) or not entry.is_dir():
                    continue
                if {child.name for child in entry.iterdir()} <= _STAGE_CHILDREN:
                    shutil.rmtree(entry)


def _sweep_partials(folder, name):
    """Remove stale staging files of ``name``; never a folder or a link."""
    pattern = re.compile(re.escape("." + name + ".") + _TOKEN + r"\.partial")
    cutoff = time.time() - STALE_SECONDS
    with suppress(OSError):
        for entry in Path(folder).iterdir():
            if not pattern.fullmatch(entry.name):
                continue
            with suppress(OSError):
                if _old(entry, cutoff) and stat.S_ISREG(entry.lstat().st_mode):
                    entry.unlink()


def _existing(path):
    """Return the mode to keep for ``path``, or None when it does not exist.

    A symbolic link, a file with other hard links and a read-only file are
    refused: replacing them would silently split the link or override the
    owner's decision. The same rule holds on every platform.
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    name = os.path.basename(path)
    if stat.S_ISLNK(info.st_mode):
        raise OutputRefused(f"OUTPUT_SYMLINK: {name}")
    if not stat.S_ISREG(info.st_mode):
        raise OutputRefused(f"OUTPUT_NOT_FILE: {name}")
    if info.st_nlink > 1:
        raise OutputRefused(f"OUTPUT_HARDLINK: {name}")
    if not info.st_mode & stat.S_IWUSR:
        raise OutputRefused(f"OUTPUT_READ_ONLY: {name}")
    return stat.S_IMODE(info.st_mode)


def _keep_mode(fd, temporary, mode):
    if hasattr(os, "fchmod"):
        os.fchmod(fd, mode)
    else:  # Windows before Python 3.13: only the read-only bit exists.
        os.chmod(temporary, mode)


def write_atomic(path, data, *, exclusive=False):
    """Publish ``data`` at ``path`` completely or not at all.

    The bytes are written and flushed to a hidden file in the same folder, then
    renamed into place and the folder entry is flushed. A replaced file keeps
    its permission bits; a new file gets the process umask. A symbolic link, a
    hard-linked file and a read-only file are refused with ``OUTPUT_*``.
    ``exclusive`` refuses to replace an existing path, its alias or a symbolic
    link with ``OUTPUT_EXISTS`` (a FileExistsError), and never truncates it.
    Returns ``(st_dev, st_ino)`` of the file it wrote.
    """
    path = Path(path)
    if isinstance(data, str):
        data = data.encode("utf8")
    mode = None if exclusive else _existing(path)
    _sweep_partials(path.parent, path.name)
    while True:
        temporary = path.parent / f".{path.name}.{secrets.token_hex(6)}.partial"
        try:
            # The kernel applies the umask to 0o666, as for any new file.
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, 0o666)
            break
        except FileExistsError:
            continue
    try:
        with os.fdopen(fd, "wb") as stream:
            if mode is not None:
                _keep_mode(stream.fileno(), temporary, mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            info = os.fstat(stream.fileno())
        if exclusive:
            try:
                os.link(temporary, path)
            except FileExistsError:
                raise OutputExists(f"OUTPUT_EXISTS: {path.name}") from None
        else:
            os.replace(temporary, path)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temporary)
    sync_dir(path.parent)
    return info.st_dev, info.st_ino


def _remove(entry):
    if entry.is_dir() and not entry.is_symlink():
        shutil.rmtree(entry)
    else:
        entry.unlink()


def publish_set(stage, target, names, backup):
    """Move ``names`` from ``stage`` into ``target`` as one change.

    Each previous entry is kept in ``backup`` (a hard link for a file, a move
    for a folder) before it is replaced. If any step fails or is interrupted,
    every previous entry is put back and every new one removed, then the
    error is raised again. If an entry cannot be put back, the rollback still
    tries every other one, ``backup`` is moved next to ``target`` so the
    previous files survive, and ``PublishRollbackError`` is raised from the
    original error. ``stage`` and ``backup`` must be on the same file system
    as ``target``.
    """
    stage, target, backup = Path(stage), Path(target), Path(backup)
    replaced, created = [], []
    try:
        for name in names:
            new, old = stage / name, target / name
            if old.is_symlink() or old.exists():
                if old.is_dir() and not old.is_symlink():
                    os.replace(old, backup / name)
                else:
                    try:
                        os.link(old, backup / name, follow_symlinks=False)
                    except (OSError, NotImplementedError):
                        shutil.copy2(old, backup / name, follow_symlinks=False)
                replaced.append(name)
                os.replace(new, old)
            else:
                created.append(name)
                os.replace(new, old)
    except BaseException as error:
        failures = []
        for name in reversed(created):
            try:
                with suppress(FileNotFoundError):
                    _remove(target / name)
            except OSError as problem:
                failures.append((name, problem))
        for name in reversed(replaced):
            old, kept = target / name, backup / name
            try:
                if old.is_dir() and not old.is_symlink() and kept.is_dir():
                    shutil.rmtree(old)
                os.replace(kept, old)
            except OSError as problem:
                failures.append((name, problem))
        sync_dir(target)
        if not failures:
            raise
        recovery = None
        with suppress(OSError):
            candidate = target / f".schemantics-recovery-{secrets.token_hex(4)}"
            os.replace(backup, candidate)
            backup.mkdir()  # the caller's TemporaryDirectory expects it
            recovery = candidate
            sync_dir(target)
        raise PublishRollbackError(recovery, failures) from error
    sync_dir(target)
