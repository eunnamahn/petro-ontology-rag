"""Run the demo screen the way a hosted copy does: its requirements file only, the package not installed.

  python -m venv /tmp/hosted
  /tmp/hosted/bin/pip install -r src/petropi/demo/requirements.txt
  /tmp/hosted/bin/python scripts/check_hosted_demo.py

Streamlit Community Cloud installs src/petropi/demo/requirements.txt and runs app.py from a checkout.
This script stops if the package can be imported before the screen starts, because then the
environment is not the hosted one. It runs the screen without a browser for four outcomes, then starts
the real server once and reads its health address. It asks the model view nothing, so it cannot call a
paid API.
"""

from __future__ import annotations

import importlib.util
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "petropi" / "demo" / "app.py"


def screen_checks() -> list[str]:
    """What a first visitor sees: a computed value, a question back, a refusal, the recorded runs of the
    agent in place of the live one, and the equations."""
    from streamlit.testing.v1 import AppTest

    def values(elements) -> list[str]:
        return [e.value for e in elements]

    def run(target):  # the screen itself, or one of its widgets after a change
        after = target.run()
        assert not after.exception, [e.value for e in after.exception]
        return after

    app = run(AppTest.from_file(str(APP), default_timeout=90))
    assert values(app.success) == ["Every check passed."], values(app.success)
    (shown,) = values(app.metric)
    assert re.fullmatch(r"\d+\.\d+ STB/day/psi", shown), shown
    done = [f"computed: {shown}"]

    run(app.selectbox(key="example").select("Skin factor not stated"))
    assert values(app.warning) == ["No number yet. Please state: S (skin factor)."], values(app.warning)
    assert not app.metric
    done.append("missing value: asked for, no number")

    run(app.selectbox(key="example").select("Transient flow"))
    assert len(app.error) == 1 and not app.metric, values(app.error)
    done.append("outside every equation: refused, no number")

    off = [i for i in values(app.info) if i.startswith("This view is off. ")]
    assert off and "ask" not in [b.key for b in app.button], values(app.info)
    done.append(f"model view: {off[0]}")

    assert "**Recorded runs**" in [m.value for m in app.markdown] and app.chat_message
    done.append("recorded runs replayed without a key: "
                f"{len(app.chat_message)} messages in the conversation it opens on")

    catalog = next(d.value for d in app.dataframe if "Source status" in d.value.columns)
    assert len(catalog) == 6, len(catalog)
    done.append(f"equations listed from the ontology: {len(catalog)}")
    return done


def server_check(wait: float = 90.0) -> str:
    """Start `streamlit run` as a hosted copy would and read the health address and the page."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", str(APP), "--server.headless", "true",
         "--server.address", "127.0.0.1", "--server.port", str(port)],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.monotonic() + wait
        while True:
            if server.poll() is not None:
                raise RuntimeError(f"the server stopped:\n{server.stdout.read()}")
            try:
                with urllib.request.urlopen(f"{base}/_stcore/health", timeout=5) as reply:
                    if reply.read().decode().strip() == "ok":
                        break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError(f"no health reply within {wait:.0f} s")
            time.sleep(0.5)
        with urllib.request.urlopen(base, timeout=10) as reply:
            page = reply.read().decode()
        assert reply.status == 200 and "<html" in page.lower(), reply.status
        return f"server: health ok, page served ({len(page)} bytes)"
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()


def main() -> int:
    if importlib.util.find_spec("petropi") is not None:
        print("petropi can be imported here, so this is not the hosted environment. Use an environment "
              "that has only src/petropi/demo/requirements.txt installed.")
        return 2
    os.environ.pop("ANTHROPIC_API_KEY", None)
    os.chdir(ROOT)  # the screen reads .streamlit/config.toml from the directory it is started in
    lines = [f"python {sys.version.split()[0]}", *screen_checks(), server_check()]
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
