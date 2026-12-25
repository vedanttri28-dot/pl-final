"""A backup must give back the same bytes, private and nested files included.  py -m unittest tests.test_backup"""
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts.backup_data import backup  # noqa: E402


class Backup(unittest.TestCase):
    def test_round_trip(self):
        want = {"data/x/2026-11/raw/a.xlsx": b"raw", "inbox/x/b.xls": b"in", "assets/call_log.csv": b"id\n1\n", "x_data.csv": b"a,b\n"}
        with tempfile.TemporaryDirectory() as t:
            root, dest = os.path.join(t, "app"), os.path.join(t, "out")
            for p, b in want.items():
                os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
                with open(os.path.join(root, p), "wb") as f:
                    f.write(b)
            path, n = backup(root, dest)
            with zipfile.ZipFile(path) as z:
                self.assertEqual({i: z.read(i) for i in z.namelist()}, want)
            self.assertEqual((n, os.listdir(dest)), (4, [os.path.basename(path)]))


if __name__ == "__main__":
    unittest.main()
