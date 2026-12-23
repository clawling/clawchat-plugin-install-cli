"""Mirrors the ClawChat app's manifest v2 / package validation; keep in sync."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import zipfile
from typing import Any

MAX_MANIFEST_BYTES = 64 * 1024
MAX_ZIP_BYTES = 5_242_880
MAX_UNPACKED_BYTES = 20 * 1024 * 1024
MAX_FILES = 300
MAX_NAME_UTF16 = 64
MAX_CHANGELOG_UTF16 = 300
MAX_TAB_TEXT_UTF16 = 16
MAX_PACKAGE_PATH_LEN = 512
MAX_SEMVER_LEN = 64
MAX_SEMVER_NUM_DIGITS = 9
MAX_ROUTES = 50
MAX_ROUTE_MATCH_LEN = 200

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
SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
PACKAGE_URL_RE = re.compile(r"^(/[A-Za-z0-9._~-]+)+$", re.ASCII)
PAGE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$", re.ASCII)
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$", re.ASCII)
ROUTE_PARAM_RE = re.compile(r"^:[A-Za-z_][A-Za-z0-9_]*$", re.ASCII)


def _is_printable_ascii(text: str) -> bool:
    return all(0x20 <= ord(ch) <= 0x7E for ch in text)


class ContractError(ValueError):
    """Raised when a manifest or package violates the ClawChat client contract."""


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_semver(version: Any) -> None:
    if not isinstance(version, str) or not version or len(version) > MAX_SEMVER_LEN:
        raise ContractError(f"invalid version length or type: {version!r}")
    match = SEMVER_RE.fullmatch(version)
    if not match:
        raise ContractError(f"version is not valid semver 2.0: {version!r}")
    major_s, minor_s, patch_s, pre_s = match.groups()
    if any(len(part) > MAX_SEMVER_NUM_DIGITS for part in (major_s, minor_s, patch_s)):
        raise ContractError(f"version numeric part exceeds {MAX_SEMVER_NUM_DIGITS} digits: {version!r}")
    if pre_s is not None:
        for ident in pre_s.split("."):
            if NUMERIC_IDENT_RE.fullmatch(ident) and len(ident) > MAX_SEMVER_NUM_DIGITS:
                raise ContractError(f"prerelease numeric id exceeds {MAX_SEMVER_NUM_DIGITS} digits: {version!r}")


def _check_i18n_map(obj: Any, field: str, max_len: int) -> None:
    if not isinstance(obj, dict):
        raise ContractError(f"{field} must be an object")
    for k, v in obj.items():
        if not isinstance(k, str) or not k.strip():
            raise ContractError(f"{field} has empty language key")
        if not isinstance(v, str) or not v.strip():
            raise ContractError(f"{field}.{k} must be non-blank string")
        if _utf16_len(v) > max_len:
            raise ContractError(f"{field}.{k} exceeds {max_len} UTF-16 units")


def _check_icon_url(icon: Any) -> None:
    if not isinstance(icon, str) or not icon.startswith("/") or icon.startswith("//"):
        raise ContractError(f"invalid icon path: {icon!r}")
    if "\\" in icon or ":" in icon:
        raise ContractError(f"icon path contains disallowed character: {icon!r}")
    segs = icon.split("/")[1:]
    if not segs or any(seg in ("", ".", "..") for seg in segs):
        raise ContractError(f"icon path contains invalid segment: {icon!r}")


def validate_manifest_v2(raw_bytes: bytes) -> dict[str, Any]:
    if len(raw_bytes) > MAX_MANIFEST_BYTES:
        raise ContractError(f"manifest exceeds {MAX_MANIFEST_BYTES} bytes")
    try:
        manifest = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"manifest is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ContractError("manifest must be a JSON object")

    mv = manifest.get("manifest_version")
    if not _is_strict_int(mv) or mv != 2:
        raise ContractError(f"manifest_version must be integer 2, got {mv!r}")

    name = manifest.get("name")
    if not isinstance(name, str) or not name.strip() or _utf16_len(name.strip()) > MAX_NAME_UTF16:
        raise ContractError(f"invalid name: {name!r}")

    if "name_i18n" in manifest:
        _check_i18n_map(manifest["name_i18n"], "name_i18n", MAX_NAME_UTF16)

    if "icon" in manifest:
        _check_icon_url(manifest["icon"])

    _check_semver(manifest.get("version"))

    if "changelog" in manifest:
        cl = manifest["changelog"]
        if not isinstance(cl, str) or not cl.strip() or _utf16_len(cl) > MAX_CHANGELOG_UTF16:
            raise ContractError(f"invalid changelog: {cl!r}")

    if "changelog_i18n" in manifest:
        _check_i18n_map(manifest["changelog_i18n"], "changelog_i18n", MAX_CHANGELOG_UTF16)

    if "owner_agent_id" in manifest:
        owner = manifest["owner_agent_id"]
        if not isinstance(owner, str) or not owner.strip():
            raise ContractError(f"invalid owner_agent_id: {owner!r}")

    runtime = manifest.get("runtime")
    if not _is_strict_int(runtime) or runtime < 1:
        raise ContractError(f"invalid runtime: {runtime!r}")

    sha256_hex = manifest.get("sha256")
    if not isinstance(sha256_hex, str) or not SHA256_RE.fullmatch(sha256_hex):
        raise ContractError(f"invalid sha256: {sha256_hex!r}")

    pkg = manifest.get("package")
    if (
        not isinstance(pkg, str)
        or len(pkg) > MAX_PACKAGE_PATH_LEN
        or not PACKAGE_URL_RE.fullmatch(pkg)
    ):
        raise ContractError(f"invalid package path: {pkg!r}")
    pkg_segs = pkg.split("/")[1:]
    if any(seg in (".", "..") for seg in pkg_segs):
        raise ContractError(f"package path contains dot segment: {pkg!r}")
    if pkg_segs[-1] != sha256_hex:
        raise ContractError("package path last segment must match sha256")

    size = manifest.get("size")
    if not _is_strict_int(size) or not (1 <= size <= MAX_ZIP_BYTES):
        raise ContractError(f"invalid size: {size!r}")

    return manifest


def _check_window(obj: Any, label: str, *, allow_dark: bool = True) -> None:
    if not isinstance(obj, dict):
        raise ContractError(f"{label} must be an object")
    if "navigationBarTitleText" in obj and not isinstance(obj["navigationBarTitleText"], str):
        raise ContractError(f"{label}.navigationBarTitleText must be a string")
    for key in ("navigationBarBackgroundColor", "backgroundColor"):
        if key in obj:
            val = obj[key]
            if not isinstance(val, str) or not HEX_COLOR_RE.fullmatch(val):
                raise ContractError(f"{label}.{key} invalid color: {val!r}")
    if "navigationBarTextStyle" in obj and obj["navigationBarTextStyle"] not in ("black", "white"):
        raise ContractError(f"{label}.navigationBarTextStyle invalid")
    if "navigationStyle" in obj and obj["navigationStyle"] not in ("default", "custom"):
        raise ContractError(f"{label}.navigationStyle invalid")
    if "dark" in obj:
        if not allow_dark:
            raise ContractError(f"{label}.dark cannot nest")
        _check_window(obj["dark"], f"{label}.dark", allow_dark=False)


def validate_package_zip(zip_bytes: bytes, manifest: dict[str, Any] | None = None) -> dict[str, bytes]:
    if not (1 <= len(zip_bytes) <= MAX_ZIP_BYTES):
        raise ContractError(f"zip size out of range: {len(zip_bytes)}")
    if manifest is not None:
        actual_sha = hashlib.sha256(zip_bytes).hexdigest()
        if actual_sha != manifest["sha256"]:
            raise ContractError(f"sha256 mismatch: {actual_sha} != {manifest['sha256']}")
        if len(zip_bytes) != manifest["size"]:
            raise ContractError(f"size mismatch: {len(zip_bytes)} != {manifest['size']}")

    files: dict[str, bytes] = {}
    seen_lower: dict[str, str] = {}
    unpacked_total = 0

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_FILES:
            raise ContractError(f"too many files in zip: {len(infos)}")
        for zi in infos:
            name = zi.filename
            if zi.flag_bits & 0x1:
                raise ContractError(f"encrypted entry: {name}")
            if zi.is_dir() or name.endswith("/"):
                raise ContractError(f"directory entry not allowed: {name}")
            if not _is_printable_ascii(name):
                raise ContractError(f"entry path must be printable ASCII (0x20-0x7E): {name!r}")
            if name.startswith("/") or "\\" in name or ":" in name:
                raise ContractError(f"disallowed entry path: {name}")
            segs = name.split("/")
            if any(seg in ("", ".", "..") for seg in segs):
                raise ContractError(f"invalid path segment in entry: {name}")
            mode = zi.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ContractError(f"symlink entry not allowed: {name}")
            lower_name = name.lower()
            if lower_name in seen_lower:
                raise ContractError(
                    f"duplicate entry (case-insensitive): {name} conflicts with {seen_lower[lower_name]}"
                )
            seen_lower[lower_name] = name

            data = zf.read(zi)
            unpacked_total += len(data)
            if unpacked_total > MAX_UNPACKED_BYTES:
                raise ContractError(f"unpacked size exceeds {MAX_UNPACKED_BYTES}")

            raw_ext = os.path.splitext(name)[1]
            ext = raw_ext.lower() if name.startswith("assets/") else raw_ext
            if name.startswith("assets/"):
                if ext not in ASSET_EXTENSIONS:
                    raise ContractError(f"unexpected asset extension: {name}")
            else:
                if ext not in TEXT_EXTENSIONS:
                    raise ContractError(f"unexpected non-asset extension: {name}")
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise ContractError(f"non-UTF-8 text entry {name}: {exc}") from exc
                if ext == ".json":
                    try:
                        json.loads(text)
                    except json.JSONDecodeError as exc:
                        raise ContractError(f"invalid JSON entry {name}: {exc}") from exc

            files[name] = data

    if "app.json" not in files:
        raise ContractError("app.json missing from package")

    app = json.loads(files["app.json"].decode("utf-8"))
    if not isinstance(app, dict):
        raise ContractError("app.json must be an object")

    pages = app.get("pages")
    if not isinstance(pages, list) or not pages:
        raise ContractError("app.json pages must be a non-empty list")
    pages_set: set[str] = set()
    for p in pages:
        if not isinstance(p, str) or not PAGE_NAME_RE.fullmatch(p) or p in pages_set:
            raise ContractError(f"invalid or duplicate page name: {p!r}")
        pages_set.add(p)
        if f"pages/{p}.js" not in files:
            raise ContractError(f"missing pages/{p}.js")
        if f"pages/{p}.tpl" not in files:
            raise ContractError(f"missing pages/{p}.tpl")

    for path, data in files.items():
        if path.startswith("pages/") and path.endswith(".json"):
            _check_window(json.loads(data.decode("utf-8")), path)

    if "entry" in app:
        if not isinstance(app["entry"], str) or app["entry"] not in pages_set:
            raise ContractError(f"entry page not in pages: {app['entry']!r}")

    if "routes" in app:
        routes = app["routes"]
        if not isinstance(routes, list):
            raise ContractError("routes must be a list")
        if len(routes) > MAX_ROUTES:
            raise ContractError(f"too many routes: {len(routes)} > {MAX_ROUTES}")
        for idx, r in enumerate(routes):
            if not isinstance(r, dict):
                raise ContractError(f"routes[{idx}] must be an object")
            m = r.get("match")
            if not isinstance(m, str) or not m.startswith("#/"):
                raise ContractError(f"routes[{idx}].match invalid: {m!r}")
            if _utf16_len(m) > MAX_ROUTE_MATCH_LEN:
                raise ContractError(f"routes[{idx}].match exceeds {MAX_ROUTE_MATCH_LEN} chars")
            if "?" in m:
                raise ContractError(f"routes[{idx}].match must not contain '?': {m!r}")
            segs = m[2:].split("/")
            seen_params: set[str] = set()
            for seg in segs:
                if not seg:
                    raise ContractError(f"routes[{idx}].match has empty segment: {m!r}")
                if seg.startswith(":"):
                    if not ROUTE_PARAM_RE.fullmatch(seg):
                        raise ContractError(f"routes[{idx}].match invalid param {seg!r}")
                    param_name = seg[1:]
                    if param_name in seen_params:
                        raise ContractError(f"routes[{idx}].match duplicate param ':{param_name}'")
                    seen_params.add(param_name)
            if not isinstance(r.get("page"), str) or r.get("page") not in pages_set:
                raise ContractError(f"routes[{idx}].page not in pages: {r.get('page')!r}")

    if "window" in app:
        _check_window(app["window"], "window")

    if "tabBar" in app:
        tb = app["tabBar"]
        if not isinstance(tb, dict):
            raise ContractError("tabBar must be an object")
        for key in ("color", "selectedColor", "backgroundColor"):
            if key in tb and (not isinstance(tb[key], str) or not HEX_COLOR_RE.fullmatch(tb[key])):
                raise ContractError(f"tabBar.{key} invalid")
        if "dark" in tb:
            dark = tb["dark"]
            if not isinstance(dark, dict) or "dark" in dark:
                raise ContractError("tabBar.dark invalid")
            for key in ("color", "selectedColor", "backgroundColor"):
                if key in dark and (not isinstance(dark[key], str) or not HEX_COLOR_RE.fullmatch(dark[key])):
                    raise ContractError(f"tabBar.dark.{key} invalid")
        lst = tb.get("list")
        if not isinstance(lst, list) or not (2 <= len(lst) <= 5):
            raise ContractError("tabBar.list must have 2 to 5 items")
        seen_tab_pages: set[str] = set()
        for item in lst:
            if not isinstance(item, dict):
                raise ContractError("tabBar item must be an object")
            page = item.get("page")
            if page not in pages_set or page in seen_tab_pages:
                raise ContractError(f"invalid or duplicate tab page: {page!r}")
            seen_tab_pages.add(page)
            text = item.get("text")
            if not isinstance(text, str) or not text.strip() or _utf16_len(text) > MAX_TAB_TEXT_UTF16:
                raise ContractError(f"invalid tab text: {text!r}")
            if "text_i18n" in item:
                _check_i18n_map(item["text_i18n"], "tabBar.text_i18n", MAX_TAB_TEXT_UTF16)
            for icon_key in ("icon", "selectedIcon"):
                if icon_key in item:
                    ip = item[icon_key]
                    if not isinstance(ip, str) or not ip.startswith("assets/") or ip not in files:
                        raise ContractError(f"missing tab {icon_key}: {ip!r}")

    return files
