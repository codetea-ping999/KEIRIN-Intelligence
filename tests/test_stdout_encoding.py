"""Regression: `keirin-demo` / `keirin note` crashed with UnicodeEncodeError on Windows when
stdout was redirected (legacy cp932 code page cannot encode the ⚠ warning sign)."""

import os
import subprocess
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "data" / "templates"
LEGACY_STDIO = {**os.environ, "PYTHONIOENCODING": "cp932", "PYTHONUTF8": "0"}


def test_demo_survives_legacy_stdout_encoding():
    proc = subprocess.run(
        [sys.executable, "-m", "keirin_intelligence.demo"],
        capture_output=True, env=LEGACY_STDIO, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "⚠" in proc.stdout.decode("utf-8")


def test_note_is_written_to_stdout_as_utf8():
    proc = subprocess.run(
        [sys.executable, "-m", "keirin_intelligence.cli", "--data", str(TEMPLATES),
         "note", "EXAMPLE-0001"],
        capture_output=True, env=LEGACY_STDIO, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "架空 一郎" in proc.stdout.decode("utf-8")
