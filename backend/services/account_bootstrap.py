"""Decrypt and merge the encrypted account bundle on a fresh deployment."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from scripts.account_migration import import_account_bundle, verify_account_bundle


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE_PATH = BACKEND_DIR / "bootstrap" / "account_bundle.smenc"
KEY_ENV = "SMARTMERCH_ACCOUNT_BUNDLE_KEY"
PATH_ENV = "SMARTMERCH_ACCOUNT_BUNDLE_PATH"
RUNTIME_ENV = "SMARTMERCH_RUNTIME_DIR"
MARKER_NAME = ".account_bootstrap.json"

_MAGIC = b"SMARTMERCH-ACCOUNT-BUNDLE-V1\n"
_NONCE_SIZE = 12
_KEY_SIZE = 32
_HEX_KEY = re.compile(r"[0-9a-fA-F]{64}")


def _decode_key(value: str) -> bytes:
    text = value.strip()
    if _HEX_KEY.fullmatch(text):
        key = bytes.fromhex(text)
    else:
        raise ValueError("迁移密钥必须是 64 位十六进制字符串。")
    if len(key) != _KEY_SIZE:
        raise ValueError("迁移密钥长度无效。")
    return key


def encrypt_bundle(source: Path, destination: Path, key: str) -> None:
    """Encrypt a ZIP account bundle with AES-256-GCM."""
    plaintext = source.read_bytes()
    nonce = os.urandom(_NONCE_SIZE)
    ciphertext = AESGCM(_decode_key(key)).encrypt(nonce, plaintext, _MAGIC)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{secrets.token_hex(4)}.tmp")
    try:
        temporary.write_bytes(_MAGIC + nonce + ciphertext)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def decrypt_bundle(encrypted: Path, key: str) -> bytes:
    payload = encrypted.read_bytes()
    header_size = len(_MAGIC) + _NONCE_SIZE
    if not payload.startswith(_MAGIC) or len(payload) <= header_size + 16:
        raise ValueError("加密迁移包格式无效。")
    nonce = payload[len(_MAGIC):header_size]
    ciphertext = payload[header_size:]
    try:
        return AESGCM(_decode_key(key)).decrypt(nonce, ciphertext, _MAGIC)
    except InvalidTag as error:
        raise ValueError("迁移密钥不正确或加密迁移包已损坏。") from error


def _bundle_path(override: Path | None = None) -> Path:
    if override is not None:
        return override.resolve()
    configured = os.getenv(PATH_ENV, "").strip()
    return Path(configured).expanduser().resolve() if configured else DEFAULT_BUNDLE_PATH


def _runtime_dir(override: Path | None = None) -> Path:
    if override is not None:
        return override.resolve()
    return Path(os.getenv(RUNTIME_ENV, str(BACKEND_DIR))).expanduser().resolve()


def _marker_path(runtime_dir: Path) -> Path:
    return runtime_dir / "data" / MARKER_NAME


def bootstrap_account_status(runtime_dir: Path) -> dict[str, Any]:
    marker_path = _marker_path(runtime_dir.resolve())
    marker: dict[str, Any] = {}
    if marker_path.is_file():
        try:
            data = json.loads(marker_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                marker = data
        except (OSError, json.JSONDecodeError):
            marker = {}
    return {
        "bundlePresent": _bundle_path().is_file(),
        "keyConfigured": bool(os.getenv(KEY_ENV, "").strip()),
        "imported": bool(marker),
        "importedAt": marker.get("importedAt"),
        "works": marker.get("works"),
    }


def bootstrap_account_bundle(
    *,
    bundle_path: Path | None = None,
    runtime_dir: Path | None = None,
    key: str | None = None,
) -> dict[str, Any]:
    """Decrypt and idempotently merge the bundled account into target runtime."""
    encrypted_path = _bundle_path(bundle_path)
    if not encrypted_path.is_file():
        return {"status": "skipped", "reason": "bundle_missing"}
    secret = (key if key is not None else os.getenv(KEY_ENV, "")).strip()
    if not secret:
        return {"status": "skipped", "reason": "key_missing"}

    target_runtime = _runtime_dir(runtime_dir)
    bundle_hash = hashlib.sha256(encrypted_path.read_bytes()).hexdigest()
    marker_path = _marker_path(target_runtime)
    if marker_path.is_file():
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            marker = {}
        if isinstance(marker, dict) and marker.get("bundleSha256") == bundle_hash:
            return {
                "status": "already_imported",
                "email": marker.get("email"),
                "works": marker.get("works"),
                "importedAt": marker.get("importedAt"),
            }

    plaintext = decrypt_bundle(encrypted_path, secret)
    with tempfile.TemporaryDirectory(prefix="smartmerch-account-bootstrap-") as temporary:
        zip_path = Path(temporary) / "account-bundle.zip"
        zip_path.write_bytes(plaintext)
        manifest, _, _ = _read_manifest(zip_path)
        email = str(manifest["account"]["email"])
        summary = import_account_bundle(target_runtime, zip_path)
        verification = verify_account_bundle(target_runtime, email, zip_path)
        if not verification["ok"]:
            raise RuntimeError(
                "账号迁移已执行但核对失败：" + "；".join(verification["errors"])
            )

    now = datetime.now(timezone.utc).isoformat()
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_marker = marker_path.with_suffix(".tmp")
    temporary_marker.write_text(
        json.dumps(
            {
                "bundleSha256": bundle_hash,
                "email": email,
                "works": verification["works"],
                "filesChecked": verification["bundleFilesChecked"],
                "importedAt": now,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    temporary_marker.replace(marker_path)
    return {
        "status": "imported",
        "email": email,
        "works": verification["works"],
        "filesChecked": verification["bundleFilesChecked"],
        "importedAt": now,
        "summary": summary,
    }


def _read_manifest(zip_path: Path) -> tuple[dict[str, Any], Any, Any]:
    # Reuse the migration bundle validator without importing its private helpers.
    from scripts.account_migration import _load_bundle

    return _load_bundle(zip_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    encrypt = commands.add_parser("encrypt")
    encrypt.add_argument("--input", type=Path, required=True)
    encrypt.add_argument("--output", type=Path, required=True)
    encrypt.add_argument("--key-file", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "encrypt":
        key = secrets.token_hex(32)
        encrypt_bundle(args.input, args.output, key)
        args.key_file.parent.mkdir(parents=True, exist_ok=True)
        args.key_file.write_text(key + "\n", encoding="ascii")
        print(json.dumps({
            "encrypted": str(args.output.resolve()),
            "keyFile": str(args.key_file.resolve()),
        }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
