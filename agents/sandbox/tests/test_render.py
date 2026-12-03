import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import render_profile as rp  # noqa: E402

TMPL = "(version 1)\n(allow default)\n@DENY_RULES@\n"


class RenderTests(unittest.TestCase):
    def test_excluded_expands_tilde_and_includes_bases(self):
        paths = rp.excluded_paths("/Users/x")
        for p in ("/Users/x/.ssh", "/Users/x/.claude", "/Users/x/.claude.json",
                  "/Users/x/.config/gh", "/Users/x/.gemini"):
            self.assertIn(p, paths)
        self.assertTrue(all(p.startswith("/") and "~" not in p for p in paths))

    def test_repo_root_denies_local_crypto_only(self):
        paths = rp.excluded_paths("/Users/x", repo_root="/repo")
        self.assertIn("/repo/local/crypto", paths)
        # The rest of local/ (facts db, worker state) must stay readable.
        self.assertNotIn("/repo/local", paths)
        self.assertNotIn("/repo/local/agents", paths)
        # No repo-root given -> no repo exclusion added.
        self.assertNotIn("/repo/local/crypto", rp.excluded_paths("/Users/x"))

    def test_extra_excluded_merged_from_config(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config.toml")
            with open(cfg, "w") as f:
                f.write('[sandbox]\nextra_excluded = ["/opt/secret", "/Users/x/.ssh"]\n')
            paths = rp.excluded_paths("/Users/x", cfg)
            self.assertIn("/opt/secret", paths)
            self.assertEqual(len(paths), len(set(paths)))
            missing = rp.excluded_paths("/Users/x", os.path.join(d, "nope.toml"))
            self.assertEqual(missing, rp.excluded_paths("/Users/x"))

    def test_excluded_resolves_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            target = os.path.join(d, "target")
            link = os.path.join(d, "link")
            os.mkdir(target)
            os.symlink(target, link)
            home = os.path.join(d, "home")
            os.mkdir(home)
            cfg = os.path.join(d, "local.toml")
            with open(cfg, "w") as f:
                f.write('[sandbox]\nextra_excluded = ["%s"]\n' % link)
            paths = rp.excluded_paths(home, cfg)
            self.assertIn(target, paths)
            self.assertIn(link, paths)

    def test_excluded_rejects_relative_extra(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "local.toml")
            with open(cfg, "w") as f:
                f.write('[sandbox]\nextra_excluded = ["secrets"]\n')
            with self.assertRaises(ValueError):
                rp.excluded_paths(d, cfg)

    def test_base_defaults_cover_credential_stores(self):
        paths = rp.excluded_paths(home="/Users/x")
        for rel in (".claude", ".claude.json", ".ssh", ".config/gh", ".gemini",
                    ".aws", ".config/gcloud", ".netrc", ".git-credentials",
                    ".npmrc", ".docker", ".kube", ".zsh_history",
                    ".bash_history", "Library/Keychains"):
            self.assertIn("/Users/x/" + rel, paths)

    def test_deny_stanza_uses_subpath_not_literal(self):
        self.assertEqual(rp.deny_stanza("/Users/x/.ssh"),
                         '(deny file-read* file-write* (subpath "/Users/x/.ssh"))')

    def test_render_escapes_quote_and_backslash(self):
        out = rp.render(TMPL, ['/Users/x/a b"c\\d'])
        self.assertIn('(subpath "/Users/x/a b\\"c\\\\d")', out)
        self.assertIn("(version 1)", out)

    def test_render_rejects_relative_path(self):
        with self.assertRaises(ValueError):
            rp.render(TMPL, ["relative/dir"])

    def test_render_rejects_unexpanded_tilde(self):
        with self.assertRaises(ValueError):
            rp.render(TMPL, ["~/.ssh"])

    def test_render_one_stanza_per_path(self):
        paths = ["/a", "/b/c", "/d"]
        out = rp.render(TMPL, paths)
        lines = [l for l in out.splitlines() if l.startswith("(deny ")]
        self.assertEqual(len(lines), 3)
        self.assertTrue(all("(subpath " in l for l in lines))
        self.assertNotIn("@DENY_RULES@", out)


if __name__ == "__main__":
    unittest.main()
