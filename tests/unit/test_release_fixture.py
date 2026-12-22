"""Release CI must construct and validate an ephemeral authenticated fixture."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tools" / "release" / "ci_fixture.py"
CHECK_CONFIG = ROOT / "tools" / "release" / "check_config.py"
COMPOSE = ROOT / "compose.release.yaml"


def create_fixture(path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(FIXTURE), "--output", str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def change_env(path: Path, name: str, value: str | None) -> Path:
    changed = path.with_name(f"{path.stem}-{name.lower()}{path.suffix}")
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{name}="):
            if value is not None:
                rendered = f"{name}='{value}'" if name == "COURSE_RAG_USERS" else f"{name}={value}"
                lines.append(rendered)
            continue
        lines.append(line)
    changed.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def check_release_config(env_file: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK_CONFIG), "--env-file", str(env_file)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def compose_config(env_file: Path, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "compose", "--env-file", str(env_file), "-f", str(COMPOSE), "config", *options],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_fixture_is_random_private_and_uses_pbkdf2_users(tmp_path):
    env_file = tmp_path / "enterprise-release.env"
    create_fixture(env_file)

    assert env_file.stat().st_mode & 0o777 == 0o600
    values = dict(
        line.split("=", 1)
        for line in env_file.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    )
    assert "COURSE_RAG_TOKEN" not in values
    assert len(values["COURSE_RAG_AUTH_SECRET"]) == 64
    assert values["COURSE_RAG_USERS"].startswith("'")
    users = json.loads(values["COURSE_RAG_USERS"][1:-1])
    record = users["ci-admin"]
    assert record["role"] == "admin"
    algorithm, iterations, salt, digest = record["password_hash"].split("$")
    assert algorithm == "pbkdf2_sha256"
    assert 100_000 <= int(iterations) <= 2_000_000
    assert 16 <= len(salt) <= 64
    assert len(digest) == 64
    assert digest == digest.lower()


def test_missing_signing_secret_is_rejected(tmp_path):
    env_file = tmp_path / "enterprise-release.env"
    create_fixture(env_file)
    missing_secret = change_env(env_file, "COURSE_RAG_AUTH_SECRET", None)

    result = check_release_config(missing_secret)

    assert result.returncode != 0
    compose = compose_config(missing_secret, "--quiet")
    assert compose.returncode != 0
    assert "COURSE_RAG_AUTH_SECRET" in compose.stderr


def test_invalid_user_record_is_rejected(tmp_path):
    env_file = tmp_path / "enterprise-release.env"
    create_fixture(env_file)
    invalid_users = change_env(
        env_file,
        "COURSE_RAG_USERS",
        json.dumps({"ci-admin": {"role": "admin", "password_hash": "not-a-pbkdf2-hash"}},
                   separators=(",", ":")),
    )

    result = check_release_config(invalid_users)

    assert result.returncode != 0
    assert "Invalid CourseRAG user record" in result.stderr


def test_valid_fixture_passes_release_preflight_and_compose_config(tmp_path):
    env_file = tmp_path / "enterprise-release.env"
    create_fixture(env_file)

    preflight = check_release_config(env_file)
    assert preflight.returncode == 0, preflight.stderr
    assert "Release credentials and loopback port bindings checked" in preflight.stdout

    compose = compose_config(env_file, "--quiet")
    assert compose.returncode == 0, compose.stderr
