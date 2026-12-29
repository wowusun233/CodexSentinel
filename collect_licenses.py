"""Collect license notices from this build environment without network access."""
from importlib import metadata
from pathlib import Path
from shutil import copyfile
import sys

ROOT = Path(__file__).resolve().parent
LICENSES = ROOT / "licenses"
QT = {"PySide6_Essentials", "shiboken6"}


def copy(source: Path, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    copyfile(source, dest)


def collect_dist(dist: metadata.Distribution, name: str) -> int:
    count = 0
    for file in dist.files or []:
        if len(file.parts) < 2 or not file.parts[0].endswith(".dist-info"):
            continue
        parts = file.parts[1:]
        if parts[0] == "licenses":
            parts = parts[1:]
        elif not parts[0].upper().startswith(("LICENSE", "COPYING", "NOTICE", "AUTHORS")):
            continue
        if not parts or ".." in parts:
            continue
        # Prefix the package name to retain nested third-party notices.
        copy(Path(dist.locate_file(file)), LICENSES / name / Path(*parts))
        count += 1
    if not count:
        raise RuntimeError(f"No distribution notices found for {name}.")
    return count


def main():
    pins = [line.split("==") for line in (ROOT / "requirements.txt").read_text("utf-8").splitlines()
            if line and line[0] != "#"]
    notice = [
        "Codex Sentinel | 第三方组件和构建工具",
        "",
        "以下文件随源代码和可执行文件附带。版本来自本次构建环境。",
        "部分软件包仅用于构建，不参与日常检测。有关组件的条款请参阅各目录中的原文。",
        "",
        f"CPython {sys.version.split()[0]}    Python/LICENSE.txt",
    ]
    copy(Path(sys.base_prefix) / "LICENSE.txt", LICENSES / "Python/LICENSE.txt")
    count = 1
    for name, pinned in pins:
        dist = metadata.distribution(name)
        if pinned != dist.version:
            raise RuntimeError(f"{name}: expected {pinned}, found {dist.version}.")
        if name == "lmfpd":
            copy(ROOT / "LICENSE-Dubias.txt", LICENSES / name / "LICENSE.txt")
            count += 1
        elif name in QT:
            if "LGPL-3.0-only" not in dist.metadata.get("License-Expression", ""):
                raise RuntimeError(f"Review the license of {name} {dist.version}.")
            # Open-source Qt wheels only contain a commercial license pointer.
            # The LGPLv3 + GPLv3 texts are included verbatim in the source tree.
            for filename in ("LGPL-3.0.txt", "GPL-3.0.txt"):
                text = (LICENSES / "Qt" / filename).read_text("utf-8")
                end = ("permanent authorization for you to choose that version"
                       if filename.startswith("L") else "END OF TERMS AND CONDITIONS")
                if "Version 3, 29 June 2007" not in text or end not in text:
                    raise RuntimeError(f"Check Qt/{filename} before building.")
        else:
            count += collect_dist(dist, name)
        folder = "Qt" if name in QT else name
        notice.append(f"{name} {dist.version}    {folder}/")
    qt_version = metadata.version("PySide6_Essentials")
    notice.extend([
        "",
        "Dubias / lmfpd、模型检测数据与分词器数据",
        "Copyright (c) 2026 xqy2006. MIT license.",
        "https://github.com/Ikaleio/dubias",
        "https://lm.ikale.io/docs/",
        "",
        f"Qt {qt_version}, PySide6 and Shiboken6",
        "Copyright The Qt Company Ltd. and other contributors.",
        "These unmodified libraries are loaded dynamically. They are distributed",
        "under the GNU Lesser General Public License version 3. See Qt/LGPL-3.0.txt",
        "and Qt/GPL-3.0.txt. You may replace them, modify them and reverse engineer",
        "this application to debug your modifications to these libraries.",
        "The source project includes build.ps1. To use compatible modified Qt DLLs,",
        "replace the corresponding files in .venv/Lib/site-packages/PySide6 or",
        "shiboken6 and rebuild without -Install. You may also run app.py directly.",
        "Qt sources and third-party attribution information:",
        f"https://code.qt.io/cgit/qt/qtbase.git/tree/?h=v{qt_version}",
        f"https://code.qt.io/cgit/pyside/pyside-setup.git/tree/?h=v{qt_version}",
        "https://doc.qt.io/qt-6/licenses-used-in-qt.html",
        "",
        "Codex CLI is an external program. No Codex executable is redistributed.",
    ])
    (LICENSES / "NOTICE.txt").write_text("\n".join(notice) + "\n", encoding="utf-8-sig")
    print(f"Collected {count + 2} notices for Python, Qt and {len(pins)} pinned packages.")


if __name__ == "__main__":
    main()
