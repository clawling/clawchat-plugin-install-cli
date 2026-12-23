#!/usr/bin/env python3
"""Build, validate, and roll back ClawChat mini app packages (manifest v2).

Python 3.9+ standard library only.

Usage:
  python3 tools/build_miniapp.py [--check] [--rollback]
                                 [--src DIR] [--meta FILE] [--dist DIR]

Exit codes:
  0  ok (or already current)
  1  validation or release-state error
  2  CLI usage error
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import zipfile
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

EXAMPLE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SRC = os.path.join(EXAMPLE_DIR, "miniapp")
DEFAULT_META = os.path.join(EXAMPLE_DIR, "miniapp.meta.json")
DEFAULT_DIST = os.path.join(EXAMPLE_DIR, "dist")

MAX_FILES = 300
MAX_UNPACKED_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 5_242_880
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ICON_BYTES = 5_242_880
MAX_NAME_UTF16 = 64
MAX_CHANGELOG_UTF16 = 300
MAX_TAB_TEXT_UTF16 = 16
MAX_SEMVER_LEN = 64
MAX_SEMVER_NUM_DIGITS = 9
MAX_ROUTES = 50
MAX_ROUTE_MATCH_LEN = 200
RETENTION_LIVE_RELEASES = 3

TEXT_EXTENSIONS = frozenset({".js", ".json", ".tpl", ".css", ".txt"})
ASSET_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".svg",
        ".mp3",
        ".m4a",
        ".woff2",
        ".woff",
        ".ttf",
    }
)

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$",
    re.ASCII,
)
NUMERIC_IDENT_RE = re.compile(r"^[0-9]+$", re.ASCII)
PAGE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$", re.ASCII)
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$", re.ASCII)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
ICON_HASH_RE = re.compile(r"^[0-9a-f]{12}$", re.ASCII)
ICON_URL_RE = re.compile(r"^/miniapp/icon-([0-9a-f]{12})$", re.ASCII)
PACKAGE_URL_RE = re.compile(r"^(/[A-Za-z0-9._~-]+)+$", re.ASCII)
ROUTE_PARAM_RE = re.compile(r"^:[A-Za-z_][A-Za-z0-9_]*$", re.ASCII)


def is_printable_ascii(text: str) -> bool:
    return all(0x20 <= ord(ch) <= 0x7E for ch in text)


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_semver(version: Any) -> tuple[int, int, int, tuple[tuple[int, Any], ...] | None] | None:
    if not isinstance(version, str) or not version or len(version) > MAX_SEMVER_LEN:
        return None
    match = SEMVER_RE.fullmatch(version)
    if not match:
        return None
    major_s, minor_s, patch_s, pre_s = match.groups()
    if (
        len(major_s) > MAX_SEMVER_NUM_DIGITS
        or len(minor_s) > MAX_SEMVER_NUM_DIGITS
        or len(patch_s) > MAX_SEMVER_NUM_DIGITS
    ):
        return None
    pre_ids: tuple[tuple[int, Any], ...] | None = None
    if pre_s is not None:
        parts: list[tuple[int, Any]] = []
        for ident in pre_s.split("."):
            if NUMERIC_IDENT_RE.fullmatch(ident):
                if len(ident) > MAX_SEMVER_NUM_DIGITS:
                    return None
                parts.append((0, int(ident)))
            else:
                parts.append((1, ident))
        pre_ids = tuple(parts)
    return (int(major_s), int(minor_s), int(patch_s), pre_ids)


def compare_semver(left: str, right: str) -> int:
    pa = parse_semver(left)
    pb = parse_semver(right)
    if pa is None or pb is None:
        raise ValueError(f"invalid semver: {left!r} vs {right!r}")
    core_a = pa[:3]
    core_b = pb[:3]
    if core_a != core_b:
        return -1 if core_a < core_b else 1
    pre_a = pa[3]
    pre_b = pb[3]
    if pre_a is None and pre_b is None:
        return 0
    if pre_a is None:
        return 1
    if pre_b is None:
        return -1
    if pre_a == pre_b:
        return 0
    return -1 if pre_a < pre_b else 1


def detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "image/svg+xml"
    return None


def _fsync_dir(directory: str) -> None:
    if not hasattr(os, "O_RDONLY"):
        return
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def atomic_write_bytes(path: str, data: bytes) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=parent,
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    _fsync_dir(parent)


class LockUnavailable(Exception):
    pass


@contextlib.contextmanager
def dist_lock(dist_dir: str) -> Iterator[None]:
    """Exclusive inter-process lock on dist/ for a whole build or rollback.

    Raises LockUnavailable when no lock primitive exists: writes never run
    unprotected.
    """
    os.makedirs(dist_dir, exist_ok=True)
    lock_path = os.path.join(dist_dir, ".lock")
    fh = open(lock_path, "a+b")
    try:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            fh.seek(0)
            while True:
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue  # LK_LOCK gave up after ~10 s; keep waiting
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            raise LockUnavailable("no file lock available on this platform")
    finally:
        fh.close()


def reconcile_manifest(dist_dir: str, releases: list[dict[str, Any]], errors: list[tuple[str, str]]) -> bool:
    """Make the live manifest match the newest live release in the history.

    releases.json is written before the manifest, so an interrupted build or
    rollback leaves the history ahead of the manifest; finishing the write
    here makes every operation recoverable by simply running it again.
    Returns True when the manifest had to be rewritten. Call under dist_lock.
    """
    live = _live_releases(releases)
    if not live:
        return False
    target = live[-1]
    expected = serialize_manifest(target["manifest"])
    manifest_path = os.path.join(dist_dir, "clawchat-miniapp.json")
    if _file_equals(manifest_path, expected):
        return False
    if not os.path.isfile(os.path.join(dist_dir, "pkg", target["sha256"])):
        errors.append((manifest_path, f"package of release {target['version']} is missing; cannot repair dist"))
        return False
    atomic_write_bytes(manifest_path, expected)
    return True


def _validate_i18n_map(
    obj: Any,
    label: str,
    max_len: int,
    errors: list[tuple[str, str]],
) -> dict[str, str] | None:
    if not isinstance(obj, dict):
        errors.append((label, "must be a JSON object"))
        return None
    out: dict[str, str] = {}
    for key, val in obj.items():
        if not isinstance(key, str) or not key.strip():
            errors.append((label, "language key must be a non-empty string"))
            continue
        if "_" in key:
            # The client looks keys up as BCP-47 tags with hyphens; it never matches "zh_Hant".
            errors.append((f"{label}.{key}", f'use "{key.replace("_", "-")}" (hyphen, not underscore)'))
            continue
        if not isinstance(val, str) or not val.strip():
            errors.append((f"{label}.{key}", "must be a non-blank string"))
            continue
        if utf16_len(val) > max_len:
            errors.append((f"{label}.{key}", f"exceeds {max_len} UTF-16 code units"))
            continue
        out[key] = val
    return out


def _read_icon(
    meta_dir: str,
    icon_rel: Any,
    meta_label: str,
    errors: list[tuple[str, str]],
) -> tuple[bytes, str] | None:
    if not isinstance(icon_rel, str) or not icon_rel.strip():
        errors.append((f"{meta_label}:icon", "must be a non-empty relative path"))
        return None
    if icon_rel.startswith("/") or "\\" in icon_rel or ":" in icon_rel:
        errors.append((f"{meta_label}:icon", "must be a relative POSIX path without ':' or '\\'"))
        return None
    segments = icon_rel.split("/")
    if any(seg in ("", ".", "..") for seg in segments):
        errors.append((f"{meta_label}:icon", "must not contain empty, '.' or '..' segments"))
        return None
    cur = os.path.abspath(meta_dir)
    for seg in segments:
        cur = os.path.join(cur, seg)
        if os.path.islink(cur):
            errors.append((icon_rel, "icon path must not be or traverse a symlink"))
            return None
    try:
        st = os.lstat(cur)
    except OSError:
        errors.append((icon_rel, "icon file not found"))
        return None
    if not stat.S_ISREG(st.st_mode):
        errors.append((icon_rel, "icon must be a regular file"))
        return None
    if st.st_size <= 0 or st.st_size > MAX_ICON_BYTES:
        errors.append((icon_rel, f"icon size must be between 1 and {MAX_ICON_BYTES} bytes"))
        return None
    try:
        with open(cur, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        errors.append((icon_rel, f"cannot read icon: {exc}"))
        return None
    if detect_image_mime(data) is None:
        errors.append((icon_rel, "unsupported image format (expected PNG, JPEG, GIF, WebP, or SVG)"))
        return None
    return data, hashlib.sha256(data).hexdigest()[:12]


def load_and_validate_meta(
    meta_path: str,
    errors: list[tuple[str, str]],
) -> tuple[dict[str, Any], tuple[bytes, str] | None] | None:
    label = meta_path
    try:
        with open(meta_path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        errors.append((label, f"cannot read metadata file: {exc}"))
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append((label, f"invalid JSON: {exc}"))
        return None
    if not isinstance(data, dict):
        errors.append((label, "must be a JSON object"))
        return None

    validated: dict[str, Any] = {}

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append((f"{label}:name", "required non-blank string"))
    elif utf16_len(name) > MAX_NAME_UTF16:
        errors.append((f"{label}:name", f"exceeds {MAX_NAME_UTF16} UTF-16 code units"))
    else:
        validated["name"] = name

    if "name_i18n" in data:
        name_i18n = _validate_i18n_map(data["name_i18n"], f"{label}:name_i18n", MAX_NAME_UTF16, errors)
        if name_i18n is not None:
            validated["name_i18n"] = name_i18n

    version = data.get("version")
    if parse_semver(version) is None:
        errors.append((f"{label}:version", "required valid semver 2.0 string (<= 64 chars, numeric parts <= 9 digits)"))
    else:
        validated["version"] = version

    if "changelog" in data:
        changelog = data["changelog"]
        if not isinstance(changelog, str) or not changelog.strip():
            errors.append((f"{label}:changelog", "must be a non-blank string"))
        elif utf16_len(changelog) > MAX_CHANGELOG_UTF16:
            errors.append((f"{label}:changelog", f"exceeds {MAX_CHANGELOG_UTF16} UTF-16 code units"))
        else:
            validated["changelog"] = changelog

    if "changelog_i18n" in data:
        changelog_i18n = _validate_i18n_map(
            data["changelog_i18n"],
            f"{label}:changelog_i18n",
            MAX_CHANGELOG_UTF16,
            errors,
        )
        if changelog_i18n is not None:
            validated["changelog_i18n"] = changelog_i18n

    if "owner_agent_id" in data:
        owner = data["owner_agent_id"]
        if not isinstance(owner, str) or not owner.strip():
            errors.append((f"{label}:owner_agent_id", "must be a non-empty string when present"))
        else:
            validated["owner_agent_id"] = owner

    runtime = data.get("runtime")
    if not is_strict_int(runtime) or runtime < 1:
        errors.append((f"{label}:runtime", "required integer >= 1 (booleans are not allowed)"))
    else:
        validated["runtime"] = runtime

    icon_info: tuple[bytes, str] | None = None
    if "icon" in data:
        icon_info = _read_icon(os.path.dirname(os.path.abspath(meta_path)), data["icon"], label, errors)

    return validated, icon_info


def _validate_window(
    obj: Any,
    label: str,
    errors: list[tuple[str, str]],
    *,
    allow_dark: bool = True,
) -> None:
    if not isinstance(obj, dict):
        errors.append((label, "must be a JSON object"))
        return
    if "navigationBarTitleText" in obj and not isinstance(obj["navigationBarTitleText"], str):
        errors.append((f"{label}.navigationBarTitleText", "must be a string"))
    for color_key in ("navigationBarBackgroundColor", "backgroundColor"):
        if color_key in obj:
            val = obj[color_key]
            if not isinstance(val, str) or not HEX_COLOR_RE.fullmatch(val):
                errors.append((f"{label}.{color_key}", "must be a #RRGGBB color"))
    if "navigationBarTextStyle" in obj and obj["navigationBarTextStyle"] not in ("black", "white"):
        errors.append((f"{label}.navigationBarTextStyle", "must be 'black' or 'white'"))
    if "navigationStyle" in obj and obj["navigationStyle"] not in ("default", "custom"):
        errors.append((f"{label}.navigationStyle", "must be 'default' or 'custom'"))
    if "dark" in obj:
        if not allow_dark:
            errors.append((f"{label}.dark", "nested dark block is not allowed"))
        else:
            _validate_window(obj["dark"], f"{label}.dark", errors, allow_dark=False)


def _validate_tabbar(
    obj: Any,
    pages_set: set[str],
    included_files: set[str],
    label: str,
    errors: list[tuple[str, str]],
) -> None:
    if not isinstance(obj, dict):
        errors.append((label, "must be a JSON object"))
        return
    for color_key in ("color", "selectedColor", "backgroundColor"):
        if color_key in obj:
            val = obj[color_key]
            if not isinstance(val, str) or not HEX_COLOR_RE.fullmatch(val):
                errors.append((f"{label}.{color_key}", "must be a #RRGGBB color"))
    if "dark" in obj:
        dark = obj["dark"]
        if not isinstance(dark, dict):
            errors.append((f"{label}.dark", "must be a JSON object"))
        else:
            if "dark" in dark:
                errors.append((f"{label}.dark.dark", "nested dark block is not allowed"))
            for color_key in ("color", "selectedColor", "backgroundColor"):
                if color_key in dark:
                    val = dark[color_key]
                    if not isinstance(val, str) or not HEX_COLOR_RE.fullmatch(val):
                        errors.append((f"{label}.dark.{color_key}", "must be a #RRGGBB color"))
    items = obj.get("list")
    if not isinstance(items, list) or not (2 <= len(items) <= 5):
        errors.append((f"{label}.list", "must contain between 2 and 5 items"))
        return
    seen_pages: set[str] = set()
    for idx, item in enumerate(items):
        item_label = f"{label}.list[{idx}]"
        if not isinstance(item, dict):
            errors.append((item_label, "must be a JSON object"))
            continue
        page = item.get("page")
        if not isinstance(page, str) or page not in pages_set:
            errors.append((f"{item_label}.page", "must reference a declared page"))
        elif page in seen_pages:
            errors.append((f"{item_label}.page", f"duplicate tab page '{page}'"))
        else:
            seen_pages.add(page)
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            errors.append((f"{item_label}.text", "required non-blank string"))
        elif utf16_len(text) > MAX_TAB_TEXT_UTF16:
            errors.append((f"{item_label}.text", f"exceeds {MAX_TAB_TEXT_UTF16} UTF-16 code units"))
        if "text_i18n" in item:
            _validate_i18n_map(item["text_i18n"], f"{item_label}.text_i18n", MAX_TAB_TEXT_UTF16, errors)
        for icon_key in ("icon", "selectedIcon"):
            if icon_key in item:
                icon_path = item[icon_key]
                if (
                    not isinstance(icon_path, str)
                    or not icon_path.startswith("assets/")
                    or ".." in icon_path.split("/")
                ):
                    errors.append((f"{item_label}.{icon_key}", "must be a package path under assets/"))
                elif icon_path not in included_files:
                    errors.append((f"{item_label}.{icon_key}", f"referenced asset '{icon_path}' not found in package"))


def _validate_routes(
    routes: Any,
    pages_set: set[str],
    label: str,
    errors: list[tuple[str, str]],
) -> None:
    if not isinstance(routes, list):
        errors.append((label, "must be a list"))
        return
    if len(routes) > MAX_ROUTES:
        errors.append((label, f"exceeds maximum of {MAX_ROUTES} routes (got {len(routes)})"))
        return
    for idx, item in enumerate(routes):
        item_label = f"{label}[{idx}]"
        if not isinstance(item, dict):
            errors.append((item_label, "must be a JSON object"))
            continue
        match = item.get("match")
        if not isinstance(match, str) or not match.startswith("#/") or any(c.isspace() for c in match):
            errors.append((f"{item_label}.match", "must be a hash route starting with '#/' without whitespace"))
        elif utf16_len(match) > MAX_ROUTE_MATCH_LEN:
            errors.append((f"{item_label}.match", f"exceeds maximum length of {MAX_ROUTE_MATCH_LEN} characters"))
        elif "?" in match:
            errors.append((f"{item_label}.match", "must not contain '?'"))
        else:
            segs = match[2:].split("/")
            seen_params: set[str] = set()
            for seg in segs:
                if not seg:
                    errors.append((f"{item_label}.match", "must not be '#/' or contain empty segments"))
                    break
                if seg.startswith(":"):
                    if not ROUTE_PARAM_RE.fullmatch(seg):
                        errors.append(
                            (
                                f"{item_label}.match",
                                f"invalid parameter segment '{seg}' (must match ^:[A-Za-z_][A-Za-z0-9_]*$)",
                            )
                        )
                        break
                    param_name = seg[1:]
                    if param_name in seen_params:
                        errors.append((f"{item_label}.match", f"duplicate parameter ':{param_name}'"))
                        break
                    seen_params.add(param_name)
        page = item.get("page")
        if not isinstance(page, str) or page not in pages_set:
            errors.append((f"{item_label}.page", "must reference a declared page"))


def validate_app_json(
    parsed_json: dict[str, Any],
    included_files: set[str],
    errors: list[tuple[str, str]],
) -> None:
    app = parsed_json.get("app.json")
    if app is None:
        errors.append(("app.json", "required file is missing"))
        return
    if not isinstance(app, dict):
        errors.append(("app.json", "must be a JSON object"))
        return

    pages_raw = app.get("pages")
    pages: list[str] = []
    pages_set: set[str] = set()
    if not isinstance(pages_raw, list) or not pages_raw:
        errors.append(("app.json:pages", "required non-empty list of page names"))
    else:
        for idx, name in enumerate(pages_raw):
            if not isinstance(name, str) or not PAGE_NAME_RE.fullmatch(name):
                errors.append((f"app.json:pages[{idx}]", "invalid page name"))
                continue
            if name in pages_set:
                errors.append((f"app.json:pages[{idx}]", f"duplicate page '{name}'"))
                continue
            pages.append(name)
            pages_set.add(name)
            js_path = f"pages/{name}.js"
            tpl_path = f"pages/{name}.tpl"
            if js_path not in included_files:
                errors.append((js_path, f"missing script for page '{name}'"))
            if tpl_path not in included_files:
                errors.append((tpl_path, f"missing template for page '{name}'"))

    # The client checks every pages/**/*.json in the package, including undeclared pages.
    for path in sorted(parsed_json):
        if path.startswith("pages/"):
            _validate_window(parsed_json[path], path, errors, allow_dark=True)

    if "entry" in app:
        entry = app["entry"]
        if not isinstance(entry, str) or entry not in pages_set:
            errors.append(("app.json:entry", "must be listed in pages"))

    if "routes" in app:
        _validate_routes(app["routes"], pages_set, "app.json:routes", errors)

    if "window" in app:
        _validate_window(app["window"], "app.json:window", errors, allow_dark=True)

    if "tabBar" in app:
        _validate_tabbar(app["tabBar"], pages_set, included_files, "app.json:tabBar", errors)


def collect_package_files(
    src_dir: str,
    errors: list[tuple[str, str]],
    warnings: list[tuple[str, str]],
) -> tuple[dict[str, bytes], dict[str, Any]]:
    files: dict[str, bytes] = {}
    parsed_json: dict[str, Any] = {}

    if os.path.islink(src_dir):
        errors.append((src_dir, "package root must not be a symlink"))
        return files, parsed_json
    if not os.path.isdir(src_dir):
        errors.append((src_dir, "package source directory not found"))
        return files, parsed_json

    file_count = 0
    total_bytes = 0
    oversize_reported = False
    seen_lower: dict[str, str] = {}

    def walk(cur_dir: str, rel_prefix: str) -> None:
        nonlocal file_count, total_bytes, oversize_reported
        try:
            names = sorted(os.listdir(cur_dir))
        except OSError as exc:
            errors.append((rel_prefix or src_dir, f"cannot list directory: {exc}"))
            return
        for name in names:
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            try:
                name.encode("utf-8")
            except UnicodeEncodeError:
                errors.append((repr(rel), "path must contain only printable ASCII characters (0x20-0x7E)"))
                continue
            if not is_printable_ascii(name):
                errors.append((rel, "path must contain only printable ASCII characters (0x20-0x7E)"))
                continue
            if "\\" in name or ":" in name:
                errors.append((rel, "filename must not contain '\\' or ':'"))
                continue
            if name in ("", ".", ".."):
                errors.append((rel, "invalid path segment"))
                continue
            full = os.path.join(cur_dir, name)
            try:
                st = os.lstat(full)
            except OSError as exc:
                errors.append((rel, f"cannot stat entry: {exc}"))
                continue
            if stat.S_ISLNK(st.st_mode):
                errors.append((rel, "symlink is not allowed"))
                continue
            if name.startswith("."):
                warnings.append((rel, "skipping hidden entry"))
                continue
            if stat.S_ISDIR(st.st_mode):
                walk(full, rel)
                continue
            if not stat.S_ISREG(st.st_mode):
                errors.append((rel, "only regular files and directories are allowed"))
                continue

            # The client matches asset extensions case-insensitively but text
            # extensions (.js/.json/.tpl/.css/.txt) case-sensitively.
            raw_ext = os.path.splitext(name)[1]
            is_asset = rel.startswith("assets/")
            ext = raw_ext.lower() if is_asset else raw_ext
            if is_asset:
                if ext not in ASSET_EXTENSIONS:
                    warnings.append((rel, "unsupported asset extension, excluded"))
                    continue
            else:
                if ext not in TEXT_EXTENSIONS:
                    warnings.append((rel, "unsupported file extension outside assets/, excluded"))
                    continue

            lower_rel = rel.lower()
            prev_rel = seen_lower.get(lower_rel)
            if prev_rel is not None:
                errors.append((rel, f"case-insensitive duplicate path of '{prev_rel}'"))
                continue
            seen_lower[lower_rel] = rel

            file_count += 1
            total_bytes += st.st_size
            if total_bytes > MAX_UNPACKED_BYTES:
                if not oversize_reported:
                    errors.append(
                        (
                            rel,
                            f"unpacked package size exceeds {MAX_UNPACKED_BYTES} bytes",
                        )
                    )
                    oversize_reported = True
                continue

            try:
                with open(full, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                errors.append((rel, f"cannot read file: {exc}"))
                continue

            if not is_asset:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError as exc:
                    errors.append((rel, f"text file is not valid UTF-8: {exc}"))
                    continue
                if ext == ".json":
                    try:
                        parsed_json[rel] = json.loads(text)
                    except json.JSONDecodeError as exc:
                        errors.append((rel, f"invalid JSON: {exc}"))
                        continue

            files[rel] = data

    walk(src_dir, "")

    if file_count > MAX_FILES:
        errors.append(("package", f"file count {file_count} exceeds limit of {MAX_FILES}"))

    return files, parsed_json


def build_deterministic_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in sorted(files.keys(), key=lambda p: p.encode("utf-8")):
            zi = zipfile.ZipInfo(filename=rel, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            zi.comment = b""
            zi.extra = b""
            zf.writestr(zi, files[rel], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def assemble_manifest(
    meta: dict[str, Any],
    *,
    sha256_hex: str,
    size: int,
    icon_hash12: str | None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "manifest_version": 2,
        "name": meta["name"],
    }
    if "name_i18n" in meta:
        manifest["name_i18n"] = meta["name_i18n"]
    if icon_hash12 is not None:
        manifest["icon"] = f"/miniapp/icon-{icon_hash12}"
    manifest["version"] = meta["version"]
    if "changelog" in meta:
        manifest["changelog"] = meta["changelog"]
    if "changelog_i18n" in meta:
        manifest["changelog_i18n"] = meta["changelog_i18n"]
    if "owner_agent_id" in meta:
        manifest["owner_agent_id"] = meta["owner_agent_id"]
    manifest["runtime"] = meta["runtime"]
    manifest["package"] = f"/miniapp/pkg/{sha256_hex}"
    manifest["sha256"] = sha256_hex
    manifest["size"] = size
    return manifest


def serialize_manifest(manifest: dict[str, Any]) -> bytes:
    return (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def load_releases(dist_dir: str, errors: list[tuple[str, str]]) -> list[dict[str, Any]]:
    releases_path = os.path.join(dist_dir, "releases.json")
    if not os.path.exists(releases_path):
        return []
    try:
        with open(releases_path, "rb") as fh:
            data = json.loads(fh.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append((releases_path, f"cannot parse release history: {exc}"))
        return []
    if not isinstance(data, list):
        errors.append((releases_path, "release history must be a JSON list"))
        return []
    for idx, entry in enumerate(data):
        if (
            not isinstance(entry, dict)
            or parse_semver(entry.get("version")) is None
            or not isinstance(entry.get("sha256"), str)
            or not SHA256_RE.fullmatch(entry["sha256"])
            or not is_strict_int(entry.get("size"))
            or not isinstance(entry.get("manifest"), dict)
            or not _manifest_record_ok(entry["manifest"], entry["version"], entry["sha256"], entry["size"])
            or not isinstance(entry.get("rolled_back"), bool)
        ):
            errors.append((f"{releases_path}[{idx}]", "malformed release record"))
            return []
    return data


def _manifest_record_ok(manifest: dict[str, Any], version: str, sha256_hex: str, size: int) -> bool:
    icon = manifest.get("icon")
    return (
        manifest.get("manifest_version") == 2
        and manifest.get("version") == version
        and manifest.get("sha256") == sha256_hex
        and manifest.get("size") == size
        and manifest.get("package") == f"/miniapp/pkg/{sha256_hex}"
        and (icon is None or (isinstance(icon, str) and ICON_URL_RE.fullmatch(icon) is not None))
    )


def _live_releases(releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in releases if not r["rolled_back"]]


def _check_version_progression(
    manifest: dict[str, Any],
    releases: list[dict[str, Any]],
    meta_path: str,
    errors: list[tuple[str, str]],
) -> bool:
    """Return True if this build is identical to the newest live release.

    Identical means the whole manifest matches (package bytes and every
    metadata field), so a metadata-only change still needs a new version.
    """
    version = manifest["version"]
    live = _live_releases(releases)
    if live and live[-1]["manifest"] == manifest:
        return True
    for entry in releases:
        if compare_semver(version, entry["version"]) <= 0:
            errors.append(
                (
                    meta_path,
                    f"version {version} must be greater than existing release {entry['version']}; "
                    "raise version in miniapp.meta.json",
                )
            )
            return False
    return False


def prune_dist(dist_dir: str, releases: list[dict[str, Any]]) -> None:
    kept = _live_releases(releases)[-RETENTION_LIVE_RELEASES:]
    kept_pkgs = {r["sha256"] for r in kept}
    kept_icons: set[str] = set()
    for r in kept:
        icon_url = r["manifest"].get("icon")
        if isinstance(icon_url, str):
            m = ICON_URL_RE.fullmatch(icon_url)
            if m:
                kept_icons.add(m.group(1))

    pkg_dir = os.path.join(dist_dir, "pkg")
    if os.path.isdir(pkg_dir):
        for name in os.listdir(pkg_dir):
            if SHA256_RE.fullmatch(name) and name not in kept_pkgs:
                full = os.path.join(pkg_dir, name)
                if os.path.isfile(full) and not os.path.islink(full):
                    os.unlink(full)

    icon_dir = os.path.join(dist_dir, "icon")
    if os.path.isdir(icon_dir):
        for name in os.listdir(icon_dir):
            if ICON_HASH_RE.fullmatch(name) and name not in kept_icons:
                full = os.path.join(icon_dir, name)
                if os.path.isfile(full) and not os.path.islink(full):
                    os.unlink(full)


def _emit_diagnostics(
    warnings: list[tuple[str, str]],
    errors: list[tuple[str, str]],
    err_stream: Any,
) -> None:
    for path, reason in warnings:
        print(f"warning: {path}: {reason}", file=err_stream)
    for path, reason in errors:
        print(f"error: {path}: {reason}", file=err_stream)


def _file_equals(path: str, data: bytes) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read() == data
    except OSError:
        return False


def run_build(
    src_dir: str,
    meta_path: str,
    dist_dir: str,
    *,
    check_only: bool = False,
    out_stream: Any = None,
    err_stream: Any = None,
) -> int:
    out = out_stream if out_stream is not None else sys.stdout
    err = err_stream if err_stream is not None else sys.stderr
    errors: list[tuple[str, str]] = []
    warnings: list[tuple[str, str]] = []

    meta_result = load_and_validate_meta(meta_path, errors)
    files, parsed_json = collect_package_files(src_dir, errors, warnings)
    if "app.json" in parsed_json or not errors:
        validate_app_json(parsed_json, set(files.keys()), errors)

    if errors or meta_result is None:
        _emit_diagnostics(warnings, errors, err)
        return 1

    meta, icon_info = meta_result
    zip_bytes = build_deterministic_zip(files)
    if len(zip_bytes) < 1 or len(zip_bytes) > MAX_ZIP_BYTES:
        errors.append(("package", f"zip size {len(zip_bytes)} exceeds limit of {MAX_ZIP_BYTES} bytes"))
        _emit_diagnostics(warnings, errors, err)
        return 1

    sha256_hex = hashlib.sha256(zip_bytes).hexdigest()
    icon_hash12 = icon_info[1] if icon_info is not None else None
    manifest = assemble_manifest(
        meta,
        sha256_hex=sha256_hex,
        size=len(zip_bytes),
        icon_hash12=icon_hash12,
    )
    if not PACKAGE_URL_RE.fullmatch(manifest["package"]) or len(manifest["package"]) > 512:
        errors.append(("manifest:package", "generated package path is invalid"))
    manifest_bytes = serialize_manifest(manifest)
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        errors.append(("manifest", f"manifest size {len(manifest_bytes)} exceeds {MAX_MANIFEST_BYTES} bytes"))
    if errors:
        _emit_diagnostics(warnings, errors, err)
        return 1

    if check_only:
        releases = load_releases(dist_dir, errors)
        if not errors:
            _check_version_progression(manifest, releases, meta_path, errors)
        _emit_diagnostics(warnings, errors, err)
        if errors:
            return 1
        print(f"ok {meta['version']} sha256={sha256_hex} size={len(zip_bytes)}", file=out)
        return 0

    with dist_lock(dist_dir):
        releases = load_releases(dist_dir, errors)
        if not errors:
            reconcile_manifest(dist_dir, releases, errors)
        if errors:
            _emit_diagnostics(warnings, errors, err)
            return 1
        is_noop = _check_version_progression(manifest, releases, meta_path, errors)
        if errors:
            _emit_diagnostics(warnings, errors, err)
            return 1
        pkg_path = os.path.join(dist_dir, "pkg", sha256_hex)
        manifest_path = os.path.join(dist_dir, "clawchat-miniapp.json")
        icon_ok = icon_info is None or os.path.isfile(os.path.join(dist_dir, "icon", icon_info[1]))
        if is_noop and os.path.isfile(pkg_path) and icon_ok and _file_equals(manifest_path, manifest_bytes):
            _emit_diagnostics(warnings, errors, err)
            print(f"already current {meta['version']} sha256={sha256_hex} size={len(zip_bytes)}", file=out)
            return 0

        # Write order: package (+ optional icon) -> releases.json -> manifest.
        if not os.path.exists(pkg_path):
            atomic_write_bytes(pkg_path, zip_bytes)
        if icon_info is not None:
            icon_bytes, icon_hash = icon_info
            icon_path = os.path.join(dist_dir, "icon", icon_hash)
            if not os.path.exists(icon_path):
                atomic_write_bytes(icon_path, icon_bytes)

        next_releases = list(releases)
        if not is_noop:
            next_releases.append(
                {
                    "version": meta["version"],
                    "sha256": sha256_hex,
                    "size": len(zip_bytes),
                    "manifest": manifest,
                    "rolled_back": False,
                }
            )
        releases_bytes = (json.dumps(next_releases, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        atomic_write_bytes(os.path.join(dist_dir, "releases.json"), releases_bytes)
        atomic_write_bytes(manifest_path, manifest_bytes)
        prune_dist(dist_dir, next_releases)

    _emit_diagnostics(warnings, errors, err)
    print(f"manifest: {manifest_path}", file=out)
    print(f"version:  {meta['version']}", file=out)
    print(f"sha256:   {sha256_hex}", file=out)
    print(f"size:     {len(zip_bytes)}", file=out)
    print(f"package:  {manifest['package']}", file=out)
    return 0


def run_rollback(
    dist_dir: str,
    *,
    out_stream: Any = None,
    err_stream: Any = None,
) -> int:
    out = out_stream if out_stream is not None else sys.stdout
    err = err_stream if err_stream is not None else sys.stderr
    errors: list[tuple[str, str]] = []

    releases_path = os.path.join(dist_dir, "releases.json")
    if not os.path.isfile(releases_path):
        errors.append((releases_path, "no release history found"))
        _emit_diagnostics([], errors, err)
        return 1

    with dist_lock(dist_dir):
        releases = load_releases(dist_dir, errors)
        repaired = False if errors else reconcile_manifest(dist_dir, releases, errors)
        if errors:
            _emit_diagnostics([], errors, err)
            return 1
        if repaired:
            # An earlier build or rollback stopped after writing the history:
            # finishing it is this run's whole effect, never a second step back.
            current = _live_releases(releases)[-1]
            print(f"repaired: manifest now matches release {current['version']} "
                  "(an earlier run was interrupted); run --rollback again if you still need to go back",
                  file=out)
            return 0
        live = _live_releases(releases)
        if len(live) < 2:
            errors.append((releases_path, "need at least 2 live releases to roll back"))
            _emit_diagnostics([], errors, err)
            return 1

        previous = live[-2]
        prev_pkg = os.path.join(dist_dir, "pkg", previous["sha256"])
        if not os.path.isfile(prev_pkg):
            errors.append((prev_pkg, "previous release package file is missing"))
            _emit_diagnostics([], errors, err)
            return 1
        prev_icon = ICON_URL_RE.fullmatch(previous["manifest"].get("icon") or "")
        if prev_icon and not os.path.isfile(os.path.join(dist_dir, "icon", prev_icon.group(1))):
            errors.append((prev_pkg, "previous release icon file is missing"))
            _emit_diagnostics([], errors, err)
            return 1

        next_releases = [dict(r) for r in releases]
        # Mark the newest live release as rolled back.
        for idx in range(len(next_releases) - 1, -1, -1):
            if not next_releases[idx]["rolled_back"]:
                next_releases[idx]["rolled_back"] = True
                break

        manifest = previous["manifest"]
        manifest_bytes = serialize_manifest(manifest)
        releases_bytes = (json.dumps(next_releases, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        manifest_path = os.path.join(dist_dir, "clawchat-miniapp.json")
        atomic_write_bytes(releases_path, releases_bytes)
        atomic_write_bytes(manifest_path, manifest_bytes)
        prune_dist(dist_dir, next_releases)

    print(f"manifest: {manifest_path}", file=out)
    print(f"version:  {previous['version']}", file=out)
    print(f"sha256:   {previous['sha256']}", file=out)
    print(f"size:     {previous['size']}", file=out)
    print(f"package:  {manifest['package']}", file=out)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build, validate, or roll back a ClawChat mini app package (manifest v2).",
    )
    parser.add_argument("--check", action="store_true", help="validate and build in memory; write nothing")
    parser.add_argument("--rollback", action="store_true", help="roll back manifest to the previous live release")
    parser.add_argument("--src", default=DEFAULT_SRC, help="mini app source directory (default: <example>/miniapp)")
    parser.add_argument("--meta", default=DEFAULT_META, help="metadata JSON path (default: <example>/miniapp.meta.json)")
    parser.add_argument("--dist", default=DEFAULT_DIST, help="output dist directory (default: <example>/dist)")
    args = parser.parse_args(argv)
    if args.check and args.rollback:
        parser.error("--check and --rollback cannot be used together")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.rollback:
            return run_rollback(args.dist)
        return run_build(args.src, args.meta, args.dist, check_only=args.check)
    except LockUnavailable as exc:
        print(f"error: {args.dist}: {exc}; refusing to write", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
