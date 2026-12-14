from tools.maintenance.audit import _detect_revisions
from tools.verify.core import run_verify
from tools.user_profile.write import write_user_profile
from tests.unit.steward_test_support import first_write_payload


def test_user_profile_verify(isolated_data_dir):
    def check():
        return next(c for c in run_verify()["checks"] if c["name"] == "user_profile_file")

    assert check()["count"] == 0
    lines = [f"- {i:08x} fact ⤷ - ⤷ inferred" for i in range(81)]
    body = "\n".join(["## identity", "## preferences", "## wellbeing", "## focus", *lines])
    assert write_user_profile(first_write_payload(body))["success"]
    assert check()["status"] == "ok"
    path = isolated_data_dir / "user_profile.md"
    path.write_bytes(path.read_bytes() + b"broken line\n")
    assert any("stray_line" in issue for issue in check()["issues"])
    path.write_bytes(b"\xff")
    assert check()["status"] == "warning"


def test_user_profile_revision_audit(isolated_data_dir):
    revisions = isolated_data_dir / ".revisions"
    revisions.mkdir()
    for name in (
        "user_profile.rev1.md",
        "user_profile.rev1.123456789abc.md",
        ".user-profile-revision-crash.tmp",
    ):
        (revisions / name).touch()
    (isolated_data_dir / ".user-profile-crash.tmp").touch()
    assert {issue["evidence"][0]["path"] for issue in _detect_revisions(isolated_data_dir)} == {
        ".user-profile-crash.tmp",
        ".revisions/.user-profile-revision-crash.tmp",
    }
