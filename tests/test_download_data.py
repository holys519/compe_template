import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

TEST_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TEST_DIR.parent / "scripts"))

from download_data import checked, download  # noqa: E402


class DownloadDataTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=checked(TEST_DIR))
        self.addCleanup(directory.cleanup)
        self.root = checked(Path(directory.name))
        self.raw = checked(self.root / "data/raw")
        self.raw.mkdir(parents=True)
        self.run = self.enterContext(patch("download_data.subprocess.run"))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_plain_and_single_csv_zip(self):
        def cli(command, *, env, **kwargs):
            self.assertEqual(
                command[:6], ["kaggle", "competitions", "download", "-c", "demo", "-f"]
            )
            self.assertEqual(env["KAGGLE_CONFIG_DIR"], str(self.root / ".kaggle"))
            for key in ("HOME", "TMPDIR", "XDG_CACHE_HOME"):
                self.assertTrue(Path(env[key]).is_relative_to(self.root))
            path = checked(Path(command[-1]) / command[6])
            if path.name == "train.csv":
                path.write_bytes(b"id\n1\n")
            else:
                with ZipFile(checked(path.with_suffix(".csv.zip")), "x") as zipped:
                    zipped.writestr(path.name, b"id\n2\n")

        self.run.side_effect = cli
        download(self.root, "demo", ["train.csv", "test.csv"])
        self.assertEqual((self.raw / "test.csv").read_bytes(), b"id\n2\n")
        with self.assertRaises(ValueError):
            download(self.root, "demo", ["train.csv"])
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual((self.raw / "train.csv").read_bytes(), b"id\n1\n")
        self.assertEqual(list(self.raw.parent.iterdir()), [self.raw])

    def test_reject_inputs_before_cli(self):
        for name in ("../t.csv", "a/b.csv", "--help.csv", "train.zip", "t;ls.csv"):
            with self.assertRaises(ValueError):
                download(self.root, "demo", [name])
        with self.assertRaises(ValueError):
            download(self.root, "--help", ["data.csv"])
        with self.assertRaises(ValueError):
            download(self.root, "demo", ["data.csv", "data.csv"])
        with patch.dict(os.environ, KAGGLE_CONFIG_DIR=str(self.root.parent)):
            with self.assertRaises(ValueError):
                download(self.root, "demo", ["data.csv"])
        checked(self.root / ".kaggle").symlink_to(self.raw, target_is_directory=True)
        with self.assertRaises(ValueError):
            download(self.root, "demo", ["data.csv"])
        self.run.assert_not_called()

    def test_failed_batch_never_publishes_partial_or_invalid_data(self):
        def cli(command, **kwargs):
            path = checked(Path(command[-1]) / command[6])
            if path.name == "train.csv":
                path.write_bytes(b"id\n1\n")
            elif path.name == "archive.csv":
                with ZipFile(checked(path.with_suffix(".csv.zip")), "x") as zipped:
                    zipped.writestr("../archive.csv", b"id\n2\n")
            elif path.name == "invalid.csv":
                path.write_bytes(b"id\n1\nwrong,width\n")
            else:
                path.write_bytes(b"incomplete")
                raise subprocess.CalledProcessError(1, command)

        self.run.side_effect = cli
        for name in ("archive.csv", "invalid.csv", "failed.csv"):
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                download(self.root, "demo", ["train.csv", name])
            self.assertFalse(list(self.raw.iterdir()))
            self.assertEqual(list(self.raw.parent.iterdir()), [self.raw])
