"""Exercise the SSH reader against a temporary Linux home, without using SSH."""

import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from coder.config import asset

if os.name != "posix":
    pytest.skip("The remote SSH helper targets POSIX servers.", allow_module_level=True)

run = runpy.run_path(str(asset("reader.py")))["run"]


class Projects(unittest.TestCase):
    def test_project_listing(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"HOME": root}):
            home = Path(root)
            allowed = home / "A project"
            allowed.mkdir()
            for name in ("Zebra", ".hidden", "node_modules", ".ssh", "tokens"):
                (home / name).mkdir()
            (home / "link").symlink_to(allowed, target_is_directory=True)
            (home / "notes.txt").write_text("outside")
            (allowed / "test.py").write_text("content")
            (allowed / "linked.py").symlink_to(home / "notes.txt")
            self.assertEqual(run({"op": "projects"}), ["A project", "Zebra"])
            self.assertEqual(
                run({"op": "tree", "root": allowed.name})["items"],
                [{"dir": False, "name": "test.py", "rel": "test.py"}],
            )
            self.assertEqual(
                run({"op": "file", "root": allowed.name, "rel": "test.py"})["text"], "content"
            )
            for req in [
                {"op": "tree", "root": ""},
                {"op": "file", "root": allowed.name, "rel": "linked.py"},
                {"op": "tree", "root": "link"},
                {"op": "write", "root": allowed.name},
            ]:
                with self.assertRaises((ValueError, OSError)):
                    run(req)
            self.assertEqual((home / "notes.txt").read_text(), "outside")


if __name__ == "__main__":
    unittest.main()
