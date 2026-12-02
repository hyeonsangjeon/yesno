"""Repository hygiene & legacy bug regression tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from yesno.cli import _build_parser

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_legacy_preaudit_bugs_are_completely_removed() -> None:
    assert not (REPO_ROOT / "counts.txt").exists()
    assert not (REPO_ROOT / "static" / "example" / "animation.gif").exists()

    targets = [REPO_ROOT / "main.py", *(REPO_ROOT / "src" / "yesno").glob("*.py")]
    for path in targets:
        content = path.read_text(encoding="utf-8")
        assert "aimltfcadmin" not in content, f"Hardcoded admin path found in {path}"
        assert "debug=True" not in content, f"Werkzeug debug=True found in {path}"
        assert "CACHE_TYPE" not in content, f"Legacy Flask-Caching config found in {path}"


def test_cli_defaults_bind_loopback_only() -> None:
    parser = _build_parser()
    serve_args = parser.parse_args(["serve"])
    assert serve_args.host == "127.0.0.1"
    assert serve_args.timeout == 60.0

    poll_args = parser.parse_args(["poll"])
    assert poll_args.host == "127.0.0.1"


def test_main_py_shim_and_audit_cli(tmp_path: Path) -> None:
    proc_help = subprocess.run(
        [sys.executable, str(REPO_ROOT / "main.py"), "--help"],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert proc_help.returncode == 0
    assert "yesno" in proc_help.stdout

    audit_file = tmp_path / "audit.jsonl"
    audit_file.write_text(
        json.dumps(
            {
                "ts": "2026-12-02T00:00:00Z",
                "event": "approval_decided",
                "decision": "denied",
                "command": "rm -rf /",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    proc_audit = subprocess.run(
        [sys.executable, "-m", "yesno", "audit", "--audit-log", str(audit_file), "--json"],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert proc_audit.returncode == 0
    entries = json.loads(proc_audit.stdout)
    assert len(entries) == 1
    assert entries[0]["decision"] == "denied"
