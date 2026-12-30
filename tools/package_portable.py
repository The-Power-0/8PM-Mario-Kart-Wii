"""Produce a Windows-only 8PM setup from the exact upstream v1.2.1 payload.

The unchanged GPL mod binaries and WiiCompiled installer are reused so no game
disc is needed to package this installer. Only the new setup/launcher is built.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_SHA = "bbd9a20f5db9f121e8385594fb0a32d3459427bc1941ace042d643027f1cd7d9"
UPSTREAM_COMMIT = "28a4e60a95c4f3206dc0cd691423552298efdf15"
UPSTREAM_ASSET = "https://github.com/therenow9/mkwii-8p-splitscreen/releases/download/v1.2.1/mkwii-8p-splitscreen-1.2.1.zip"
VERSION = "0.9.0-beta"
NAME = "8PM Mario Kart Wii"
ARCHIVE = f"8PM-Mario-Kart-Wii-{VERSION}-Windows.zip"


def sha(path: Path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def unpack_payload(upstream: Path, dest: Path) -> dict:
    if sha(upstream) != UPSTREAM_SHA:
        raise ValueError("Upstream release ZIP SHA256 does not match the pinned 1.2.1 release.")
    wanted = {"payload/release.json", "payload/rr/Code.pul", "payload/mkw/Code.pul",
              "payload/mkw/Loader.pul", "payload/WiiCompiled-Setup.exe", "SOURCE.txt"}
    seen = set()
    with zipfile.ZipFile(upstream) as z:
        for member in z.infolist():
            parts = PurePosixPath(member.filename).parts
            if len(parts) < 2 or member.is_dir():
                continue
            rel = PurePosixPath(*parts[1:])
            if rel.is_absolute() or ".." in rel.parts or any("\\" in p or ":" in p for p in rel.parts):
                raise ValueError("Invalid archive member")
            name = rel.as_posix()
            if name not in wanted and not name.startswith("LICENSES/"):
                continue
            if name in seen:
                raise ValueError(f"Duplicate ZIP file {name}")
            seen.add(name)
            target = dest.joinpath(*rel.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
    if not wanted <= seen or not any(name.startswith("LICENSES/") for name in seen):
        raise ValueError("Missing required upstream payload or notices")
    release = json.loads((dest / "payload/release.json").read_text(encoding="utf-8"))
    if release["root"] != UPSTREAM_COMMIT:
        raise ValueError("Incorrect upstream release source commit")
    for name in ("rr/Code.pul", "mkw/Code.pul", "mkw/Loader.pul", "WiiCompiled-Setup.exe"):
        if sha(dest / "payload" / name) != release["files"][name]:
            raise ValueError(f"Wrong upstream digest: {name}")
    release["files"] = {name: digest for name, digest in release["files"].items()
                        if not name.startswith("wit/")}
    return release


def freeze(name: str, script: str, dest: Path, work: Path, setup: bool = False):
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--noupx",
           "--name", name, "--distpath", str(dest), "--workpath", str(work / name),
           "--specpath", str(work), "--paths", str(ROOT / "tools")]
    if setup:
        wuj5 = ROOT / "external/wuj5"
        data = [ROOT / "tools/assets/gen_charselect_multi.py", ROOT / "tools/assets/gen_same_button.py",
                wuj5 / "LICENSE", *sorted(wuj5.glob("*.py"))]
        cmd += ["--console", "--hide-console", "hide-early", "--paths", str(wuj5)]
        for module in ("common", "brctr", "brlyt", "u8", "yaz"):
            cmd += ["--hidden-import", module]
        for f in data:
            cmd += ["--add-data", f"{f}{os.pathsep}{f.parent.relative_to(ROOT).as_posix()}"]
    else:
        cmd += ["--windowed"]
    cmd += [str(ROOT / "tools" / script)]
    subprocess.run(cmd, cwd=ROOT, check=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--upstream", required=True, type=Path)
    p.add_argument("--output", type=Path, default=ROOT / "build/8pm")
    args = p.parse_args()
    output = args.output.absolute()
    output.mkdir(parents=True, exist_ok=True)
    dest = output / f"8PM-MKW-{VERSION}"
    # Refuse to overwrite an earlier package build, including any user files.
    dest.mkdir()
    release = unpack_payload(args.upstream, dest)
    freeze(NAME, "portable_launch.py", dest / "payload", output / "freeze")
    freeze(NAME + " Setup", "portable_setup.py", dest, output / "freeze", setup=True)
    release["upstream_version"] = release["version"]
    release["version"] = VERSION
    release["files"][NAME + ".exe"] = sha(dest / "payload" / (NAME + ".exe"))
    release["8pm_source"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    (dest / "payload/release.json").write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(ROOT / "tools/release_docs/8PM-README.txt", dest / "README.txt")
    shutil.copy2(ROOT / "assets/8pm-logo.svg", dest / "8PM.svg")
    # Preserve original sources/notices and add the source of the new components.
    with (dest / "SOURCE.txt").open("a", encoding="utf-8") as source:
        source.write("\n8PM portable setup and launcher (GPLv3), version " + VERSION +
                     "\nhttps://github.com/The-Power-0/8PM-Mario-Kart-Wii/tree/" +
                     release["8pm_source"] + "\nOriginal binary payload: " + UPSTREAM_ASSET + "\n")
    shutil.copy2(ROOT / "LICENSE", dest / "LICENSES/8PM-GPL-3.0.txt")
    import PyInstaller
    from importlib.metadata import distribution
    py_license = Path(sys.base_prefix) / "LICENSE.txt"
    if py_license.exists():
        shutil.copy2(py_license, dest / "LICENSES/8PM-Python-LICENSE.txt")
    for f in distribution("pyinstaller").files or []:
        if f.name in {"COPYING.txt", "LICENSE.txt"}:
            src = Path(distribution("pyinstaller").locate_file(f))
            if src.is_file():
                shutil.copy2(src, dest / ("LICENSES/8PM-PyInstaller-" + f.name))
    # Smoke-test the actual frozen setup (no disc content or compilation).
    subprocess.run([str(dest / (NAME + " Setup.exe")), "--verify-payload"], check=True)
    archive = output / ARCHIVE
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        for f in sorted(dest.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(dest))
    (output / (ARCHIVE + ".sha256")).write_text(f"{sha(archive)}  {ARCHIVE}\n", encoding="ascii")
    print(f"Created {archive}")


if __name__ == "__main__":
    main()
