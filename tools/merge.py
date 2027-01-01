"""将两个同版本发布包合成可从 Blender 磁盘安装的 ZIP。用法：python tools/merge.py"""
import argparse
import ast
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import shutil
import time
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo


@contextmanager
def staging(parent):
    path = parent / f".staging-{os.getpid()}-{secrets.token_hex(6)}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


ADDON = "live_nyirusu_naac/"
SOLVER = "NAACSolver/"


def read_zip(path, root):
    checksum = path.with_suffix(".zip.sha256")
    if checksum.exists():
        expected = checksum.read_text(encoding="utf-8-sig").split()
        if not expected or sha256(path.read_bytes()).hexdigest() != expected[0].lower():
            raise ValueError(f"{path.name} 的 SHA-256 校验失败")
    files = {}
    with ZipFile(path) as archive:
        for item in archive.infolist():
            if item.is_dir():
                continue
            name = item.filename
            if (not name.startswith(root) or "\\" in name or ":" in name
                    or any(part in ("", ".", "..") for part in name.split("/"))
                    or name in files):
                raise ValueError(f"{path.name} 包含异常或重复路径 {name}")
            files[name] = archive.read(item)
    return files


def setting(source, key):
    # 只读包内常量，不导入插件或运行求解器。
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == key for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"缺少版本信息 {key}")


def merge(folder, version):
    if not version:
        candidates = list(folder.glob("NAAC-Plugin-*.zip"))
        if len(candidates) != 1:
            raise ValueError("请在输入目录放入一对发布包，或用 --version 指定版本")
        version = candidates[0].stem.removeprefix("NAAC-Plugin-")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("版本号格式应为 0.9.7")

    plugin = read_zip(folder / f"NAAC-Plugin-{version}.zip", ADDON)
    solver = read_zip(folder / f"NAAC-Solver-{version}.zip", SOLVER)
    module = ADDON + "live/nyirusu/naac/"
    core = SOLVER + "naac_solver/"
    metadata = solver[core + "__init__.py"]
    for entry in (ADDON, module):
        info = setting(plugin[entry + "__init__.py"], "bl_info")
        if ".".join(map(str, info["version"])) != version:
            raise ValueError("插件版本与文件名不符")
    if setting(metadata, "__version__") != version:
        raise ValueError("求解器版本与插件不符")
    if (setting(plugin[module + "bridge.py"], "PROTOCOL") != setting(metadata, "PROTOCOL")
            or plugin[module + "naac_frames.py"] != solver[SOLVER + "naac_frames.py"]):
        raise ValueError("插件与求解器的采样协议或帧读取器不一致")
    for name in (SOLVER + "NAACSolver.py", core + "NAACSolver.dll", core + "NAACSolver.so"):
        if not solver.get(name):
            raise ValueError(f"缺少求解器文件 {name}")
    if tuple(map(int, version.split("."))) >= (0, 9, 6):
        for profile in setting(solver[core + "reference_pose.py"], "PROFILES"):
            if not solver.get(core + f"calibration/Art_{profile}.npz"):
                raise ValueError(f"缺少 {profile} 体型预热数据")
    if any(name.startswith(ADDON + SOLVER) for name in plugin):
        raise ValueError("插件包已经包含求解器")

    output = folder / "full" / f"NAAC-Full-{version}.zip"
    output.parent.mkdir(exist_ok=True)
    # 覆盖安装时，给合并包中的 Python 文件使用本次打包时间，避免命中旧版 .pyc。
    built_at = time.localtime()[:6]
    with staging(output.parent) as temp:
        pending = temp / output.name
        with ZipFile(pending, "w") as archive:
            archive.mkdir(ADDON)
            archive.mkdir(ADDON + SOLVER)
            for prefix, files in (("", plugin), (ADDON, solver)):
                for name, data in files.items():
                    item = ZipInfo(prefix + name, built_at)
                    item.external_attr = 0o100644 << 16
                    archive.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        digest = sha256(pending.read_bytes()).hexdigest()
        checksum = pending.with_suffix(".zip.sha256")
        checksum.write_bytes(f"{digest}  {output.name}\n".encode("ascii"))
        pending.replace(output)
        checksum.replace(output.with_suffix(".zip.sha256"))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parents[1] / "dist",
                        help="两个 ZIP 所在目录，默认使用仓库的 dist/")
    parser.add_argument("--version", help="目录中有多个版本时指定，例如 0.9.7")
    args = parser.parse_args()
    try:
        print(merge(args.dir.resolve(), args.version))
    except KeyError as exc:
        parser.error(f"发布包缺少 {exc}")
    except (OSError, BadZipFile, SyntaxError, ValueError) as exc:
        parser.error(str(exc))
