"""One zip of everything git does not hold or could not give back: data/, inbox/, assets/, backups/, reports/ and the CSVs.
    py scripts/backup_data.py [folder]      default: pl-dashboard-backups in your user folder, outside OneDrive
Holds client contacts: keep it private. Restore: unzip over the project folder. Old zips are never deleted."""
import os
import sys
import zipfile
from datetime import datetime

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKED = (".xlsx", ".xlsm", ".zip", ".gz", ".pdf", ".png")          # compressed already


def files(root):
    for d in ("data", "inbox", "assets", "backups", "reports"):
        for base, _, names in os.walk(os.path.join(root, d)):
            yield from (os.path.join(base, n) for n in names)
    yield from (os.path.join(root, n) for n in os.listdir(root) if n.endswith((".csv", ".xlsx", ".pdf")))


def backup(root, dest):
    """Returns (zip path, files in it). Written under another name first, so a run cut short never looks like a backup."""
    os.makedirs(dest, exist_ok=True)
    out = os.path.join(dest, f"pl-dashboard_{datetime.now():%Y%m%d_%H%M%S}.zip")
    n = 0
    with zipfile.ZipFile(out + ".part", "w", compresslevel=1) as z:
        for p in files(root):
            z.write(p, os.path.relpath(p, root), zipfile.ZIP_STORED if p.lower().endswith(PACKED) else zipfile.ZIP_DEFLATED)
            n += 1
    with zipfile.ZipFile(out + ".part") as z:
        bad = z.testzip()
    if bad:
        raise SystemExit(f"backup is damaged at {bad}; not kept as a backup: {out}.part")
    os.replace(out + ".part", out)
    return out, n


if __name__ == "__main__":
    path, count = backup(HERE, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser("~"), "pl-dashboard-backups"))
    print(f"{count:,} files, {os.path.getsize(path) / 1e9:.2f} GB, checked: {path}")
