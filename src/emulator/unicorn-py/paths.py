"""Where the harness finds its BYO inputs and writes its outputs. Everything is overridable.

    TR8S_IMAGE         the application image to run (default: the registered product
                       artifacts/out/tr8s_sys_v300/app.arm.bin)
    TR8S_LOCAL         your private fixtures root (default: <repo>/local, gitignored)
    TR8S_EMU_OUT       where captures are written (default: <TR8S_LOCAL>/emulator-out)
    TR8S_ARTIFACTS_DIR the artifacts directory (default: <repo>/artifacts)
"""
import os

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
ARTIFACTS = os.environ.get("TR8S_ARTIFACTS_DIR") or os.path.join(REPO, "artifacts")
LOCAL = os.environ.get("TR8S_LOCAL") or os.path.join(REPO, "local")
OUT_DIR = os.environ.get("TR8S_EMU_OUT") or os.path.join(LOCAL, "emulator-out")
IMAGE = os.environ.get("TR8S_IMAGE") or os.path.join(
    ARTIFACTS, "out", "tr8s_sys_v300", "app.arm.bin")

# Your own device exports, used as reference data by m4 / m6.
EXPORT_PATTERN = os.path.join(LOCAL, "exported", "pattern", "tr8s_ptn.t8p")
EXPORT_LIVE = os.path.join(LOCAL, "exported", "live-2026-11-25", "0r8s_ptn.t8p")
EXPORT_LIVE_2 = os.path.join(LOCAL, "exported", "live-2026-11-25", "3r8s_ptn.t8p")


def ensure_out():
    os.makedirs(OUT_DIR, exist_ok=True)
    return OUT_DIR
