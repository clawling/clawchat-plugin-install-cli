"""Unit tests for livewares/miniapp-template/example/tools/build_miniapp.py."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

sys.dont_write_bytecode = True

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXAMPLE_SRC = os.path.join(REPO_ROOT, "livewares", "miniapp-template", "example")
BUILDER_PATH = os.path.join(EXAMPLE_SRC, "tools", "build_miniapp.py")

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import client_contract  # noqa: E402


def _load_builder():
    spec = importlib.util.spec_from_file_location("miniapp_build_under_test", BUILDER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


builder = _load_builder()


class BuildMiniAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dirs: list[str] = []

    def tearDown(self) -> None:
        for d in self._tmp_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def _fresh_example(self) -> str:
        tmp = tempfile.mkdtemp(prefix="miniapp-build-test-")
        self._tmp_dirs.append(tmp)
        dst = os.path.join(tmp, "example")
        shutil.copytree(
            EXAMPLE_SRC,
            dst,
            ignore=shutil.ignore_patterns("dist", "data", "__pycache__"),
        )
        return dst

    def _run_build(self, example_dir: str, *, check_only: bool = False) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        rc = builder.run_build(
            os.path.join(example_dir, "miniapp"),
            os.path.join(example_dir, "miniapp.meta.json"),
            os.path.join(example_dir, "dist"),
            check_only=check_only,
            out_stream=out,
            err_stream=err,
        )
        return rc, out.getvalue(), err.getvalue()

    def _run_rollback(self, example_dir: str) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        rc = builder.run_rollback(
            os.path.join(example_dir, "dist"),
            out_stream=out,
            err_stream=err,
        )
        return rc, out.getvalue(), err.getvalue()

    def _mutate_meta(self, example_dir: str, **updates) -> dict:
        meta_path = os.path.join(example_dir, "miniapp.meta.json")
        with open(meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
        meta.update(updates)
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)
        return meta

    def _mutate_app_json(self, example_dir: str, mutator) -> None:
        app_path = os.path.join(example_dir, "miniapp", "app.json")
        with open(app_path, encoding="utf-8") as fh:
            app = json.load(fh)
        mutator(app)
        with open(app_path, "w", encoding="utf-8") as fh:
            json.dump(app, fh, ensure_ascii=False, indent=2)

    def test_shipped_example_builds_and_passes_client_contract(self) -> None:
        ex = self._fresh_example()
        rc, out, err = self._run_build(ex)
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("version:  1.0.0", out)

        manifest_path = os.path.join(ex, "dist", "clawchat-miniapp.json")
        with open(manifest_path, "rb") as fh:
            manifest_bytes = fh.read()
        manifest = client_contract.validate_manifest_v2(manifest_bytes)
        self.assertEqual(manifest["manifest_version"], 2)
        self.assertEqual(manifest["version"], "1.0.0")
        self.assertEqual(manifest["package"], f"/miniapp/pkg/{manifest['sha256']}")

        pkg_path = os.path.join(ex, "dist", "pkg", manifest["sha256"])
        with open(pkg_path, "rb") as fh:
            pkg_bytes = fh.read()
        files = client_contract.validate_package_zip(pkg_bytes, manifest)
        self.assertIn("app.json", files)
        self.assertIn("pages/notes.js", files)
        self.assertIn("pages/notes.tpl", files)
        self.assertIn("assets/tab-notes.png", files)

    def test_deterministic_zip_across_two_fresh_copies(self) -> None:
        ex1 = self._fresh_example()
        ex2 = self._fresh_example()
        self.assertEqual(self._run_build(ex1)[0], 0)
        self.assertEqual(self._run_build(ex2)[0], 0)

        with open(os.path.join(ex1, "dist", "clawchat-miniapp.json"), encoding="utf-8") as fh:
            m1 = json.load(fh)
        with open(os.path.join(ex2, "dist", "clawchat-miniapp.json"), encoding="utf-8") as fh:
            m2 = json.load(fh)
        self.assertEqual(m1["sha256"], m2["sha256"])

        pkg_path = os.path.join(ex1, "dist", "pkg", m1["sha256"])
        with zipfile.ZipFile(pkg_path, "r") as zf:
            infos = zf.infolist()
            names = [zi.filename for zi in infos]
            self.assertEqual(names, sorted(names, key=lambda s: s.encode("utf-8")))
            for zi in infos:
                self.assertEqual(zi.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(zi.create_system, 3)
                self.assertEqual(zi.external_attr, 0o100644 << 16)
                self.assertEqual(zi.extra, b"")
                self.assertEqual(zi.comment, b"")

    def test_check_writes_nothing(self) -> None:
        ex = self._fresh_example()
        rc, out, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 0, msg=err)
        self.assertRegex(out.strip(), r"^ok 1\.0\.0 sha256=[0-9a-f]{64} size=\d+$")
        self.assertFalse(os.path.exists(os.path.join(ex, "dist")))

    def test_same_version_same_content_is_noop(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)
        rc, out, err = self._run_build(ex)
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("already current", out)
        with open(os.path.join(ex, "dist", "releases.json"), encoding="utf-8") as fh:
            releases = json.load(fh)
        self.assertEqual(len(releases), 1)

    def test_metadata_change_without_version_bump_fails(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)
        self._mutate_meta(ex, changelog="Edited without a new version")
        rc, _, err = self._run_build(ex)
        self.assertEqual(rc, 1)
        self.assertIn("raise version", err)

    def test_noop_rebuild_repairs_a_manifest_left_stale_by_a_crash(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)
        manifest_path = os.path.join(ex, "dist", "clawchat-miniapp.json")
        with open(manifest_path, "rb") as fh:
            good = fh.read()
        # Simulate a crash after releases.json was written but before the manifest.
        with open(manifest_path, "wb") as fh:
            fh.write(b'{"stale": true}\n')
        rc, out, err = self._run_build(ex)
        self.assertEqual(rc, 0, msg=err)
        with open(manifest_path, "rb") as fh:
            self.assertEqual(fh.read(), good)
        with open(os.path.join(ex, "dist", "releases.json"), encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)), 1)

    def test_interrupted_rollback_is_completed_by_running_it_again(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)
        self._mutate_meta(ex, version="1.1.0")
        self.assertEqual(self._run_build(ex)[0], 0)
        dist = os.path.join(ex, "dist")
        manifest_path = os.path.join(dist, "clawchat-miniapp.json")

        real_write = builder.atomic_write_bytes

        def fail_on_manifest(path, data):
            if os.path.basename(path) == "clawchat-miniapp.json":
                raise OSError("simulated crash before the manifest write")
            return real_write(path, data)

        builder.atomic_write_bytes = fail_on_manifest
        try:
            with self.assertRaises(OSError):
                self._run_rollback(ex)
        finally:
            builder.atomic_write_bytes = real_write
        with open(manifest_path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["version"], "1.1.0")

        rc, out, err = self._run_rollback(ex)
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("repaired", out)
        with open(manifest_path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["version"], "1.0.0")
        # Completing the interrupted rollback must not step back a second time.
        self.assertEqual(self._run_rollback(ex)[0], 1)

    def test_refuses_to_write_without_a_file_lock(self) -> None:
        ex = self._fresh_example()
        saved = (builder.fcntl, builder.msvcrt)
        builder.fcntl = None
        builder.msvcrt = None
        try:
            rc = builder.main([
                "--src", os.path.join(ex, "miniapp"),
                "--meta", os.path.join(ex, "miniapp.meta.json"),
                "--dist", os.path.join(ex, "dist"),
            ])
        finally:
            builder.fcntl, builder.msvcrt = saved
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(os.path.join(ex, "dist", "clawchat-miniapp.json")))

    def test_corrupt_release_history_fails_closed(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)
        releases_path = os.path.join(ex, "dist", "releases.json")
        with open(releases_path, encoding="utf-8") as fh:
            releases = json.load(fh)
        releases[0]["manifest"] = {}
        with open(releases_path, "w", encoding="utf-8") as fh:
            json.dump(releases, fh)
        self._mutate_meta(ex, version="1.1.0")
        self.assertEqual(self._run_build(ex)[0], 1)
        self.assertEqual(self._run_rollback(ex)[0], 1)

    def test_semver_precedence_follows_semver_2(self) -> None:
        ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                   "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.10.0"]
        for lo, hi in zip(ordered, ordered[1:]):
            self.assertEqual(builder.compare_semver(lo, hi), -1, msg=f"{lo} < {hi}")
            self.assertEqual(builder.compare_semver(hi, lo), 1, msg=f"{hi} > {lo}")
        self.assertEqual(builder.compare_semver("1.0.0+build.1", "1.0.0+build.2"), 0)

    def test_version_not_raised_fails(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)
        with open(os.path.join(ex, "miniapp", "pages", "about.css"), "a", encoding="utf-8") as fh:
            fh.write("\n/* change */\n")
        rc, _, err = self._run_build(ex)
        self.assertEqual(rc, 1)
        self.assertIn("raise version in miniapp.meta.json", err)

    def test_rollback_and_post_rollback_version_rule(self) -> None:
        ex = self._fresh_example()
        self.assertEqual(self._run_build(ex)[0], 0)

        # Rollback with only one live release fails.
        rc, _, err = self._run_rollback(ex)
        self.assertEqual(rc, 1)
        self.assertIn("error:", err)

        with open(os.path.join(ex, "dist", "clawchat-miniapp.json"), encoding="utf-8") as fh:
            m1 = json.load(fh)

        # Build 1.1.0
        with open(os.path.join(ex, "miniapp", "app.css"), "a", encoding="utf-8") as fh:
            fh.write("\n/* v1.1.0 */\n")
        self._mutate_meta(ex, version="1.1.0", changelog="Second release")
        self.assertEqual(self._run_build(ex)[0], 0)

        # Rollback back to 1.0.0
        rc, out, err = self._run_rollback(ex)
        self.assertEqual(rc, 0, msg=err)
        self.assertIn("version:  1.0.0", out)
        with open(os.path.join(ex, "dist", "clawchat-miniapp.json"), encoding="utf-8") as fh:
            m_after = json.load(fh)
        self.assertEqual(m_after["version"], "1.0.0")
        self.assertEqual(m_after["sha256"], m1["sha256"])

        with open(os.path.join(ex, "dist", "releases.json"), encoding="utf-8") as fh:
            releases = json.load(fh)
        self.assertFalse(releases[0]["rolled_back"])
        self.assertTrue(releases[1]["rolled_back"])

        # Next release must exceed rolled-back 1.1.0.
        self._mutate_meta(ex, version="1.0.5", changelog="Too low")
        rc, _, err = self._run_build(ex)
        self.assertEqual(rc, 1)
        self.assertIn("raise version in miniapp.meta.json", err)

        self._mutate_meta(ex, version="1.1.0", changelog="Same as rolled back")
        rc, _, err = self._run_build(ex)
        self.assertEqual(rc, 1)
        self.assertIn("raise version in miniapp.meta.json", err)

        self._mutate_meta(ex, version="1.2.0", changelog="Exceeds rolled back")
        rc, _, err = self._run_build(ex)
        self.assertEqual(rc, 0, msg=err)

    def test_retention_keeps_three_live_packages_and_preserves_other_files(self) -> None:
        ex = self._fresh_example()
        shas: list[str] = []
        for idx, ver in enumerate(["1.0.0", "1.1.0", "1.2.0", "1.3.0"]):
            if idx > 0:
                with open(os.path.join(ex, "miniapp", "app.css"), "a", encoding="utf-8") as fh:
                    fh.write(f"\n/* v{ver} */\n")
                self._mutate_meta(ex, version=ver, changelog=f"Release {ver}")
            rc, _, err = self._run_build(ex)
            self.assertEqual(rc, 0, msg=err)
            with open(os.path.join(ex, "dist", "clawchat-miniapp.json"), encoding="utf-8") as fh:
                shas.append(json.load(fh)["sha256"])
            if idx == 0:
                # Non-sha256 file in dist/pkg must never be deleted by retention.
                with open(os.path.join(ex, "dist", "pkg", "keep-me.txt"), "w", encoding="utf-8") as fh:
                    fh.write("keep")

        pkg_entries = set(os.listdir(os.path.join(ex, "dist", "pkg")))
        self.assertNotIn(shas[0], pkg_entries)
        for kept in shas[1:]:
            self.assertIn(kept, pkg_entries)
        self.assertIn("keep-me.txt", pkg_entries)

    def test_rejects_underscore_language_keys(self) -> None:
        for field in ("name_i18n", "changelog_i18n"):
            with self.subTest(field=field):
                ex = self._fresh_example()
                self._mutate_meta(ex, **{field: {"zh_Hant": "隨手記"}})
                rc, _, err = self._run_build(ex, check_only=True)
                self.assertEqual(rc, 1)
                self.assertIn('use "zh-Hant"', err)
        ex = self._fresh_example()

        def use_underscore(app):
            app["tabBar"]["list"][0]["text_i18n"] = {"zh_Hant": "筆記"}

        self._mutate_app_json(ex, use_underscore)
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn('use "zh-Hant"', err)

    def test_rejects_symlink(self) -> None:
        ex = self._fresh_example()
        os.symlink("app.json", os.path.join(ex, "miniapp", "link.json"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("symlink", err)

    def test_rejects_backslash_and_colon_in_filenames(self) -> None:
        for bad_name in ("bad\\name.txt", "bad:name.txt"):
            with self.subTest(bad_name=bad_name):
                ex = self._fresh_example()
                with open(os.path.join(ex, "miniapp", bad_name), "w", encoding="utf-8") as fh:
                    fh.write("x")
                rc, _, err = self._run_build(ex, check_only=True)
                self.assertEqual(rc, 1)
                self.assertIn("error:", err)

    def test_rejects_missing_page_tpl(self) -> None:
        ex = self._fresh_example()
        os.unlink(os.path.join(ex, "miniapp", "pages", "welcome.tpl"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("pages/welcome.tpl", err)

    def test_rejects_entry_not_in_pages(self) -> None:
        ex = self._fresh_example()
        self._mutate_app_json(ex, lambda app: app.__setitem__("entry", "ghost"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("app.json:entry", err)

    def test_rejects_tabbar_item_count_out_of_range(self) -> None:
        ex1 = self._fresh_example()
        self._mutate_app_json(ex1, lambda app: app["tabBar"].__setitem__("list", app["tabBar"]["list"][:1]))
        rc, _, err = self._run_build(ex1, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("tabBar.list", err)

        ex6 = self._fresh_example()
        for i in range(4):
            p = f"extra{i}"
            with open(os.path.join(ex6, "miniapp", "pages", f"{p}.js"), "w", encoding="utf-8") as fh:
                fh.write("Page({});\n")
            with open(os.path.join(ex6, "miniapp", "pages", f"{p}.tpl"), "w", encoding="utf-8") as fh:
                fh.write("<view/>\n")

        def add_six_tabs(app):
            app["pages"].extend([f"extra{i}" for i in range(4)])
            for i in range(3):
                app["tabBar"]["list"].append(
                    {
                        "page": f"extra{i}",
                        "text": f"Tab {i}",
                        "icon": "assets/tab-notes.png",
                        "selectedIcon": "assets/tab-notes-on.png",
                    }
                )

        self._mutate_app_json(ex6, add_six_tabs)
        rc, _, err = self._run_build(ex6, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("tabBar.list", err)

    def test_rejects_tab_page_not_in_pages(self) -> None:
        ex = self._fresh_example()
        self._mutate_app_json(ex, lambda app: app["tabBar"]["list"][0].__setitem__("page", "missing"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("tabBar.list[0].page", err)

    def test_rejects_bad_color(self) -> None:
        ex = self._fresh_example()
        self._mutate_app_json(ex, lambda app: app["window"].__setitem__("backgroundColor", "#FFF"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("backgroundColor", err)

    def test_rejects_unknown_route_page(self) -> None:
        ex = self._fresh_example()
        self._mutate_app_json(ex, lambda app: app["routes"][0].__setitem__("page", "nonexistent"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("routes[0].page", err)

    def test_rejects_bad_semver_and_runtime(self) -> None:
        for field, bad_val in (("version", "1.0"), ("runtime", 0), ("runtime", True)):
            with self.subTest(field=field, bad_val=bad_val):
                ex = self._fresh_example()
                self._mutate_meta(ex, **{field: bad_val})
                rc, _, err = self._run_build(ex, check_only=True)
                self.assertEqual(rc, 1)
                self.assertIn(field, err)

    def test_rejects_too_many_files(self) -> None:
        ex = self._fresh_example()
        extra_dir = os.path.join(ex, "miniapp", "lib", "many")
        os.makedirs(extra_dir, exist_ok=True)
        for i in range(301):
            with open(os.path.join(extra_dir, f"f{i:03d}.txt"), "w", encoding="utf-8") as fh:
                fh.write("x")
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("file count", err)

    def test_rejects_oversize_unpacked_package(self) -> None:
        ex = self._fresh_example()
        sparse_path = os.path.join(ex, "miniapp", "assets", "big.png")
        with open(sparse_path, "wb") as fh:
            fh.truncate(builder.MAX_UNPACKED_BYTES + 1)
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("unpacked package size", err)

    def test_rejects_bad_json(self) -> None:
        ex = self._fresh_example()
        with open(os.path.join(ex, "miniapp", "pages", "note.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("invalid JSON", err)

    def test_rejects_bad_window_in_undeclared_page_json(self) -> None:
        ex = self._fresh_example()
        with open(os.path.join(ex, "miniapp", "pages", "draft.json"), "w", encoding="utf-8") as fh:
            json.dump({"navigationStyle": "none"}, fh)
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("pages/draft.json", err)

    def test_rejects_non_printable_ascii_filename(self) -> None:
        ex = self._fresh_example()
        bad_rel = "lib/café.txt"
        with open(os.path.join(ex, "miniapp", "lib", "café.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn(bad_rel, err)
        self.assertIn("ASCII", err)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("lib/café.txt", b"x")
        with self.assertRaisesRegex(client_contract.ContractError, "ASCII"):
            client_contract.validate_package_zip(buf.getvalue())

    def test_excludes_uppercase_text_extension_like_the_client(self) -> None:
        ex = self._fresh_example()
        with open(os.path.join(ex, "miniapp", "lib", "extra.JS"), "w", encoding="utf-8") as fh:
            fh.write("module.exports = 1;\n")
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 0, err)
        self.assertIn("lib/extra.JS", err)
        self.assertIn("excluded", err)

    def test_rejects_case_insensitive_duplicate_paths(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("lib/Helper.js", b"module.exports = 1;\n")
            zf.writestr("lib/helper.js", b"module.exports = 2;\n")
        with self.assertRaisesRegex(client_contract.ContractError, "duplicate entry"):
            client_contract.validate_package_zip(buf.getvalue())

        ex = self._fresh_example()
        p1 = os.path.join(ex, "miniapp", "lib", "Helper.js")
        p2 = os.path.join(ex, "miniapp", "lib", "helper.js")
        with open(p1, "w", encoding="utf-8") as fh:
            fh.write("module.exports = 1;\n")
        with open(p2, "w", encoding="utf-8") as fh:
            fh.write("module.exports = 2;\n")
        if os.path.samefile(p1, p2):
            self.skipTest("filesystem is case-insensitive")
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("lib/helper.js", err)
        self.assertIn("lib/Helper.js", err)
        self.assertIn("duplicate", err)

    def test_rejects_too_many_routes(self) -> None:
        ex = self._fresh_example()
        many = [{"match": f"#/r{i}", "page": "note"} for i in range(51)]
        self._mutate_app_json(ex, lambda app: app.__setitem__("routes", many))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("app.json:routes", err)
        self.assertIn("50", err)

    def test_rejects_route_match_too_long(self) -> None:
        ex = self._fresh_example()
        long_match = "#/" + ("a" * 199)
        self._mutate_app_json(ex, lambda app: app["routes"][0].__setitem__("match", long_match))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("app.json:routes[0].match", err)
        self.assertIn("200", err)

    def test_rejects_route_match_with_query_mark(self) -> None:
        ex = self._fresh_example()
        self._mutate_app_json(ex, lambda app: app["routes"][0].__setitem__("match", "#/note/:id?foo=1"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("app.json:routes[0].match", err)
        self.assertIn("?", err)

    def test_rejects_route_match_root_or_empty_segment(self) -> None:
        for bad_match in ("#/", "#/note/", "#/note//id"):
            with self.subTest(bad_match=bad_match):
                ex = self._fresh_example()
                self._mutate_app_json(ex, lambda app, m=bad_match: app["routes"][0].__setitem__("match", m))
                rc, _, err = self._run_build(ex, check_only=True)
                self.assertEqual(rc, 1)
                self.assertIn("app.json:routes[0].match", err)

    def test_rejects_route_invalid_param_segment(self) -> None:
        for bad_match in ("#/note/:1bad", "#/note/:a-b", "#/note/:"):
            with self.subTest(bad_match=bad_match):
                ex = self._fresh_example()
                self._mutate_app_json(ex, lambda app, m=bad_match: app["routes"][0].__setitem__("match", m))
                rc, _, err = self._run_build(ex, check_only=True)
                self.assertEqual(rc, 1)
                self.assertIn("app.json:routes[0].match", err)
                self.assertIn("invalid parameter", err)

    def test_rejects_route_duplicate_param_name(self) -> None:
        ex = self._fresh_example()
        self._mutate_app_json(ex, lambda app: app["routes"][0].__setitem__("match", "#/note/:id/copy/:id"))
        rc, _, err = self._run_build(ex, check_only=True)
        self.assertEqual(rc, 1)
        self.assertIn("app.json:routes[0].match", err)
        self.assertIn(":id", err)

    def test_client_contract_rejects_invalid_routes(self) -> None:
        def build_zip_with_routes(routes):
            ex = self._fresh_example()
            self._mutate_app_json(ex, lambda app: app.__setitem__("routes", routes))
            files, _ = builder.collect_package_files(os.path.join(ex, "miniapp"), [], [])
            return builder.build_deterministic_zip(files)

        bad_cases = [
            ([{"match": f"#/r{i}", "page": "note"} for i in range(51)], "too many routes"),
            ([{"match": "#/" + ("a" * 199), "page": "note"}], "exceeds 200"),
            ([{"match": "#/note/:id?x=1", "page": "note"}], "must not contain"),
            ([{"match": "#/", "page": "note"}], "empty segment"),
            ([{"match": "#/note/:1bad", "page": "note"}], "invalid param"),
            ([{"match": "#/note/:id/:id", "page": "note"}], "duplicate param"),
        ]
        for routes, pattern in bad_cases:
            with self.subTest(pattern=pattern):
                with self.assertRaisesRegex(client_contract.ContractError, pattern):
                    client_contract.validate_package_zip(build_zip_with_routes(routes))


if __name__ == "__main__":
    unittest.main()
