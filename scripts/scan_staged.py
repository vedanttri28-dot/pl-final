"""Nothing private may be in what is about to be committed: this repository can be read by anyone. Exits 1 and says where if it is. Run after git add:
    py scripts/scan_staged.py
"""
import gzip
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the wording is spelled in pieces so this file does not find itself
SECRET = re.compile(r"gh[pousr]_\w{20,}|sk-[\w-]{20,}|AKIA\w{16}|(api[_-]?key|secret|password)\s*=\s*['\"][^'\"]{6,}|C:[/\\]+Users[/\\]", re.I)
OURS = re.compile(r"\b(our|my|the user's|pl's) " + r"clients? (list|sheet|are|is|include)|relationship " + r"manager:", re.I)
FILES = re.compile(r"client_contacts|call_log\.csv|^pl_coverage.*\.csv|assets/(calls_log|pl_rating_log|research_notes|update_log)|/added/|secrets\.toml|\.env$|settings\.local|(^|/)inbox/", re.I)


def private_words():
    """Emails and phone numbers in the private contact files on this computer, when they are here."""
    out = set()
    for f in ("client_contacts.csv", "client_contacts_check.csv", "call_log.csv"):
        p = os.path.join(HERE, "assets", f)
        if os.path.exists(p):
            t = open(p, encoding="utf-8", errors="replace").read()
            out |= set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", t)) | set(re.findall(r"\b[6-9]\d{9}\b", t))
    return out


def look(name, blob, words=()):
    """What is wrong with one file, as [text]."""
    if FILES.search(name):
        return ["a private file"]
    if name.endswith(".gz"):
        blob = gzip.decompress(blob)
    if b"\0" in blob[:2000]:
        return []
    t = blob.decode("utf-8", "replace")
    bad = [f"line {t.count(chr(10), 0, m.start()) + 1}: {m.group()[:12]}…" for r in (SECRET, OURS) for m in r.finditer(t)]
    return bad + ["a private contact"] * any(w in t for w in words)


def main():
    git = lambda *a: subprocess.run(["git", *a], cwd=HERE, capture_output=True).stdout
    names = [n for n in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode("utf-8").split("\0") if n]
    words, found = private_words(), 0
    for n in names:
        for b in look(n, git("show", f":{n}"), words):
            found += 1
            print(f"{n}: {b}")
    print(f"{len(names)} files read, {found} problems")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
