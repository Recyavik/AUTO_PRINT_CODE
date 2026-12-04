"""Эфир, запланированный на дату и время: «⏰ Запланировать…» в окне таймера.

За ARM_MIN минут до начала таймер сам включает «Вести эфир» с этим шаблоном и временем старта: идёт отсчёт
«до начала», напоминания — как обычно. На экран демонстрации само ничего не выводится. Пока эфир запланирован,
таймер стоит в автозапуске Windows (свёрнутым в трей) — перезагрузка компьютера план не срывает.
Хранится в настройках строкой «id шаблона|ГГГГ-ММ-ДД|ЧЧ:ММ».
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .model import parse_time

log = logging.getLogger(__name__)

ARM_MIN = 10            # за сколько минут до начала включается «Вести эфир»
WAIT, GO, MISSED = "wait", "go", "missed"


@dataclass
class Planned:
    plan_id: str
    day: date
    start: str          # ЧЧ:ММ

    @property
    def at(self) -> datetime:
        h, m = parse_time(self.start)
        return datetime.combine(self.day, datetime.min.time()).replace(hour=h, minute=m)

    def dump(self) -> str:
        return f"{self.plan_id}|{self.day:%Y-%m-%d}|{self.start}"

    def due(self, now: datetime, total_min: int) -> str:
        """WAIT — рано; GO — пора включать эфир (за ARM_MIN до начала и пока эфир не кончился); MISSED — кончился."""
        if now >= self.at + timedelta(minutes=total_min):
            return MISSED
        return GO if now >= self.at - timedelta(minutes=ARM_MIN) else WAIT


def parse(text: str) -> Planned | None:
    try:
        pid, day, start = text.split("|")
        p = Planned(pid, date.fromisoformat(day), start)
        p.at                            # время корректно
        return p
    except ValueError:
        return None


# ---------------------------------------------------------------- автозапуск, пока эфир запланирован
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WebinarTimerPlanned"
TRAY_ARG = "--tray"     # запуск в трей — без окна


def set_autostart(on: bool) -> None:
    """Запускать таймер вместе с Windows (в трей) — только пока есть запланированный эфир."""
    if sys.platform != "win32":
        return
    import winreg

    from .taskbar import relaunch_command
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, f"{relaunch_command()} {TRAY_ARG}")
            else:
                try:
                    winreg.DeleteValue(k, RUN_VALUE)
                except FileNotFoundError:
                    pass
    except OSError as e:
        log.warning("Автозапуск для запланированного эфира не %s: %s", "включён" if on else "убран", e)
