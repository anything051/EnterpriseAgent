"""Create an ephemeral, authenticated Compose environment for release CI.

The generated file contains only random credentials and a PBKDF2 password hash.
It is intended for a single CI run and is written with mode ``0600``.
"""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets


HASH_ITERATIONS = 310_000
SALT_BYTES = 16
DIGEST_BYTES = 32
DEFAULT_USER = "ci-admin"


def _urlsafe_base64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """Return the PBKDF2-SHA256 format accepted by CourseRAG."""

    if not password:
        raise ValueError("fixture password must not be empty")
    raw_salt = secrets.token_bytes(SALT_BYTES) if salt is None else salt
    if len(raw_salt) < SALT_BYTES:
        raise ValueError("fixture salt must contain at least 16 bytes")
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), raw_salt, HASH_ITERATIONS, dklen=DIGEST_BYTES
    )
    return f"pbkdf2_sha256${HASH_ITERATIONS}${_urlsafe_base64(raw_salt)}${digest.hex()}"


def _embedding_revision(example: Path) -> str:
    for line in example.read_text(encoding="utf-8").splitlines():
        if line.startswith("RAG_EMBEDDING_REVISION="):
            revision = line.partition("=")[2].strip()
            if revision:
                return revision
    raise ValueError(f"Missing RAG_EMBEDDING_REVISION in {example}")


def build_environment(*, example: Path = Path(".env.release.example")) -> dict[str, str]:
    """Build random release credentials without retaining a plaintext password."""

    password_hash = hash_password(secrets.token_urlsafe(32))
    users = json.dumps(
        {DEFAULT_USER: {"role": "admin", "password_hash": password_hash}},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    values = {
        "COURSE_DB_OWNER_PASSWORD": secrets.token_hex(24),
        "COURSE_DB_APP_PASSWORD": secrets.token_hex(24),
        "ENTERPRISE_DB_OWNER_PASSWORD": secrets.token_hex(24),
        "ENTERPRISE_DB_APP_PASSWORD": secrets.token_hex(24),
        "ENTERPRISE_DB_READER_PASSWORD": secrets.token_hex(24),
        "COURSE_RAG_AUTH_SECRET": secrets.token_hex(32),
        "COURSE_RAG_USERS": users,
        "ENTERPRISE_ANALYST_TOKEN": secrets.token_hex(24),
        "ENTERPRISE_VIEWER_TOKEN": secrets.token_hex(24),
        "RAG_EMBEDDING_REVISION": _embedding_revision(example),
    }
    credential_names = (
        "COURSE_DB_OWNER_PASSWORD", "COURSE_DB_APP_PASSWORD",
        "ENTERPRISE_DB_OWNER_PASSWORD", "ENTERPRISE_DB_APP_PASSWORD",
        "ENTERPRISE_DB_READER_PASSWORD", "COURSE_RAG_AUTH_SECRET",
        "ENTERPRISE_ANALYST_TOKEN", "ENTERPRISE_VIEWER_TOKEN",
    )
    if len({values[name] for name in credential_names}) != len(credential_names):
        raise RuntimeError("random release credentials must be distinct")
    return values


def write_environment(output: Path, *, example: Path = Path(".env.release.example")) -> None:
    """Write one new fixture file, refusing to overwrite an existing path."""

    values = build_environment(example=example)
    lines = [
        f"{name}='{value}'" if name == "COURSE_RAG_USERS" else f"{name}={value}"
        for name, value in values.items()
    ]
    content = "\n".join(lines) + "\n"
    output = output.expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError(f"Refusing to overwrite existing fixture: {output}") from None
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(output, 0o600)
    except BaseException:
        try:
            output.unlink()
        except FileNotFoundError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-example", type=Path, default=Path(".env.release.example"))
    args = parser.parse_args(argv)
    write_environment(args.output, example=args.env_example)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
