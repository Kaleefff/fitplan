"""scripts/check_prod_env.sh requires the application roles (M1; setup.md "Database roles").

Each case writes a production env file and a tls/ folder into tmp_path (outside the
repository, as the script demands) and runs the script with bash: Git Bash on Windows,
the system bash elsewhere.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "check_prod_env.sh"

VALID = {
    "POSTGRES_DB": "fitplan",
    "POSTGRES_USER": "fitplan",
    "POSTGRES_PASSWORD": "owner-pg-secret",
    "MONGO_USER": "fitplan",
    "MONGO_PASSWORD": "owner-mongo-secret",
    "POSTGRES_APP_USER": "fitplan_app",
    "POSTGRES_APP_PASSWORD": "app-pg-secret",
    "MONGO_APP_USER": "fitplan_app",
    "MONGO_APP_PASSWORD": "app-mongo-secret",
    "JWT_SECRET": "j" * 48,
    "GEMINI_API_KEY": "not-a-real-key",
}
SECRETS = [VALID[name] for name in VALID if "PASSWORD" in name] + [VALID["JWT_SECRET"]]


def _bash() -> str:
    found = shutil.which("bash")
    # C:\Windows\System32\bash.exe is WSL, which cannot read these Windows paths
    if found is None or "system32" in found.lower():
        git = shutil.which("git")
        candidate = Path(git).parents[1] / "bin" / "bash.exe" if git else None
        found = str(candidate) if candidate and candidate.exists() else None
    if found is None:
        pytest.skip("bash is not installed")
    return found


def _check(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    (tmp_path / "tls").mkdir(exist_ok=True)
    for name in ("fullchain.pem", "privkey.pem"):
        (tmp_path / "tls" / name).write_text("dummy\n", encoding="utf-8")
    env_file = tmp_path / "prod.env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    return subprocess.run(
        [_bash(), SCRIPT.as_posix(), env_file.as_posix()],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _assert_no_secret(result: subprocess.CompletedProcess[str]) -> None:
    output = result.stdout + result.stderr
    assert not [secret for secret in SECRETS if secret in output]


def test_a_complete_env_file_passes(tmp_path):
    result = _check(tmp_path, VALID)

    assert result.returncode == 0, result.stderr
    assert "check_prod_env: OK" in result.stdout
    _assert_no_secret(result)


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("POSTGRES_APP_USER", None, "POSTGRES_APP_USER is empty"),
        ("MONGO_APP_USER", "", "MONGO_APP_USER is empty"),
        ("POSTGRES_APP_PASSWORD", None, "POSTGRES_APP_PASSWORD is empty or the"),
        ("MONGO_APP_PASSWORD", "X", "MONGO_APP_PASSWORD is empty or the"),
        ("POSTGRES_APP_USER", "fitplan", "POSTGRES_APP_USER is the same as POSTGRES_USER"),
        ("MONGO_APP_USER", "fitplan", "MONGO_APP_USER is the same as MONGO_USER"),
        (
            "POSTGRES_APP_PASSWORD",
            VALID["POSTGRES_PASSWORD"],
            "POSTGRES_APP_PASSWORD is the same as POSTGRES_PASSWORD",
        ),
        (
            "MONGO_APP_PASSWORD",
            VALID["POSTGRES_PASSWORD"],
            "MONGO_APP_PASSWORD is the same as POSTGRES_PASSWORD",
        ),
        (
            "MONGO_APP_PASSWORD",
            VALID["MONGO_PASSWORD"],
            "MONGO_APP_PASSWORD is the same as MONGO_PASSWORD",
        ),
    ],
)
def test_the_application_roles_are_required(tmp_path, name, value, message):
    env = {k: v for k, v in VALID.items() if k != name}
    if value is not None:
        env[name] = value
    result = _check(tmp_path, env)

    assert result.returncode == 1
    assert f"check_prod_env: FAIL: {message}" in result.stderr
    _assert_no_secret(result)
