"""Build the standalone Blender add-on ZIP with Python's standard library."""
import argparse
import ast
from hashlib import sha256
from pathlib import Path
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MODULE = "live.nyirusu.naac"
ADDON = MODULE.replace(".", "_")
PACKAGE = ROOT.joinpath(*MODULE.split("."))
DIST = ROOT / "dist"


def metadata():
    tree = ast.parse((PACKAGE / "__init__.py").read_text(encoding="utf-8"))
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(
            isinstance(name, ast.Name) and name.id == "bl_info" for name in stmt.targets
        ):
            return ast.literal_eval(stmt.value)
    raise ValueError("No bl_info found")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Require the release tag to match bl_info")
    args = parser.parse_args()
    info = metadata()
    version = ".".join(map(str, info["version"]))
    if args.tag and args.tag != "v" + version:
        parser.error(f"Expected v{version}, got {args.tag}")
    DIST.mkdir(exist_ok=True)
    output = DIST / f"{info['name']}-{version}.zip"
    files = [(path, path.name) for path in (ROOT / "LICENSE", ROOT / "NOTICE", ROOT / "docs/Usage.md")]
    files += [(path, path.relative_to(ROOT).as_posix()) for path in sorted(PACKAGE.glob("*.py"))]
    loader = (ROOT / "tools/blender_entry.py").read_text(encoding="utf-8")
    loader += f"\n\nbl_info = {info!r}\n\n"
    with tempfile.TemporaryDirectory(dir=DIST) as temp:
        pending = Path(temp) / output.name
        with zipfile.ZipFile(pending, "w") as archive:
            # The explicit directory entry lets Blender replace the full previous package.
            archive.mkdir(ADDON + "/")
            archive.writestr(zipfile.ZipInfo(f"{ADDON}/__init__.py"), loader.encode("utf-8"),
                             compress_type=zipfile.ZIP_DEFLATED)
            for path, relative in files:
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected a regular file: {path}")
                entry = zipfile.ZipInfo(f"{ADDON}/{relative}")
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED,
                                 compresslevel=9)
        pending.replace(output)
    digest = sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".zip.sha256").write_bytes(f"{digest}  {output.name}\n".encode("ascii"))
    print(output)


if __name__ == "__main__":
    main()
