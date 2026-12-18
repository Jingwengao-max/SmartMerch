"""Export and safely merge one SmartMerch account with its saved works.

The bundle contains the account's password hash (never the plaintext
password), work records, and the current version directory of every saved
work. Sessions are intentionally excluded so the account signs in normally
on the target deployment.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db import SCHEMA  # noqa: E402


BUNDLE_FORMAT = "smartmerch-account-bundle"
BUNDLE_VERSION = 1
USER_COLUMNS = ("id", "email", "name", "password_hash", "created_at")
WORK_COLUMNS = (
    "id",
    "user_id",
    "title",
    "meta_json",
    "document_json",
    "preview_url",
    "asset_version",
    "created_at",
    "updated_at",
)
_WORK_ID = re.compile(r"[0-9a-f]{32}")
_VERSION = re.compile(r"[0-9a-f]{32}")


class MigrationError(RuntimeError):
    """An expected validation or merge error with an actionable message."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_stream(stream: Any) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _safe_zip_member(name: str) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\\" in name:
        raise MigrationError(f"迁移包包含非法路径：{name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise MigrationError(f"迁移包包含非法路径：{name!r}")
    return path


def _db_connect_readonly(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise MigrationError(f"找不到源数据库：{db_path}")
    connection = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _collect_static_urls(document: dict[str, Any], preview_url: str) -> list[str]:
    urls: list[str] = []
    if preview_url:
        urls.append(preview_url)
    canvas = document.get("canvas") or {}
    background = canvas.get("backgroundImage")
    if isinstance(background, str) and background:
        urls.append(background)
    for element in document.get("elements", []):
        if (
            isinstance(element, dict)
            and element.get("type") == "image"
            and isinstance(element.get("src"), str)
            and element["src"]
        ):
            urls.append(element["src"])
    return list(dict.fromkeys(urls))


def _validate_work_assets(
    work: dict[str, Any],
    works_dir: Path,
) -> tuple[list[tuple[Path, str]], int]:
    work_id = str(work["id"])
    version = str(work["asset_version"])
    if not _WORK_ID.fullmatch(work_id):
        raise MigrationError(f"作品 id 无效：{work_id}")
    if not _VERSION.fullmatch(version):
        raise MigrationError(f"作品 {work_id} 的资源版本无效：{version}")
    version_dir = (works_dir / work_id / version).resolve()
    if works_dir.resolve() not in version_dir.parents or not version_dir.is_dir():
        raise MigrationError(f"作品 {work_id} 缺少当前版本资源目录：{version_dir}")
    try:
        document = json.loads(work["document_json"])
    except json.JSONDecodeError as error:
        raise MigrationError(f"作品 {work_id} 的 document_json 无效：{error}") from error
    urls = _collect_static_urls(document, str(work["preview_url"]))
    for url in urls:
        if not url.startswith("/works-static/"):
            raise MigrationError(f"作品 {work_id} 引用了不可迁移的外部资源：{url}")
        relative = url[len("/works-static/"):]
        source = (works_dir / relative).resolve()
        if works_dir.resolve() not in source.parents or not source.is_file():
            raise MigrationError(f"作品 {work_id} 引用的资源不存在：{url}")
        parts = PurePosixPath(relative).parts
        if len(parts) < 3 or parts[0] != work_id or parts[1] != version:
            raise MigrationError(f"作品 {work_id} 引用了非当前版本资源：{url}")

    files: list[tuple[Path, str]] = []
    total_bytes = 0
    for path in sorted(version_dir.rglob("*")):
        if not path.is_file() or any(part.startswith(".") for part in path.relative_to(version_dir).parts):
            continue
        relative = path.relative_to(works_dir).as_posix()
        files.append((path, relative))
        total_bytes += path.stat().st_size
    if not any(relative == f"{work_id}/{version}/preview.jpg" for _, relative in files):
        raise MigrationError(f"作品 {work_id} 的当前版本缺少 preview.jpg")
    return files, total_bytes


def export_account_bundle(
    runtime_dir: Path,
    email: str,
    output_path: Path,
) -> dict[str, Any]:
    """Write a portable bundle for one account and all of its saved works."""
    runtime_dir = runtime_dir.resolve()
    db_path = runtime_dir / "data" / "app.db"
    works_dir = runtime_dir / "works"
    connection = _db_connect_readonly(db_path)
    try:
        user_row = connection.execute(
            f"SELECT {', '.join(USER_COLUMNS)} FROM users WHERE lower(email) = lower(?)",
            (email.strip(),),
        ).fetchone()
        if user_row is None:
            raise MigrationError(f"源数据库中没有账号：{email}")
        user = dict(user_row)
        work_rows = connection.execute(
            f"SELECT {', '.join(WORK_COLUMNS)} FROM works "
            "WHERE user_id = ? ORDER BY created_at, id",
            (user["id"],),
        ).fetchall()
    finally:
        connection.close()
    works = [dict(row) for row in work_rows]
    files: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for work in works:
        work_files, _ = _validate_work_assets(work, works_dir)
        for source, relative in work_files:
            if relative in seen_paths:
                continue
            seen_paths.add(relative)
            files.append({
                "path": relative,
                "size": source.stat().st_size,
                "sha256": _sha256_file(source),
            })
    manifest = {
        "format": BUNDLE_FORMAT,
        "version": BUNDLE_VERSION,
        "exportedAt": datetime.now(timezone.utc).isoformat(),
        "account": user,
        "works": works,
        "files": files,
    }
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with zipfile.ZipFile(
            temporary,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            archive.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2),
            )
            for item in files:
                source = works_dir / item["path"]
                archive.write(source, f"works/{item['path']}")
        temporary.replace(output_path)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "bundle": str(output_path),
        "email": user["email"],
        "works": len(works),
        "files": len(files),
        "sourceBytes": sum(item["size"] for item in files),
        "bundleBytes": output_path.stat().st_size,
        "bundleSha256": _sha256_file(output_path),
    }


def _load_bundle(bundle_path: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    if not bundle_path.is_file():
        raise MigrationError(f"找不到迁移包：{bundle_path}")
    try:
        archive = zipfile.ZipFile(bundle_path, "r")
    except zipfile.BadZipFile as error:
        raise MigrationError("迁移包不是有效的 ZIP 文件。") from error
    with archive:
        try:
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise MigrationError("迁移包缺少有效的 manifest.json。") from error
        if manifest.get("format") != BUNDLE_FORMAT or manifest.get("version") != BUNDLE_VERSION:
            raise MigrationError("迁移包格式或版本不受支持。")
        account = manifest.get("account")
        works = manifest.get("works")
        files = manifest.get("files")
        if (
            not isinstance(account, dict)
            or set(account) != set(USER_COLUMNS)
            or not isinstance(works, list)
            or not isinstance(files, list)
        ):
            raise MigrationError("迁移包清单结构不完整。")
        if not _WORK_ID.fullmatch(str(account["id"])) or not str(account["email"]).strip():
            raise MigrationError("迁移包中的账号信息无效。")
        members = {name: archive.getinfo(name) for name in archive.namelist()}
        expected_file_map: dict[str, str] = {}
        for item in files:
            if not isinstance(item, dict):
                raise MigrationError("迁移包文件清单无效。")
            relative = _safe_zip_member(str(item.get("path") or ""))
            if not relative.parts or relative.parts[0] == "manifest.json":
                raise MigrationError(f"迁移包文件路径无效：{relative}")
            member = f"works/{relative.as_posix()}"
            if member in expected_file_map:
                raise MigrationError(f"迁移包文件重复：{member}")
            if member not in members:
                raise MigrationError(f"迁移包缺少文件：{member}")
            expected_file_map[member] = str(item.get("sha256") or "")
        for work in works:
            if not isinstance(work, dict) or set(work) != set(WORK_COLUMNS):
                raise MigrationError("迁移包中的作品记录不完整。")
            if work["user_id"] != account["id"]:
                raise MigrationError("迁移包中的作品归属与账号不一致。")
            if not _WORK_ID.fullmatch(str(work["id"])) or not _VERSION.fullmatch(str(work["asset_version"])):
                raise MigrationError("迁移包中的作品编号或资源版本无效。")
            try:
                document = json.loads(work["document_json"])
            except json.JSONDecodeError as error:
                raise MigrationError(f"作品 {work['id']} 的文档 JSON 无效。") from error
            for url in _collect_static_urls(document, str(work["preview_url"])):
                if not url.startswith("/works-static/"):
                    raise MigrationError(f"作品 {work['id']} 含不可迁移的资源：{url}")
        return manifest, members, expected_file_map


def _verify_bundle_contents(
    archive: zipfile.ZipFile,
    files: list[dict[str, Any]],
) -> None:
    for item in files:
        member = f"works/{item['path']}"
        with archive.open(member, "r") as stream:
            digest = _sha256_stream(stream)
        if digest != item["sha256"]:
            raise MigrationError(f"迁移包文件校验失败：{member}")


def _row_matches(existing: dict[str, Any], desired: dict[str, Any]) -> bool:
    return all(existing.get(column) == desired.get(column) for column in WORK_COLUMNS)


def import_account_bundle(
    runtime_dir: Path,
    bundle_path: Path,
    *,
    dry_run: bool = False,
    overwrite_existing_works: bool = False,
) -> dict[str, Any]:
    """Merge one bundle into a target runtime without deleting other accounts."""
    runtime_dir = runtime_dir.resolve()
    data_dir = runtime_dir / "data"
    works_dir = runtime_dir / "works"
    db_path = data_dir / "app.db"
    manifest, members, expected_file_map = _load_bundle(bundle_path.resolve())
    account = manifest["account"]
    works = manifest["works"]
    files = manifest["files"]
    if not dry_run:
        data_dir.mkdir(parents=True, exist_ok=True)
        works_dir.mkdir(parents=True, exist_ok=True)

    backup_path: Path | None = None
    db_existed = db_path.is_file()
    in_memory = dry_run and not db_existed
    connection = sqlite3.connect(":memory:" if in_memory else db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        if in_memory or not db_existed:
            connection.executescript(SCHEMA)
        if not dry_run and db_existed and db_path.stat().st_size > 0:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup_path = data_dir / f"app.db.before-account-import-{stamp}.bak"
            with sqlite3.connect(backup_path) as backup_connection:
                connection.backup(backup_connection)
            backup_connection.close()

        same_email = connection.execute(
            "SELECT id, email FROM users WHERE lower(email) = lower(?)",
            (account["email"].strip(),),
        ).fetchone()
        same_id = connection.execute(
            "SELECT id, email FROM users WHERE id = ?",
            (account["id"],),
        ).fetchone()
        if same_id is not None and str(same_id["email"]).lower() != str(account["email"]).lower():
            raise MigrationError("目标数据库中相同用户 id 已被另一个邮箱占用。")
        target_user_id = str(same_email["id"]) if same_email is not None else str(account["id"])
        account_action = "insert"
        if same_email is not None:
            account_action = "identical" if (
                str(same_email["id"]) == str(account["id"])
                and connection.execute(
                    "SELECT password_hash, name FROM users WHERE id = ?",
                    (target_user_id,),
                ).fetchone()["password_hash"] == account["password_hash"]
            ) else "update"

        work_actions: dict[str, str] = {}
        pending_works: list[dict[str, Any]] = []
        for work in works:
            desired = dict(work)
            desired["user_id"] = target_user_id
            existing = connection.execute(
                f"SELECT {', '.join(WORK_COLUMNS)} FROM works WHERE id = ?",
                (desired["id"],),
            ).fetchone()
            if existing is None:
                work_actions[desired["id"]] = "insert"
                pending_works.append(desired)
                continue
            existing_dict = dict(existing)
            if existing_dict["user_id"] != target_user_id:
                raise MigrationError(f"目标数据库中的作品 {desired['id']} 属于其他账号，已中止。")
            if _row_matches(existing_dict, desired):
                work_actions[desired["id"]] = "identical"
                continue
            if not overwrite_existing_works:
                raise MigrationError(
                    f"目标数据库已存在不同版本的作品 {desired['id']}。"
                    "请先备份确认，再显式使用 --overwrite-existing-works。"
                )
            work_actions[desired["id"]] = "update"
            pending_works.append(desired)

        files_to_copy: list[dict[str, Any]] = []
        identical_files = 0
        for item in files:
            member = f"works/{item['path']}"
            size = members[member].file_size
            if size != int(item["size"]):
                raise MigrationError(f"迁移包文件大小与清单不符：{member}")
            relative = _safe_zip_member(item["path"])
            destination = (works_dir / Path(*relative.parts)).resolve()
            if works_dir not in destination.parents:
                raise MigrationError(f"目标资源路径非法：{member}")
            if destination.exists():
                if not destination.is_file() or _sha256_file(destination) != item["sha256"]:
                    raise MigrationError(f"目标已有不同的同名资源，已中止：{member}")
                identical_files += 1
            else:
                files_to_copy.append({**item, "destination": destination})

        summary = {
            "runtime": str(runtime_dir),
            "email": account["email"],
            "account": account_action,
            "worksToInsert": sum(value == "insert" for value in work_actions.values()),
            "worksToUpdate": sum(value == "update" for value in work_actions.values()),
            "worksAlreadyIdentical": sum(value == "identical" for value in work_actions.values()),
            "filesToCopy": len(files_to_copy),
            "filesAlreadyIdentical": identical_files,
            "backup": str(backup_path) if backup_path else "",
            "dryRun": dry_run,
        }
        if dry_run:
            return summary

        with zipfile.ZipFile(bundle_path.resolve(), "r") as archive:
            _verify_bundle_contents(archive, files)
            staging = works_dir / f".account-migration-{uuid.uuid4().hex}"
            staged_files: list[tuple[Path, Path]] = []
            try:
                for item in files_to_copy:
                    member = f"works/{item['path']}"
                    relative = _safe_zip_member(item["path"])
                    staged = staging / Path(*relative.parts)
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member, "r") as source, staged.open("wb") as destination:
                        shutil.copyfileobj(source, destination, length=1024 * 1024)
                    if staged.stat().st_size != int(item["size"]) or _sha256_file(staged) != item["sha256"]:
                        raise MigrationError(f"解包后校验失败：{member}")
                    staged_files.append((staged, item["destination"]))

                connection.execute("BEGIN IMMEDIATE")
                if account_action in {"insert", "update"}:
                    if account_action == "insert":
                        connection.execute(
                            f"INSERT INTO users ({', '.join(USER_COLUMNS)}) "
                            f"VALUES ({', '.join('?' for _ in USER_COLUMNS)})",
                            [account[column] for column in USER_COLUMNS],
                        )
                    else:
                        connection.execute(
                            "UPDATE users SET email = ?, name = ?, password_hash = ?, created_at = ? "
                            "WHERE id = ?",
                            (
                                account["email"],
                                account["name"],
                                account["password_hash"],
                                account["created_at"],
                                target_user_id,
                            ),
                        )
                for work in pending_works:
                    if work_actions[work["id"]] == "insert":
                        connection.execute(
                            f"INSERT INTO works ({', '.join(WORK_COLUMNS)}) "
                            f"VALUES ({', '.join('?' for _ in WORK_COLUMNS)})",
                            [work[column] for column in WORK_COLUMNS],
                        )
                    else:
                        assignments = ", ".join(
                            f"{column} = ?" for column in WORK_COLUMNS if column != "id"
                        )
                        connection.execute(
                            f"UPDATE works SET {assignments} WHERE id = ?",
                            [
                                *[work[column] for column in WORK_COLUMNS if column != "id"],
                                work["id"],
                            ],
                        )

                moved: list[Path] = []
                try:
                    for staged, destination in staged_files:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        if destination.exists():
                            raise MigrationError(f"复制时目标文件已出现：{destination}")
                        os.replace(staged, destination)
                        moved.append(destination)
                    connection.commit()
                except Exception:
                    connection.rollback()
                    for destination in moved:
                        destination.unlink(missing_ok=True)
                    raise
            except Exception:
                connection.rollback()
                raise
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        return summary
    finally:
        connection.close()


def verify_account_bundle(
    runtime_dir: Path,
    email: str,
    bundle_path: Path | None = None,
) -> dict[str, Any]:
    runtime_dir = runtime_dir.resolve()
    connection = _db_connect_readonly(runtime_dir / "data" / "app.db")
    errors: list[str] = []
    try:
        user = connection.execute(
            "SELECT id, email, name, password_hash FROM users WHERE lower(email) = lower(?)",
            (email.strip(),),
        ).fetchone()
        if user is None:
            raise MigrationError(f"目标数据库中没有账号：{email}")
        target_user_id = str(user["id"])
        rows = connection.execute(
            f"SELECT {', '.join(WORK_COLUMNS)} FROM works WHERE user_id = ? ORDER BY created_at, id",
            (target_user_id,),
        ).fetchall()
        works = [dict(row) for row in rows]
        for work in works:
            try:
                files, _ = _validate_work_assets(work, runtime_dir / "works")
                if not files:
                    errors.append(f"作品 {work['id']} 没有资源文件")
            except MigrationError as error:
                errors.append(str(error))

        checked_bundle_files = 0
        if bundle_path is not None:
            manifest, _, _ = _load_bundle(bundle_path.resolve())
            account = manifest["account"]
            if str(user["email"]).lower() != str(account["email"]).lower():
                errors.append("目标账号邮箱与迁移包不一致")
            if user["password_hash"] != account["password_hash"]:
                errors.append("目标账号密码哈希与迁移包不一致")
            target_by_id = {work["id"]: work for work in works}
            for expected in manifest["works"]:
                actual = target_by_id.get(expected["id"])
                if actual is None:
                    errors.append(f"目标账号缺少作品 {expected['id']}（{expected['title']}）")
                    continue
                desired = dict(expected)
                desired["user_id"] = target_user_id
                for column in WORK_COLUMNS:
                    if actual[column] != desired[column]:
                        errors.append(f"作品 {expected['id']} 的 {column} 不一致")
            for item in manifest["files"]:
                path = runtime_dir / "works" / item["path"]
                checked_bundle_files += 1
                if not path.is_file() or _sha256_file(path) != item["sha256"]:
                    errors.append(f"作品资源缺失或内容不一致：{item['path']}")
        return {
            "ok": not errors,
            "email": user["email"],
            "works": len(works),
            "bundleFilesChecked": checked_bundle_files,
            "errors": errors,
        }
    finally:
        connection.close()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="打包一个账号及全部作品")
    export.add_argument("--runtime", type=Path, default=BACKEND_DIR, help="本地运行数据目录")
    export.add_argument("--email", required=True)
    export.add_argument("--output", type=Path, required=True)
    merge = commands.add_parser("import", help="合并到另一个运行数据库，不删除其他账号")
    merge.add_argument("--runtime", type=Path, default=Path("/data"), help="目标运行数据目录")
    merge.add_argument("--bundle", type=Path, required=True)
    merge.add_argument("--dry-run", action="store_true")
    merge.add_argument("--overwrite-existing-works", action="store_true")
    verify = commands.add_parser("verify", help="核对目标账号、作品和资源文件")
    verify.add_argument("--runtime", type=Path, default=Path("/data"))
    verify.add_argument("--email", required=True)
    verify.add_argument("--bundle", type=Path)
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        if args.command == "export":
            result = export_account_bundle(args.runtime, args.email, args.output)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "import":
            result = import_account_bundle(
                args.runtime,
                args.bundle,
                dry_run=args.dry_run,
                overwrite_existing_works=args.overwrite_existing_works,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        result = verify_account_bundle(args.runtime, args.email, args.bundle)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    except MigrationError as error:
        print(f"迁移失败：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
