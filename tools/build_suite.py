"""Общий мастер «1Т — установка инструментов»: галочки «Таймер вебинара», AutoPrintCode, AutoPrintCode Веб.

    python tools/build_suite.py          — собрать мастер из готовых установщиков в INSTALL/
    python tools/build_suite.py --all    — сначала собрать все три приложения, потом мастер

Внутри мастера — полные установщики приложений (последние версии из INSTALL/); он ставит отмеченные тихо, по очереди.
Каждое приложение ставится, обновляется и удаляется само (своя запись в «Приложениях»); мастер не регистрируется.
Результат: INSTALL/Установка — инструменты 1Т <дата>.exe.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_webinar_dist as common  # noqa: E402

ROOT = common.ROOT
OUT = common.OUT
ISS = ROOT / "tools" / "suite_setup.iss"
TOOLS = ROOT / "tools"


def latest(prefix: str) -> Path:
    """Самый новый установщик «<prefix> <версия>.exe» в INSTALL/."""
    found = []
    for f in OUT.glob(f"{prefix} *.exe"):
        m = re.fullmatch(re.escape(prefix) + r" (\d+(?:\.\d+)*)\.exe", f.name)
        if m:
            found.append((tuple(int(x) for x in m.group(1).split(".")), f))
    if not found:
        raise SystemExit(f"Нет установщика «{prefix} <версия>.exe» в {OUT} — соберите его (или запустите с --all)")
    return max(found)[1]


def autoprint_setup() -> Path:
    """Установщик AutoPrintCode 1.x (собирает build_exe.bat → dist/) — в INSTALL/ под именем для коллег."""
    found = [(tuple(int(x) for x in m.group(1).split(".")), f) for f in (ROOT / "dist").glob("AutoPrintCode-*-Setup.exe")
             if (m := re.fullmatch(r"AutoPrintCode-(\d+(?:\.\d+)*)-Setup\.exe", f.name))]
    if found:
        ver, src = max(found)
        dest = OUT / f"Установка — AutoPrintCode {'.'.join(map(str, ver))}.exe"
        if not dest.exists() or dest.stat().st_mtime < src.stat().st_mtime:
            shutil.copy2(src, dest)
    return latest("Установка — AutoPrintCode")


def main() -> None:
    if sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    if "--all" in sys.argv:
        for script in ("build_webinar_dist.py", "build_exe.py", "build_autoprint_web_dist.py"):
            print(f"=== {script}")
            subprocess.run([sys.executable, str(TOOLS / script)], check=True)
    timer = latest("Установка — Таймер вебинара")
    autoprint = autoprint_setup()
    web = latest("Установка — AutoPrintCode Веб")
    for f in (timer, autoprint, web):
        print(f"  внутри: {f.name}")
    ver = time.strftime("%Y.%m.%d")
    ico = ROOT / "build" / "icon.ico"           # значок AutoPrintCode — рисует build_exe.py
    common.run([common.find_iscc(), "/Q", f"/DSuiteVersion={ver}", f"/DTimerSetup={timer}",
                f"/DAutoprintSetup={autoprint}", f"/DWebSetup={web}", f"/DOutDir={OUT}", f"/DIcon={ico}", ISS])
    exe = OUT / f"Установка — инструменты 1Т {ver}.exe"
    print(f"Готово: {exe} ({exe.stat().st_size / 2**20:.0f} МБ)")


if __name__ == "__main__":
    main()
