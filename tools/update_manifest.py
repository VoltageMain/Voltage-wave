import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META = os.path.join(ROOT, "plugin", "metainfo.yml")
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")
MANIFEST = os.path.join(ROOT, "update.json")
REPO = "https://github.com/VoltageMain/Voltage-wave"


def meta_value(key):
    if not os.path.isfile(META):
        return ""
    for line in open(META, encoding="utf-8"):
        if line.startswith(key + ":"):
            value = line.split(":", 1)[1].strip()
            return value.strip('"').strip("'")
    return ""


def changelog_items(version):
    if not os.path.isfile(CHANGELOG):
        return []
    text = open(CHANGELOG, encoding="utf-8").read()
    match = re.search(r"^##\s+" + re.escape(version) + r"\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    if not match:
        return []
    items = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if line.startswith("- "):
            items.append(line[2:].strip())
    return items


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else meta_value("version")
    if not version:
        raise SystemExit("no version found")
    app_version = meta_value("app_version").lstrip(">= ").strip()
    manifest = {
        "version": version,
        "min_app_version": app_version,
        "url": "%s/releases/download/v%s/Voltage_Wave_%s.elyx" % (REPO, version, version),
        "changelog": changelog_items(version),
    }
    with open(MANIFEST, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(manifest["url"])


if __name__ == "__main__":
    main()
