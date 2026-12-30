"""Relocatable native launcher; standard user, no emulator or setup required."""
from __future__ import annotations

import argparse
import ctypes
from pathlib import Path
import subprocess
import sys
import traceback

from portable_paths import (GAME_NAME, EDITION_NAMES, own_root, root_lock,
                            short_drive, validate_edition)


def main() -> int:
    parser = argparse.ArgumentParser(description=GAME_NAME)
    parser.add_argument("--edition", choices=EDITION_NAMES)
    parser.add_argument("--verify", action="store_true", help="validate the moved install without starting a race")
    args = parser.parse_args()
    root = Path(sys.executable if getattr(sys, "frozen", False) else __file__).absolute().parent
    own_root(root)
    with root_lock(root), short_drive(root) as short:
        editions = [edition for edition in EDITION_NAMES if (short / edition).is_dir()]
        if not editions:
            raise ValueError("No completed game installations.")
        if args.edition:
            edition = args.edition
        elif len(editions) == 1:
            edition = editions[0]
        else:
            from tkinter import Tk, messagebox
            win = Tk()
            win.withdraw()
            answer = messagebox.askyesnocancel(GAME_NAME, "Play Retro Rewind?\n\nYes = Retro Rewind\nNo = Mario Kart Wii", parent=win)
            win.destroy()
            if answer is None:
                return 0
            edition = "rr" if answer else "mkw"
        folder = validate_edition(short, edition)
        from portable_setup_common import validate_paths
        validate_paths(folder, edition)
        if args.verify:
            return 0
        exe = folder / "Install" / "WiiCompiled-Setup.exe"
        # The upstream setup's launch service checks the compiled product and waits
        # for the native executable to exit; keep the short drive alive that long.
        return subprocess.run([str(exe), "--launch-retro"], cwd=exe.parent,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode


if __name__ == "__main__":
    try:
        code = main()
        if code:
            raise RuntimeError(f"The native game exited with code {code}. Run setup again if the installation needs repair.")
    except Exception:
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(None, traceback.format_exc(), GAME_NAME, 0x10)
        else:
            traceback.print_exc()
        sys.exit(1)
