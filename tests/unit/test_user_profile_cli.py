import json
import subprocess
import sys


def test_user_profile_cli_round_trip(isolated_data_dir, tmp_path):
    def call(*args):
        return subprocess.run(
            [sys.executable, "-m", "tools", "user-profile", *args], capture_output=True, check=True
        ).stdout

    assert b"--view session" in call("show", "--help")
    body = "## identity\n## preferences\n## wellbeing\n## focus"
    payload = tmp_path / "payload.json"
    payload.write_text(
        json.dumps({"text": body, "expected_sha256": None, "withdrawn": []}), encoding="utf-8"
    )
    assert json.loads(call("write", "--data-file", str(payload)))["revision"] == 1
    assert json.loads(call("show", "--view", "session"))["exists"]
