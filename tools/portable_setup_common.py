"""Recomp-specific portable layout and state preservation (no emulator dependency)."""
from __future__ import annotations

from pathlib import Path
import json
import os
import shutil
import tomllib

from portable_paths import copy_tree, guarded


class RecompLayout:
    """Adapter for the upstream menu/code generator. All runtime paths are internal."""
    def __init__(self, root: Path, edition: str, disc: Path):
        self.root = root  # Preserve the short drive path; do not call resolve().
        self.vanilla = edition == "mkw"
        self.disc = disc
        self.rr = root / "Pack" / ("SplitScreen8" if self.vanilla else "RetroRewind6")
        self.xml = self.rr / "xml" / "RetroRewind6.xml"
        self.wc_install = root / "Install"
        self.wc_userdata = root / "UserData"
        self.wc_state = self.wc_install / "install-state.json"
        self.wc_disc = self.wc_install / "GameAssets" / "DATA"
        self.backup = root / "backup"


def expected_paths(edition: str) -> dict[str, str]:
    pack = "SplitScreen8" if edition == "mkw" else "RetroRewind6"
    return {"dvd_root": "../Install/GameAssets/DATA",
            "retro_rewind_root": f"../Pack/{pack}"}


def validate_paths(root: Path, edition: str, require_assets: bool = True) -> None:
    cfg = root / "UserData" / "Config.toml"
    paths = tomllib.loads(cfg.read_text(encoding="utf-8-sig"))["paths"]
    for key, expected in expected_paths(edition).items():
        val = paths.get(key)
        if not isinstance(val, str):
            raise ValueError(f"Missing portable configuration path: {key}")
        p = Path(val)
        if p.is_absolute() or p.drive or p.root:
            raise ValueError(f"Non-portable {key}: {val}")
        actual = guarded(root, cfg.parent / p)
        target = guarded(root, cfg.parent / expected)
        if os.path.normcase(os.path.normpath(actual)) != os.path.normcase(os.path.normpath(target)):
            raise ValueError(f"Invalid portable {key}: {val}")
        if require_assets and (not actual.exists() or not target.exists() or not os.path.samefile(actual, target)):
            raise ValueError(f"Missing portable {key}: {val}")
    overlays = paths.get("overlay_roots", [])
    if isinstance(overlays, str):
        overlays = overlays.split(";")
    for val in [paths.get("nand_root"), *overlays]:
        if not val:
            continue
        p = Path(val)
        if p.is_absolute() or p.drive or p.root:
            raise ValueError(f"An optional runtime path is not portable: {val}")
        guarded(root, cfg.parent / p)


def restore_player_data(previous: Path, stage: Path, edition: str) -> None:
    # Native setup initially writes correct *relative* paths. The previous
    # config is copied unchanged only after verifying those paths still match.
    # Both editions have isolated controller mappings, graphics, NAND and saves.
    validate_paths(previous, edition, require_assets=False)
    validate_paths(stage, edition)
    copy_tree(previous / "UserData", stage / "UserData")
    copy_tree(previous / "Pack" / "riivolution" / "save", stage / "Pack" / "riivolution" / "save")
    for product in ("Base", "RetroRewind"):
        copy_tree(previous / "Install" / product / "config", stage / "Install" / product / "config")
    validate_paths(stage, edition)


def publish_edition(root: Path, stage: Path, edition: str) -> Path | None:
    """Publish with a previous version retained until the user chooses to remove it."""
    import uuid
    target = guarded(root, root / edition)
    backup = None
    if target.exists():
        backup = guarded(root, root / ("old-" + edition + "-" + uuid.uuid4().hex[:8]))
        target.rename(backup)
    try:
        guarded(root, stage).rename(target)
    except BaseException:
        if backup is not None:
            backup.rename(target)
        raise
    return backup
