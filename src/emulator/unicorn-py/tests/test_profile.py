"""Firmware-free checks (no image, no Unicorn): the profile loader and profile completeness."""
import ast
import glob
import os
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, HERE)
import fwprofile  # noqa: E402


def used_keys():
    """Every (module, NAME) the code reads via _P["NAME"] / list(_P["NAME"])."""
    out = set()
    for path in glob.glob(os.path.join(HERE, "*", "*.py")):
        rel = os.path.relpath(path, HERE)
        if rel.startswith(("tests", "local", ".venv")):
            continue
        mod = rel[:-3].replace(os.sep, ".")
        for node in ast.walk(ast.parse(open(path).read())):
            if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                    and node.value.id == "_P" and isinstance(node.slice, ast.Constant)):
                out.add((mod, node.slice.value))
    return out


class ProfileTests(unittest.TestCase):
    def test_every_key_the_code_reads_exists_in_the_default_profile(self):
        with open(fwprofile.DEFAULT, "rb") as fh:
            profile = tomllib.load(fh)
        keys = used_keys()
        self.assertGreater(len(keys), 50)
        missing = []
        for mod, name in sorted(keys):
            node = profile
            try:
                for part in mod.split("."):
                    node = node[part]
                node[name]
            except KeyError:
                missing.append(f"{mod}.{name}")
        self.assertEqual(missing, [])

    def test_no_unused_keys_in_default_profile(self):
        with open(fwprofile.DEFAULT, "rb") as fh:
            profile = tomllib.load(fh)
        used = used_keys()
        extra = [f"{m}.{k}" for m in ("harness.devices", "harness.memory", "harness.stubs",
                                       "targets.container", "targets.container_read",
                                       "targets.section_write", "targets.stream_table",
                                       "milestones.m1_copy", "milestones.m6_records",
                                       "milestones.m8_driver")
                 for k in _table(profile, m) if (m, k) not in used]
        self.assertEqual(extra, [])

    def test_arrays_become_tuples_and_override_works(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write('[a.b]\nX = 0x10\nY = [[1, 2], [3, "s"]]\n')
        self.addCleanup(os.unlink, f.name)
        old = os.environ.get("TR8S_PROFILE")
        os.environ["TR8S_PROFILE"] = f.name
        self.addCleanup(lambda: os.environ.pop("TR8S_PROFILE") if old is None
                        else os.environ.__setitem__("TR8S_PROFILE", old))
        t = fwprofile.module_profile("a.b")
        self.assertEqual(t["X"], 16)
        self.assertEqual(t["Y"], ((1, 2), (3, "s")))
        with self.assertRaises(KeyError):
            t["MISSING"]


def _table(profile, dotted):
    for part in dotted.split("."):
        profile = profile[part]
    return profile


if __name__ == "__main__":
    unittest.main()
