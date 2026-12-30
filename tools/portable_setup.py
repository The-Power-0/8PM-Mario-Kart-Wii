"""8PM Mario Kart Wii: build a native, self-contained Windows installation.

Uses only player-supplied disc and (optional) local Retro Rewind files. The
published setup contains no Nintendo disc, extracted game data or saves.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import traceback
import uuid

from portable_paths import (GAME_NAME, EDITION_NAMES, OWNER_FILE, EDITION_FILE,
    LAUNCHER, atomic_json, read_json, own_root, root_lock, short_drive, guarded,
    contains, assert_regular_tree, copy_tree, install_signature, validate_edition)
from portable_setup_common import RecompLayout, validate_paths, restore_player_data, publish_edition

DEFAULT_ROOT = Path.home() / "Documents" / GAME_NAME
SUPPORTED_EXTENSIONS = {".iso", ".wbfs", ".rvz", ".wia", ".gcz", ".ciso"}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def get_payload() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).absolute().parent / "payload"
    return Path(__file__).absolute().parent.parent / "payload"


def verify_payload(payload: Path) -> dict:
    release = read_json(payload / "release.json")
    for name in ("rr/Code.pul", "mkw/Code.pul", "mkw/Loader.pul", "WiiCompiled-Setup.exe", LAUNCHER):
        expected = release["files"][name]
        if sha256(guarded(payload, payload / name)) != expected:
            raise ValueError(f"Installer payload failed integrity verification: {name}")
    return release


def saved_disc(root: Path) -> Path | None:
    matches = [p for p in root.glob("disc.*") if p.suffix.lower() in SUPPORTED_EXTENSIONS and p.is_file()]
    if len(matches) > 1:
        raise ValueError("Multiple stored disc images; leave only the original installation's disc.")
    return matches[0] if matches else None


def keep_disc(i8, root: Path, selection: Path | None) -> Path:
    existing = saved_disc(root)
    if existing:
        if selection and not os.path.samefile(selection, existing) and sha256(selection) != sha256(existing):
            raise ValueError("This installation already uses a different disc. Select a new install folder.")
        return i8.game_disc(str(existing))
    if selection is None:
        raise ValueError("Select your own Mario Kart Wii disc image.")
    if selection.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError("Select a supported Wii disc image.")
    i8.game_disc(str(selection))
    target = guarded(root, root / ("disc" + selection.suffix.lower()))
    temp = target.with_name(target.name + ".partial")
    print("[8PM] Copying your disc locally for future repairs and upgrades.", flush=True)
    shutil.copy2(selection, temp)
    if sha256(temp) != sha256(selection):
        raise IOError("Local disc copy failed verification.")
    os.replace(temp, target)
    return i8.game_disc(str(target))


def prepare_rr_source(i8, release: dict, root: Path, selected: Path | None) -> None:
    from ss8_setup import rr_problem, use_rr
    stored = root / "rr-source" / "RetroRewind6"
    if stored.exists():
        # use_rr normally resolves paths; preserve the short drive alias.
        i8.RR_SRC = stored
        i8.RR_XML_SRC = stored.parent / "riivolution" / "RetroRewind6.xml"
        if problem := rr_problem(i8, release):
            raise ValueError(problem)
        return
    if selected is None:
        raise ValueError("Retro Rewind is optional. Select your local 6.13.5 RetroRewind6 folder to install it.")
    use_rr(i8, selected)
    if problem := rr_problem(i8, release):
        raise ValueError(problem)
    assert_regular_tree(i8.RR_SRC)
    temp = root / ("rr-src-" + uuid.uuid4().hex[:6])
    shutil.copytree(i8.RR_SRC, temp / "RetroRewind6", ignore=shutil.ignore_patterns(*i8.RR_MODS))
    xml = temp / "riivolution" / "RetroRewind6.xml"
    xml.parent.mkdir()
    shutil.copy2(i8.RR_XML_SRC, xml)
    temp.rename(root / "rr-source")
    i8.RR_SRC = stored
    i8.RR_XML_SRC = stored.parent / "riivolution" / "RetroRewind6.xml"


def install_edition(i8, root: Path, payload: Path, release: dict, edition: str,
                    disc: Path, rebuild: bool) -> None:
    target = root / edition
    sig = install_signature(release, edition)
    if target.exists():
        current = guarded(root, target)
        mark = read_json(current / EDITION_FILE)
        if mark.get("edition") != edition:
            raise ValueError(f"Not an owned 8PM edition: {current}")
        assert_regular_tree(current / "UserData")
        validate_paths(current, edition, require_assets=False)
        if not rebuild and mark.get("payload") == sig and mark.get("version") == release["version"]:
            try:
                validate_edition(root, edition)
                validate_paths(current, edition)
            except (ValueError, OSError):
                print("[8PM] Existing edition is incomplete; rebuilding.", flush=True)
            else:
                print(f"[8PM] {EDITION_NAMES[edition]} is already up to date; no recompilation needed.", flush=True)
                return

    # Use a fresh, short, unique staging directory on the destination volume.
    # Existing saves and working builds are never modified before publication.
    stage = root / ("s-" + uuid.uuid4().hex[:6])
    stage.mkdir()
    layout = RecompLayout(stage, edition, disc)
    step = argparse.Namespace(variant="vanilla" if layout.vanilla else "ss8",
                              src=payload / edition / "Code.pul")
    try:
        print(f"[8PM] Preparing {EDITION_NAMES[edition]}", flush=True)
        if layout.vanilla:
            layout.xml.parent.mkdir(parents=True)
            layout.xml.write_text(i8.VANILLA_XML, encoding="utf-8")
        else:
            shutil.copytree(i8.RR_SRC, layout.rr, ignore=shutil.ignore_patterns(*i8.RR_MODS))
            layout.xml.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(i8.RR_XML_SRC, layout.xml)

        for name in ["Code.pul"] + (["Loader.pul"] if layout.vanilla else []):
            i8.copy_file(layout, step.src.with_name(name), layout.rr / "Binaries" / name)

        # The upstream WiiCompiled installer establishes portable.txt and
        # UserData, generates native binaries, and preserves its own provenance.
        # Copy the installer to the short path as well, not just its output.
        wc = stage / "wc.exe"
        shutil.copy2(payload / "WiiCompiled-Setup.exe", wc)
        print("[8PM] Recompiling on the temporary short drive. This can take several minutes.", flush=True)
        rc = i8.install_wiicompiled(layout, wc)
        if rc:
            raise RuntimeError(f"WiiCompiled setup exited with code {rc}. Full log: %TEMP%/WiiCompiled-setup.log")
        wc.unlink()

        print("[8PM] Generating menus and validating runtime paths.", flush=True)
        i8.cmd_code(layout, step)
        validate_paths(stage, edition)
        if target.exists():
            print("[8PM] Preserving controller settings, NAND, saves and other player files.", flush=True)
            restore_player_data(target, stage, edition)
        (layout.wc_userdata / "window-title.txt").write_text(EDITION_NAMES[edition], encoding="utf-8")
        # The native-build cache is not a runtime dependency and contains
        # staging paths. Leave the rest of the portable toolchain intact.
        cache = guarded(stage, layout.wc_install / "BuildWorkspace" / "native-build")
        if cache.exists():
            shutil.rmtree(cache)
        atomic_json(stage / EDITION_FILE, {"edition": edition, "version": release["version"], "payload": sig})
        backup = publish_edition(root, stage, edition)
        if backup:
            print(f"[8PM] Previous version retained at {backup.name}; remove it after testing the new version.", flush=True)
    except BaseException:
        # A failed setup may leave its diagnostic staging files; never delete or
        # publish the existing installation. Original shared shortcuts are
        # restored by upstream's install_wiicompiled() finally block.
        print(f"[8PM] Install did not complete. Diagnostic staging folder: {stage.name}", flush=True)
        raise


def install(args: argparse.Namespace) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Windows is required.")
    import install_8p as i8
    payload = args.payload.absolute()
    release = verify_payload(payload)
    root = args.root.absolute()
    # Validate source and destination before creating directories.
    if args.disc:
        args.disc = args.disc.absolute()
        i8.game_disc(str(args.disc))
        if contains(root, args.disc) and not (root / OWNER_FILE).exists():
            raise ValueError("Select a new empty game folder, separate from your original disc.")
    for source in (payload, args.rr):
        if source and (contains(root, source) or contains(source, root)):
            raise ValueError("Install folder must not overlap the setup payload or original Retro Rewind folder.")
    own_root(root, create=True)
    # Relative paths MUST be calculated against the short alias. The upstream
    # guard resolves paths (which expands SUBST), so use an equivalent checked
    # guard that returns the original short path for all tool arguments.
    i8.guard = lambda layout, path: guarded(layout.root, path)
    with root_lock(root), short_drive(root) as short:
        source = saved_disc(short)
        if not source and not args.disc:
            raise ValueError("Select your own Mario Kart Wii disc image.")
        need = (28 << 30) + (args.disc.stat().st_size if not source and args.disc else 0)
        if "rr" in args.builds:
            need += 5 << 30
        needs_build = args.rebuild or any(
            not (short / edition / EDITION_FILE).is_file() or
            read_json(short / edition / EDITION_FILE).get("payload") != install_signature(release, edition) or
            read_json(short / edition / EDITION_FILE).get("version") != release["version"]
            for edition in args.builds)
        if needs_build and shutil.disk_usage(short).free < need:
            raise ValueError(f"Insufficient free disk space. The setup needs approximately {need >> 30} GiB during compilation.")
        disc = keep_disc(i8, short, args.disc)
        if "rr" in args.builds:
            prepare_rr_source(i8, release, short, args.rr)
        for edition in args.builds:
            install_edition(i8, short, payload, release, edition, disc, args.rebuild)
            destination = guarded(short, short / LAUNCHER)
            temp = destination.with_suffix(".new")
            shutil.copy2(payload / LAUNCHER, temp)
            os.replace(temp, destination)
        print(f"[8PM] Finished: {root / LAUNCHER}", flush=True)


def cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--disc", type=Path)
    parser.add_argument("--rr", type=Path, help="Optional local RetroRewind6 folder")
    parser.add_argument("--builds", default="mkw", help="mkw, rr, or mkw,rr")
    parser.add_argument("--payload", type=Path, default=get_payload())
    parser.add_argument("--rebuild", action="store_true", help="Force rebuild even when the installed version matches")
    parser.add_argument("--verify-payload", action="store_true")
    return parser


def gui(args: argparse.Namespace) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    win = tk.Tk()
    win.title(GAME_NAME + " Setup")
    win.resizable(False, False)
    frame = ttk.Frame(win, padding=24)
    frame.grid()
    ttk.Label(frame, text=GAME_NAME, font=("Segoe UI", 20, "bold"), foreground="#c52229").grid(row=0, column=0, columnspan=3, sticky="w")
    ttk.Label(frame, text="Native PC recomp • Portable installation").grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 18))
    dest = tk.StringVar(value=str(DEFAULT_ROOT))
    disc = tk.StringVar()
    rr = tk.StringVar()
    vanilla = tk.BooleanVar(value=True)
    rewind = tk.BooleanVar(value=False)
    rebuild = tk.BooleanVar(value=False)
    busy = False

    fields = []
    def field(row, title, variable, choose):
        ttk.Label(frame, text=title).grid(row=row, column=0, columnspan=3, sticky="w")
        entry = ttk.Entry(frame, textvariable=variable, width=64)
        entry.grid(row=row+1, column=0, columnspan=2, sticky="ew", pady=(2, 12))
        def browse():
            value = choose()
            if value:
                variable.set(value)
        btn = ttk.Button(frame, text="Browse…", command=browse)
        btn.grid(row=row+1, column=2, padx=(8, 0), pady=(2, 12))
        fields.extend([entry, btn])

    field(2, "Install folder (new or existing 8PM folder)", dest, lambda: filedialog.askdirectory(parent=win))
    field(4, "Your disc image (leave blank for an existing installation)", disc, lambda: filedialog.askopenfilename(parent=win,
        filetypes=[("Wii disc images", "*.iso *.wbfs *.rvz *.wia *.gcz *.ciso"), ("All files", "*.*")]))
    field(6, "Optional local Retro Rewind 6.13.5 folder", rr, lambda: filedialog.askdirectory(parent=win))
    for row, text, var in [(8, "Mario Kart Wii (8 players)", vanilla), (9, "Retro Rewind (8 players, offline)", rewind),
                           (10, "Force rebuild existing edition", rebuild)]:
        box = ttk.Checkbutton(frame, text=text, variable=var)
        box.grid(row=row, column=0, columnspan=3, sticky="w")
        fields.append(box)
    status = tk.StringVar(value="Ready. Your files and dependencies will stay inside the selected folder.")
    ttk.Label(frame, textvariable=status, wraplength=470).grid(row=11, column=0, columnspan=3, sticky="w", pady=(16, 4))
    progress = ttk.Progressbar(frame, mode="indeterminate")
    progress.grid(row=12, column=0, columnspan=3, sticky="ew")
    def finish(error):
        nonlocal busy
        busy = False
        progress.stop()
        for el in fields + [button]:
            el.state(["!disabled"])
        if error:
            status.set("Installation stopped. Previous builds and saves have not been replaced.")
            messagebox.showerror(GAME_NAME, error, parent=win)
        else:
            status.set("Finished! Open the install folder and run " + LAUNCHER)
            messagebox.showinfo(GAME_NAME, status.get(), parent=win)

    def start():
        nonlocal busy
        picked = [key for key, checked in [("mkw", vanilla.get()), ("rr", rewind.get())] if checked]
        if not picked or not dest.get().strip():
            messagebox.showwarning(GAME_NAME, "Choose at least one edition and a destination.", parent=win)
            return
        request = argparse.Namespace(root=Path(dest.get()), disc=Path(disc.get()) if disc.get() else None,
            rr=Path(rr.get()) if rr.get() else None, payload=args.payload, builds=picked, rebuild=rebuild.get())
        busy = True
        status.set("Installing and recompiling… keep this window open.")
        for el in fields + [button]:
            el.state(["disabled"])
        progress.start(12)
        def worker():
            error = None
            try:
                install(request)
            except BaseException:
                error = traceback.format_exc()
            win.after(0, finish, error)
        threading.Thread(target=worker, daemon=False).start()

    button = ttk.Button(frame, text="Install / Update", command=start)
    button.grid(row=13, column=2, pady=(14, 0), sticky="e")
    win.protocol("WM_DELETE_WINDOW", lambda: messagebox.showinfo(GAME_NAME, "Wait for setup to finish.", parent=win) if busy else win.destroy())
    win.mainloop()
    return 0


def main():
    parser = cli()
    args = parser.parse_args()
    if args.verify_payload:
        verify_payload(args.payload)
        return 0
    if args.root is None:
        return gui(args)
    builds = args.builds.split(",")
    if not builds or any(key not in EDITION_NAMES for key in builds) or len(set(builds)) != len(builds):
        parser.error("--builds must be mkw, rr or mkw,rr")
    args.builds = builds
    install(args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        if sys.platform == "win32" and "--root" not in sys.argv and "--verify-payload" not in sys.argv:
            ctypes.windll.user32.MessageBoxW(None, traceback.format_exc(), GAME_NAME, 0x10)
        sys.exit(1)
