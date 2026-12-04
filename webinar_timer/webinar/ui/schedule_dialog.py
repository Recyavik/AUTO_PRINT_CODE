"""«⏰ Запланировать эфир»: шаблон, дата и время — таймер сам включит «Вести эфир» перед началом."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QTimeEdit, QVBoxLayout)

from ..model import Plan, parse_time
from ..planned import ARM_MIN, Planned


class ScheduleDialog(QDialog):
    def __init__(self, plans: list[Plan], current: str, now: datetime, planned: Planned | None,
                 by_button: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Запланировать эфир")
        self.plans, self.now = plans, now
        self.result_planned: Planned | None = None
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.plan = QComboBox()
        for p in plans:
            self.plan.addItem(p.title, p.id)
        pick = planned.plan_id if planned else current
        self.plan.setCurrentIndex(max(0, self.plan.findData(pick)))
        self.plan.currentIndexChanged.connect(self._plan_start)
        form.addRow("Шаблон:", self.plan)
        self.day = QDateEdit()
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd.MM.yyyy")
        self.day.setMinimumDate(QDate(now.year, now.month, now.day))
        form.addRow("Дата:", self.day)
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        form.addRow("Начало:", self.time)
        if planned:
            self.day.setDate(QDate(planned.day.year, planned.day.month, planned.day.day))
            h, m = parse_time(planned.start)
            self.time.setTime(QTime(h, m))
        else:
            self.day.setDate(QDate(now.year, now.month, now.day))
            self._plan_start()
        lay.addLayout(form)
        self.by_button = QCheckBox("Начало — по моей кнопке «▶ Начать эфир сейчас»")
        self.by_button.setChecked(by_button)
        self.by_button.setToolTip("Отсчёт «до начала» идёт до этого времени, а расписание — от момента, когда вы\n"
                                  "нажмёте кнопку (общая настройка: та же галочка — в окне таймера)")
        lay.addWidget(self.by_button)
        info = QLabel(f"За {ARM_MIN} минут до начала таймер сам включит «Вести эфир»: отсчёт «до начала», "
                      "напоминания — как обычно. На экран демонстрации само ничего не выводится.<br>"
                      "Таймер должен работать (можно свернуть в трей). Пока эфир запланирован, таймер запускается "
                      "вместе с Windows — перезагрузка компьютера не помешает.", objectName="hint")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.error = QLabel(objectName="hint")
        self.error.setWordWrap(True)
        self.error.hide()
        lay.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Запланировать")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.setMinimumWidth(460)

    def _plan_start(self, *_a) -> None:
        """Время начала — как в выбранном шаблоне."""
        p = next((p for p in self.plans if p.id == self.plan.currentData()), None)
        if p is not None:
            h, m = parse_time(p.start)
            self.time.setTime(QTime(h, m))

    def _accept(self) -> None:
        d = self.day.date()
        p = Planned(self.plan.currentData(), d.toPython(), self.time.time().toString("HH:mm"))
        if p.at <= self.now:
            self.error.setText("Это время уже прошло — выберите позже. Начать прямо сейчас — «▶ Вести эфир».")
            self.error.setStyleSheet("color: #E5484D;")
            self.error.show()
            return
        self.result_planned = p
        self.accept()
