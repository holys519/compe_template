import csv
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TEST_DIR.parent / "scripts"))

from prepare_data import checked, prepare  # noqa: E402


class PrepareDataTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=checked(TEST_DIR))
        self.addCleanup(directory.cleanup)
        self.root = checked(Path(directory.name))
        self.raw = checked(self.root / "data/raw")
        self.raw.mkdir(parents=True)
        self.manifest = self.root / "data/manifest.json"
        self.eda = self.root / "data/interim/eda.json"

    def test_manifest_and_bounded_eda(self):
        train = b"id,label\n" + b"private-value, \n" * 1000 + b"ignored,yes\n"
        checked(self.raw / "train.csv").write_bytes(train)
        checked(self.raw / "test.csv").write_bytes(b"id,feature\na,1\n")
        checked(self.raw / "images").mkdir()
        checked(self.raw / "images/a.bin").write_bytes(b"\xff")
        self.assertEqual(prepare(self.root), 3)
        self.assertFalse(self.eda.exists())
        previous = self.manifest.stat().st_mtime_ns
        prepare(self.root, eda=True)
        self.assertEqual(self.manifest.stat().st_mtime_ns, previous)
        files = json.loads(self.manifest.read_bytes())["files"]
        self.assertEqual(files[0]["path"], "images/a.bin")
        self.assertEqual(files[2]["bytes"], len(train))
        self.assertEqual(files[2]["sha256"], hashlib.sha256(train).hexdigest())
        self.assertNotIn("private-value", self.eda.read_text())
        summary = json.loads(self.eda.read_bytes())
        self.assertEqual(summary["train_only"], ["label"])
        self.assertEqual(summary["test_only"], ["feature"])
        sample = summary["files"]["train.csv"]
        self.assertEqual(sample["missing"], {"id": 0, "label": 1000})
        self.assertEqual(sample["duplicate_rows"], 999)
        self.assertEqual(sample["sample_rows"], 1000)

    def test_changed_contents_need_explicit_refresh(self):
        path = checked(self.raw / "records.csv")
        path.write_bytes(b"id\n1\n")
        prepare(self.root, eda=True)
        outputs = (self.manifest.read_bytes(), self.eda.read_bytes())
        checked(path).write_bytes(b"id\n2\n")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            prepare(self.root, eda=True)
        self.assertEqual(outputs, (self.manifest.read_bytes(), self.eda.read_bytes()))
        prepare(self.root, eda=True, refresh=True)
        self.assertNotEqual(outputs[0], self.manifest.read_bytes())
        self.assertNotEqual(outputs[1], self.eda.read_bytes())

    def test_empty_and_invalid_inputs_publish_nothing(self):
        checked(self.raw / ".gitkeep").touch()
        with self.assertRaises(ValueError):
            prepare(self.root)
        for content in (b"", b"id\n", b"a,a\n1,2\n", b"a,b\n1\n", b"a\n\"x", b"\xff"):
            with self.subTest(content=content):
                checked(self.raw / "train.csv").write_bytes(content)
                with self.assertRaises((ValueError, csv.Error)):
                    prepare(self.root, eda=True)
                self.assertFalse(self.manifest.exists())
                self.assertFalse(self.eda.exists())

    def test_reject_linked_input(self):
        checked(self.raw / "linked").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            prepare(self.root)

    def test_reject_linked_output(self):
        checked(self.raw / "train.csv").write_bytes(b"id\n1\n")
        checked(self.eda.parent).symlink_to(self.raw, target_is_directory=True)
        with self.assertRaises(ValueError):
            prepare(self.root, eda=True)
        self.assertFalse((self.raw / "eda.json").exists())
