import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def collect(directory, prefix=""):
    items = []
    for name in sorted(os.listdir(directory)):
        if name == "__pycache__" or name.endswith(".pyc"):
            continue
        path = os.path.join(directory, name)
        rel = prefix + name
        if os.path.isdir(path):
            items.append(rel + "/")
            items.extend(collect(path, rel + "/"))
        else:
            items.append(rel)
    return items


def read_version(source):
    meta = os.path.join(source, "metainfo.yml")
    if not os.path.isfile(meta):
        return "0.0.0"
    for line in open(meta, encoding="utf-8"):
        if line.startswith("version:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return "0.0.0"


def build(source, out_dir):
    version = read_version(source)
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    target = os.path.join(out_dir, "Voltage_Wave_%s.elyx" % version)
    if os.path.exists(target):
        os.remove(target)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in collect(source):
            path = os.path.join(source, rel.rstrip("/"))
            if rel.endswith("/"):
                archive.writestr(rel, b"")
            else:
                archive.write(path, rel)
    return target


def main():
    source = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "plugin")
    out_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "builds")
    target = build(source, out_dir)
    print(target)
    print(os.path.getsize(target))


if __name__ == "__main__":
    main()
