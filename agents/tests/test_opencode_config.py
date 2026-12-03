import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from render_opencode_config import config_dict, load_rea, main  # noqa: E402

AGENTS = Path(__file__).resolve().parent.parent


class OpencodeConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def cfg(self, text):
        p = Path(self.tmp.name) / "config.toml"
        p.write_text(text)
        return str(p)

    def test_config_dict_has_rea_local_server(self):
        d = config_dict(rea_command=["node", "/x/rea", "mcp"],
                        rea_env={"GHIDRA_INSTALL_DIR": "/g"}, model="deepseek/deepseek-flash")
        s = d["mcp"]["servers"]["rea"]
        self.assertEqual(s["type"], "local")
        self.assertEqual(s["command"], ["node", "/x/rea", "mcp"])
        self.assertEqual(s["environment"], {"GHIDRA_INSTALL_DIR": "/g"})
        self.assertIs(s["disabled"], False)

    def test_config_dict_sets_model_and_scoped_instructions(self):
        d = config_dict(rea_command=["r"], rea_env={}, model="deepseek/deepseek-flash")
        self.assertEqual(d["model"], "deepseek/deepseek-flash")
        self.assertEqual(d["instructions"], ["AGENTS.md"])
        self.assertEqual(d["$schema"], "https://opencode.ai/config.json")

    def test_config_dict_never_embeds_apikey(self):
        d = config_dict(rea_command=["r"], rea_env={}, model="m")
        self.assertNotIn("provider", d)
        self.assertNotIn("apiKey", json.dumps(d))

    def test_render_fails_on_empty_rea_command(self):
        with self.assertRaises(ValueError):
            config_dict(rea_command=[], rea_env={}, model="m")

    def test_render_fails_on_bad_inputs(self):
        with self.assertRaises(ValueError):
            config_dict(rea_command=["r", 1], rea_env={}, model="m")
        with self.assertRaises(ValueError):
            config_dict(rea_command=["r"], rea_env={}, model="")

    def test_load_rea_reads_command_and_env(self):
        p = self.cfg('[rea]\ncommand = ["node","/x/rea","mcp"]\n[rea.env]\nGHIDRA_INSTALL_DIR = "/g"\n')
        cmd, env = load_rea(p)
        self.assertEqual(cmd, ["node", "/x/rea", "mcp"])
        self.assertEqual(env, {"GHIDRA_INSTALL_DIR": "/g"})

    def test_load_rea_missing_section_raises(self):
        with self.assertRaises(ValueError):
            load_rea(self.cfg("[pipeline]\nport = 1\n"))

    def test_main_writes_valid_json(self):
        p = self.cfg('[rea]\ncommand = ["node","/x/rea","mcp"]\n')
        out = str(Path(self.tmp.name) / "o.json")
        self.assertEqual(main(["render", "--config", p, "--model", "deepseek/deepseek-flash", "-o", out]), 0)
        self.assertIn("rea", json.loads(Path(out).read_text())["mcp"]["servers"])

    def test_load_rea_empty_command_raises(self):
        with self.assertRaises(ValueError):
            load_rea(self.cfg("[rea]\ncommand = []\n"))

    def test_rendered_uses_only_environment_and_disabled_keys(self):
        p = self.cfg('[rea]\ncommand = ["r"]\n')
        out = str(Path(self.tmp.name) / "o.json")
        main(["render", "--config", p, "-o", out])
        s = json.loads(Path(out).read_text())["mcp"]["servers"]["rea"]
        self.assertNotIn("env", s)
        self.assertNotIn("enabled", s)
        self.assertIn("environment", s)
        self.assertIn("disabled", s)

    def test_main_fails_on_missing_rea(self):
        self.assertEqual(main(["render", "--config", self.cfg("[pipeline]\n")]), 1)

    def test_example_rea_is_placeholder(self):
        txt = (AGENTS / "config.example.toml").read_text()
        self.assertIn("[rea]", txt)
        self.assertIn("[worker]", txt)
        self.assertNotIn("/Users/", txt)
        self.assertNotIn(".npm/_npx", txt)

    def test_example_renders(self):
        cmd, env = load_rea(str(AGENTS / "config.example.toml"))
        self.assertTrue(cmd)


if __name__ == "__main__":
    unittest.main()
