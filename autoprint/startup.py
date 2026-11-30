"""Журнал запуска (1.3.2): что программа успела сделать, пока запускалась, — с первых шагов, ещё до Qt и до
журнала работы. Запуск сорвался — копия журнала на Рабочий стол и системное окошко «пришлите этот файл»:
человеку есть что прислать, даже когда программа не открылась вовсе (нет права записи в папку данных, не
загрузились библиотеки, вылетела без сообщения — faulthandler пишет сюда и такие падения).

Файл — %LOCALAPPDATA%\\AutoPrintCode\\startup.log (в тестах — в их папке данных): пишется дописыванием, каждая
строка с номером процесса — вторая копия программы («покажи окно первой») пишет туда же, не мешая первой.
Больше MAX_BYTES — прежний уходит в startup.prev.log. Только стандартная библиотека: модуль работает, даже если
не загрузился Qt. Журнал никогда не мешает запуску: писать некуда — программа запускается без него.
"""
from __future__ import annotations

import faulthandler
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

from . import APP_NAME, __version__

LOG_NAME = "startup.log"
PREV_NAME = "startup.prev.log"
DESK_NAME = f"{APP_NAME} — ошибка запуска.txt"
MAX_BYTES = 256_000


def log_dir() -> Path:
    """Папка журнала запуска: всегда доступная для записи папка профиля (не папка программы — та может быть в
    Program Files). В тестах — их папка данных."""
    if os.environ.get("AUTOPRINT_DATA"):
        return Path(os.environ["AUTOPRINT_DATA"]) / "logs"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME


def desktop_dir() -> Path:
    """Рабочий стол (и перенесённый в OneDrive — по Windows, не по догадке)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:   # CSIDL_DESKTOPDIRECTORY
            return Path(buf.value)
    except Exception:      # noqa: BLE001 — не Windows или нет shell32
        pass
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"


class Boot:
    """Журнал одного запуска. begin() → step(...) по ходу → close() при выходе; fail(exc) — запуск сорвался."""

    def __init__(self, directory: Path | None = None) -> None:
        self.dir = Path(directory) if directory is not None else log_dir()
        self.path = self.dir / LOG_NAME
        self._f = None

    def begin(self) -> "Boot":
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            if self.path.is_file() and self.path.stat().st_size > MAX_BYTES:
                try:
                    os.replace(self.path, self.dir / PREV_NAME)
                except OSError:
                    pass                          # занят другой копией программы — допишем в него
            self._f = open(self.path, "a", encoding="utf-8", errors="replace")
        except OSError:
            self._f = None                        # писать некуда — запускаемся без журнала
            return self
        exe = sys.executable if getattr(sys, "frozen", False) else f"{sys.executable} {sys.argv[0] if sys.argv else ''}"
        self._write(f"==== {APP_NAME} {__version__} · {time.strftime('%Y-%m-%d %H:%M:%S')} · {exe} · "
                    f"аргументы: {' '.join(sys.argv[1:]) or '—'} · Windows {sys.getwindowsversion().build if hasattr(sys, 'getwindowsversion') else '?'}")
        try:
            faulthandler.enable(self._f)          # падение без исключения (библиотека, Qt) — тоже сюда
        except Exception:      # noqa: BLE001
            pass
        return self

    def _write(self, line: str) -> None:
        if self._f is None:
            return
        try:
            self._f.write(f"{time.strftime('%H:%M:%S')} [{os.getpid()}] {line}\n")
            self._f.flush()
        except (OSError, ValueError):
            pass

    def step(self, text: str) -> None:
        """Шаг запуска — сразу на диск: оборвётся следующий — видно, на каком."""
        self._write(text)

    def fail(self, exc: BaseException, desktop: Path | None = None) -> Path | None:
        """Запуск сорвался: подробности (traceback) — в журнал, копия — на Рабочий стол. → где копия (или сам
        журнал, если на Рабочий стол не вышло; None — журнала нет)."""
        self._write("ОШИБКА ЗАПУСКА:\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        if self._f is None:
            return None
        try:
            dest = Path(desktop) if desktop is not None else desktop_dir()
            dest.mkdir(parents=True, exist_ok=True)
            target = dest / DESK_NAME
            shutil.copyfile(self.path, target)
            return target
        except OSError:
            return self.path

    def close(self) -> None:
        if self._f is None:
            return
        try:
            faulthandler.disable()
        except Exception:      # noqa: BLE001
            pass
        try:
            self._f.close()
        except OSError:
            pass
        self._f = None


def message(exc: BaseException, where: Path | None) -> str:
    text = f"{APP_NAME} не запустился.\n\n{type(exc).__name__}: {exc}"
    if where is not None:
        text += (f"\n\nЖурнал запуска сохранён:\n{where}\n\nПришлите этот файл автору — по нему видно, на каком шаге "
                 "и почему запуск сорвался.")
    return text


def show_error(text: str) -> None:
    """Системное окошко Windows (без Qt: он мог и не загрузиться)."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10 | 0x10000)   # MB_ICONERROR | MB_SETFOREGROUND
    except Exception:      # noqa: BLE001
        print(text, file=sys.stderr)


def run(main, show=show_error, desktop: Path | None = None, directory: Path | None = None) -> int:
    """Запустить main(boot) под журналом запуска. Исключение — журнал, копия на Рабочий стол, окошко (show=None —
    без окошка: проверка сборки) и код 1. Выход через sys.exit проходит как есть."""
    boot = Boot(directory).begin()
    try:
        code = main(boot)
        boot.step(f"выход: {code}")
        return code
    except SystemExit as e:
        boot.step(f"выход: {e.code}")
        raise
    except BaseException as e:      # noqa: BLE001 — любая ошибка запуска: человеку нужен файл, а не тишина
        where = boot.fail(e, desktop)
        try:
            import logging
            logging.getLogger("autoprint").critical("Запуск сорвался", exc_info=(type(e), e, e.__traceback__))
        except Exception:      # noqa: BLE001
            pass
        if show is not None:
            show(message(e, where))
        return 1
    finally:
        boot.close()
