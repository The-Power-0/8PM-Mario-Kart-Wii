"""No disc/game assets needed: these tests exercise path and update mechanics."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from portable_paths import (OWNER_FILE, EDITION_FILE, atomic_json, own_root,
                            guarded, root_lock, short_drive, install_signature)
from portable_setup_common import expected_paths, validate_paths, restore_player_data, publish_edition


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="8pm-tests-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Install With Spaces"
        own_root(self.root, create=True)

    def edition(self, name, edition="mkw"):
        folder = self.root / name
        for value in expected_paths(edition).values():
            target = folder / "UserData" / value
            (folder / "UserData").mkdir(parents=True, exist_ok=True)
            target.mkdir(parents=True, exist_ok=True)
        cfg = folder / "UserData/Config.toml"
        cfg.write_text("[paths]\n" + "\n".join(f'{key} = "{value}"' for key, value in expected_paths(edition).items()) +
                       "\n[video]\nfullscreen = true\n", encoding="utf-8")
        atomic_json(folder / EDITION_FILE, {"edition": edition})
        return folder

    def test_root_existing_unowned_folder_rejected(self):
        unrelated = Path(self.temp.name) / "unowned"
        unrelated.mkdir()
        (unrelated / "keep.txt").write_text("do not touch")
        with self.assertRaises(ValueError):
            own_root(unrelated, create=True)
        self.assertEqual((unrelated / "keep.txt").read_text(), "do not touch")

    def test_escape_rejected(self):
        with self.assertRaises(ValueError):
            guarded(self.root, self.root / ".." / "file.txt")

    def test_relative_paths_survive_move(self):
        edition = self.edition("mkw")
        validate_paths(edition, "mkw")
        new_root = self.root.with_name("Relocated [8PM]")
        self.root.rename(new_root)
        own_root(new_root)
        validate_paths(new_root / "mkw", "mkw")

    def test_absolute_path_rejected(self):
        edition = self.edition("mkw")
        cfg = edition / "UserData/Config.toml"
        cfg.write_text(cfg.read_text().replace("../Install/GameAssets/DATA", str(edition).replace("\\", "/")))
        with self.assertRaises(ValueError):
            validate_paths(edition, "mkw")

    def test_update_preserves_nested_saves_and_settings(self):
        old, stage = self.edition("mkw"), self.edition("s-test")
        for rel in ("UserData/NAND/title/save.bin", "UserData/ControllerProfiles/P8.toml",
                    "Pack/riivolution/save/rr/rksys.dat", "Install/RetroRewind/config/options.ini"):
            path = old / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"original")
        restore_player_data(old, stage, "mkw")
        previous = publish_edition(self.root, stage, "mkw")
        self.assertTrue(previous.is_dir())
        for rel in ("UserData/NAND/title/save.bin", "UserData/ControllerProfiles/P8.toml",
                    "Pack/riivolution/save/rr/rksys.dat", "Install/RetroRewind/config/options.ini"):
            self.assertEqual((self.root / "mkw" / rel).read_bytes(), b"original")
            self.assertEqual((previous / rel).read_bytes(), b"original")
        validate_paths(self.root / "mkw", "mkw")

    @unittest.skipUnless(sys.platform == "win32", "Windows SUBST test")
    def test_windows_short_drive_and_cleanup(self):
        long_root = self.root / ("nested path " * 8).strip() / ("another folder " * 5).strip()
        long_root.mkdir(parents=True)
        with root_lock(self.root), short_drive(long_root) as alias:
            short_file = alias / ("build" * 20) / ("cache" * 20) / "sample.txt"
            short_file.parent.mkdir(parents=True)
            short_file.write_text("long physical path")
            self.assertGreater(len(str(long_root / short_file.relative_to(alias))), 260)
            self.assertEqual(short_file.read_text(), "long physical path")
            self.assertTrue(os.path.samefile(alias, long_root))
            short_file.unlink()
            short_file.parent.rmdir()
            short_file.parent.parent.rmdir()
        self.assertFalse(alias.exists())


if __name__ == "__main__":
    unittest.main()
