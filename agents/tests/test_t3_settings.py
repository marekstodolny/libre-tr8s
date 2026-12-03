import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import render_t3_settings as r  # noqa: E402

TEMPLATE = (Path(__file__).resolve().parent.parent / "t3" / "settings.json.in").read_text()


class T3SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wrapper = os.path.realpath(os.path.join(self.tmp.name, "opencode-worker"))
        Path(self.wrapper).write_text("#!/bin/sh\n")
        os.chmod(self.wrapper, 0o755)
        self.kw = dict(wrapper_path=self.wrapper, workflows_dir="/w", agents_home="/h")

    def d(self):
        return json.loads(r.render(TEMPLATE, **self.kw))

    def test_render_substitutes_and_parses(self):
        d = self.d()
        self.assertEqual(d["providerInstances"]["opencode"]["config"]["binaryPath"], self.wrapper)

    def test_browser_and_tunnel_disabled(self):
        d = self.d()
        self.assertIs(d["enableAgentBrowserAccess"], False)
        self.assertIs(d["enablePreviewTunnel"], False)

    def test_workflows_enabled_and_no_mcp(self):
        d = self.d()
        self.assertIs(d["workflowsEnabled"], True)
        self.assertNotIn("mcpServers", d)

    def test_author_provider_env_set(self):
        env = self.d()["providerInstances"]["opencode"]["config"]["environment"]
        self.assertEqual(env["FACTS_AUTHOR_PROVIDER"], "opencode")

    def test_render_rejects_relative_wrapper(self):
        with self.assertRaises(ValueError):
            r.render(TEMPLATE, **{**self.kw, "wrapper_path": "rel/opencode-worker"})

    def test_render_rejects_nonexecutable_wrapper(self):
        p = os.path.join(self.tmp.name, "plain")
        Path(p).write_text("x")
        os.chmod(p, 0o644)
        with self.assertRaises(ValueError):
            r.render(TEMPLATE, **{**self.kw, "wrapper_path": p})

    def test_settings_dict_default_template(self):
        self.assertEqual(r.settings_dict(**self.kw)["workflowsEnabled"], True)

    def test_main_writes_valid_json(self):
        out = os.path.join(self.tmp.name, "s.json")
        rc = r.main(["render", "--wrapper", self.wrapper, "--workflows", "/w",
                     "--agents-home", "/h", "-o", out])
        self.assertEqual(rc, 0)
        json.loads(Path(out).read_text())


if __name__ == "__main__":
    unittest.main()
