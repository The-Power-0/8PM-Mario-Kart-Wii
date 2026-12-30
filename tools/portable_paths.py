"""8PM portable root support. Never persist the temporary drive letter."""
from __future__ import annotations

import contextlib
import ctypes
import json
import itertools
import os
from pathlib import Path
import shutil
import subprocess
import sys

GAME_NAME = "8PM Mario Kart Wii"
EDITION_NAMES = {"mkw": GAME_NAME, "rr": GAME_NAME + " - Retro Rewind"}
OWNER_FILE = ".8pm-mkwii.json"
EDITION_FILE = ".8pm-edition.json"
LAUNCHER = GAME_NAME + ".exe"
SETUP = GAME_NAME + " Setup.exe"


def atomic_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Invalid state: {path}")
    return value


def contains(root: Path, path: Path) -> bool:
    # Resolve only for the safety comparison, never for a tool's actual argument.
    a = os.path.normcase(os.path.realpath(root))
    b = os.path.normcase(os.path.realpath(path))
    try:
        return os.path.commonpath([a, b]) == a
    except ValueError:
        return False


def guarded(root: Path, path: Path) -> Path:
    if not contains(root, path):
        raise ValueError(f"Path leaves the portable installation: {path}")
    return path


def assert_regular_tree(path: Path) -> None:
    # Never traverse junctions or symlinks when copying player state or pack input.
    if not path.exists():
        return
    for item in itertools.chain((path,), path.rglob("*")):
        st = item.lstat()
        if item.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Reparse point not supported in portable files: {item}")


def own_root(root: Path, create: bool = False) -> None:
    if root.parent == root:
        raise ValueError("Select a game folder, not a drive root.")
    marker = root / OWNER_FILE
    if marker.exists():
        if read_json(marker).get("format") != "8pm-mkwii-portable-v1":
            raise ValueError(f"Unrecognized installation marker: {marker}")
        return
    if not create:
        raise ValueError(f"Not an 8PM Mario Kart Wii installation: {root}")
    if root.exists() and any(root.iterdir()):
        raise ValueError("Select a new empty folder or an existing 8PM installation.")
    root.mkdir(parents=True, exist_ok=True)
    atomic_json(marker, {"format": "8pm-mkwii-portable-v1"})


@contextlib.contextmanager
def root_lock(root: Path):
    # Windows byte-range locks are released by the OS even after a crash.
    import msvcrt
    with (root / ".8pm.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Close the game or the other setup before continuing.") from exc
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def short_drive(root: Path):
    """Map the chosen folder to a free drive letter for the duration of an operation.
    The root itself must be a directory on a local Windows drive. No elevation,
    registry changes, permanent junction, or global long-path policy is required.
    """
    if sys.platform != "win32":
        raise RuntimeError("8PM's portable recomp setup currently supports Windows only.")
    physical = Path(os.path.realpath(root))
    if physical.drive.startswith("\\\\"):
        raise ValueError("Choose a local drive; UNC/network paths are not supported.")
    tool = Path(os.environ["SystemRoot"]) / "System32" / "subst.exe"
    errors = []
    for letter in "ZYXWVUTSRQPONMLKJIHGF":
        if ctypes.windll.kernel32.GetLogicalDrives() & (1 << (ord(letter) - ord("A"))):
            continue
        drive = f"{letter}:"
        alias = Path(drive + "\\")
        result = subprocess.run([str(tool), drive, str(physical)], capture_output=True,
                                text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            errors.append(result.stderr.strip() or result.stdout.strip())
            continue
        try:
            if not os.path.samefile(alias, physical):
                raise RuntimeError("Short drive did not resolve to the selected folder.")
            yield alias
        finally:
            # Never remove a drive another process has remapped in the meantime.
            if alias.exists() and os.path.samefile(alias, physical):
                subprocess.run([str(tool), drive, "/D"], check=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        return
    raise RuntimeError("Could not allocate a short temporary drive. Close unused mappings. "
                       + "; ".join(e for e in errors if e))


def validate_edition(root: Path, edition: str) -> Path:
    if edition not in EDITION_NAMES:
        raise ValueError("Unknown edition.")
    path = guarded(root, root / edition)
    if not path.is_dir() or read_json(path / EDITION_FILE).get("edition") != edition:
        raise ValueError(f"Edition not installed: {edition}")
    for entry in ("portable.txt", "Install/WiiCompiled-Setup.exe",
                  "Install/RetroRewind/RetroRewind.exe", "UserData/Config.toml"):
        if not guarded(path, path / entry).is_file():
            raise ValueError(f"Installation incomplete: {path / entry}")
    return path


def copy_tree(source: Path, target: Path) -> None:
    if source.exists():
        assert_regular_tree(source)
        shutil.copytree(source, target, dirs_exist_ok=True, copy_function=shutil.copy2)


def install_signature(release: dict, edition: str) -> dict:
    keys = [f"{edition}/Code.pul", "WiiCompiled-Setup.exe"]
    if edition == "mkw":
        keys.append("mkw/Loader.pul")
    return {key: release["files"][key] for key in keys}
