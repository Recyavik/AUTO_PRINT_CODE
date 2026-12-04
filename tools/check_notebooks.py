"""Проверка библиотеки: код каждого образца выполняется так, как его запустит тетрадка.

Каждый образец экспортируется в .ipynb (тем же export_ipynb, что и кнопка «Экспорт»), и его code-ячейки
выполняются по порядку в одном процессе — как «Запустить всё» в Jupyter или VS Code. Ячейка, которая ждёт
ввода с клавиатуры, получает пустую строку: упала на нём — «ждёт ввода» (проверить вручную), это не ошибка.
На тетрадку — тайм-аут.

    python tools/check_notebooks.py                       — библиотека настольной версии (data/templates.json)
    python tools/check_notebooks.py web/data/templates.json
    python tools/check_notebooks.py ... --keep ПАПКА      — оставить тетрадки в папке (открыть и запустить самому)

Код 1 — есть ячейки с ошибкой.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from autoprint.importers import export_ipynb  # noqa: E402
from autoprint.storage import _read_templates  # noqa: E402

TIMEOUT = 60   # с на тетрадку

# выполняется в отдельном процессе рядом с тетрадкой: ячейки по порядку, одно пространство имён
RUNNER = r"""
import builtins, contextlib, io, json, sys, traceback
nb = json.load(open(sys.argv[1], encoding="utf-8"))
asked = []
builtins.input = lambda *a: asked.append(1) or ""
ns = {"__name__": "__main__"}
for i, c in enumerate(nb["cells"]):
    if c["cell_type"] != "code":
        continue
    src = "".join(c["source"])
    err = ""
    asked.clear()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(src, f"<ячейка {i + 1}>", "exec"), ns)
    except SystemExit:
        pass
    except BaseException as e:
        err = "".join(traceback.format_exception_only(type(e), e)).strip()
    print(json.dumps({"cell": i + 1, "error": err, "input": bool(asked)}, ensure_ascii=False), flush=True)
"""


def check(t, folder: Path) -> tuple[list[str], list[str]]:
    """(ошибки, ячейки с вводом) тетрадки образца t: «ячейка N: ошибка»."""
    name = "".join(ch if ch.isalnum() or ch in " ._-" else "_" for ch in t.title).strip() or "образец"
    nb = folder / f"{name}.ipynb"
    export_ipynb(t, str(nb))
    if json.loads(nb.read_text(encoding="utf-8"))["metadata"]["language_info"]["name"] != "python":
        return [], []
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "MPLBACKEND": "Agg"}
    try:
        out = subprocess.run([sys.executable, "-I", "-c", RUNNER, str(nb)], cwd=folder, env=env, capture_output=True,
                             text=True, encoding="utf-8", timeout=TIMEOUT, stdin=subprocess.DEVNULL).stdout
    except subprocess.TimeoutExpired:
        return [f"не закончилась за {TIMEOUT} с (бесконечный цикл или долгий расчёт)"], []
    done = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    return ([f"ячейка {r['cell']}: {r['error']}" for r in done if r["error"] and not r["input"]],
            [f"ячейка {r['cell']}: ждёт ввода с клавиатуры — проверьте вручную" for r in done if r["error"] and r["input"]])


def main() -> int:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    keep = None
    if "--keep" in args:
        i = args.index("--keep")
        keep = Path(args[i + 1])
        del args[i:i + 2]
    lib = Path(args[0]) if args else ROOT / "data" / "templates.json"
    _raw, templates = _read_templates(lib)
    folder = keep or Path(tempfile.mkdtemp(prefix="autoprint-nb-"))
    folder.mkdir(parents=True, exist_ok=True)
    bad = 0
    for t in templates:
        errors, inputs = check(t, folder)
        print(("✗ " if errors else "? " if inputs else "✓ ") + t.title)
        for e in errors + inputs:
            print("    " + e)
        bad += bool(errors)
    print(f"\nОбразцов: {len(templates)}, с ошибками: {bad}." + (f" Тетрадки: {folder}" if keep else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
