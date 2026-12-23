"""Every module.name the app uses must exist: a renamed function with a caller left behind breaks a page only when it is opened."""
import ast
import glob
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def defined(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.add(n.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, ast.Global):
            out |= set(n.names)
    return out


def missing(trees):
    """[(file, line, module.name)] for names used from the repo's own modules that those modules do not have."""
    mods = {f[:-3].replace(os.sep, "."): defined(t) for f, t in trees.items() if not f.startswith(("scripts", "tests"))}
    bad = []
    for f, t in trees.items():
        alias = {}
        for n in ast.walk(t):
            if isinstance(n, ast.Import):
                alias.update({a.asname or a.name: a.name for a in n.names if a.name in mods})
            elif isinstance(n, ast.ImportFrom) and n.module:
                for a in n.names:
                    if f"{n.module}.{a.name}" in mods:
                        alias[a.asname or a.name] = f"{n.module}.{a.name}"
                    elif n.module in mods and a.name != "*" and a.name not in mods[n.module]:
                        bad.append((f, n.lineno, f"{n.module}.{a.name}"))
        for n in ast.walk(t):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in alias:
                mod = alias[n.value.id]
                if not n.attr.startswith("__") and n.attr not in mods[mod]:
                    bad.append((f, n.lineno, f"{mod}.{n.attr}"))
    return bad


class Names(unittest.TestCase):
    def test_the_check_finds_a_missing_name(self):
        t = {"a.py": ast.parse("def x(): pass"), "b.py": ast.parse("import a as A\nA.x()\nA.gone()")}
        self.assertEqual(missing(t), [("b.py", 3, "a.gone")])

    def test_every_name_used_from_our_own_modules_exists(self):
        trees = {}
        for f in [f for d in ("", "providers", "scripts", "tests") for f in glob.glob(os.path.join(ROOT, d, "*.py"))]:
            with open(f, encoding="utf-8") as fh:
                trees[os.path.relpath(f, ROOT)] = ast.parse(fh.read())
        self.assertGreater(len(trees), 50)
        self.assertEqual(missing(trees), [])


if __name__ == "__main__":
    unittest.main()
