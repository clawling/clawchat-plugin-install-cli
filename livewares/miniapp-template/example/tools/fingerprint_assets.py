#!/usr/bin/env python3
"""Fingerprint static assets and render web/public/index.html.

Hashes the served bytes of each asset, writes web/public/assets/<name>.<hash>.<ext>,
web/public/asset-manifest.json and web/public/index.html (from index.template.html,
replacing {{asset:<logical name>}} placeholders). Python standard library only.
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
SRC = os.path.join(WEB, "assets-src")
OUT = os.path.join(WEB, "public")
HELPER = "clawchat-miniapp.js"
ASSETS = ["app.css", HELPER, "app.js"]


def source_path(name):
    path = os.path.join(SRC, name)
    if name == HELPER and not os.path.exists(path):
        # Running inside the template tree: use the helper shipped next to example/.
        path = os.path.join(os.path.dirname(ROOT), HELPER)
    return path


def hashed_name(name, data):
    stem, ext = os.path.splitext(name)
    return "%s.%s%s" % (stem, hashlib.sha256(data).hexdigest()[:12], ext)


def write_if_changed(path, data):
    if os.path.exists(path):
        with open(path, "rb") as fh:
            if fh.read() == data:
                return
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def prepare():
    os.makedirs(os.path.join(OUT, "assets"), exist_ok=True)
    mapping = {}
    for name in ASSETS:
        with open(source_path(name), "rb") as fh:
            data = fh.read()
        public = "assets/" + hashed_name(name, data)
        # Same hashed path always holds the same bytes; old hashes stay for in-flight pages.
        write_if_changed(os.path.join(OUT, public), data)
        mapping[name] = "/" + public
    with open(os.path.join(WEB, "index.template.html"), encoding="utf-8") as fh:
        template = fh.read()

    def replace(match):
        name = match.group(1)
        if name not in mapping:
            raise KeyError("unknown asset placeholder: " + name)
        return mapping[name]

    html = re.sub(r"\{\{asset:([\w.-]+)\}\}", replace, template)
    write_if_changed(os.path.join(OUT, "index.html"), html.encode("utf-8"))
    manifest = json.dumps(mapping, indent=2, sort_keys=True) + "\n"
    write_if_changed(os.path.join(OUT, "asset-manifest.json"), manifest.encode("utf-8"))
    return mapping


if __name__ == "__main__":
    json.dump(prepare(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
