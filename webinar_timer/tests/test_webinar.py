"""Тесты таймера вебинара: повестка по часам, события напоминаний, шаблоны, мониторы, окна.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ.setdefault("WEBINAR_DATA", tempfile.mkdtemp(prefix="webinar-test-"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from webinar.model import (DEMO_NONE, DEMO_OFF, DEMO_ON, Activity, Plan, default_plan, fmt_left,  # noqa: E402
                           plan_from, plan_to, segments, state_at)
from webinar.scheduler import Scheduler  # noqa: E402

app = QApplication.instance() or QApplication([])
DAY = date(2026, 10, 26)


def at(hm: str, sec: int = 0) -> datetime:
    h, m = map(int, hm.split(":"))
    return datetime(2026, 10, 26, h, m, sec)


class FakeClock:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t


class ModelTest(unittest.TestCase):
    def test_segments_follow_the_clock(self):
        segs = segments(default_plan(), DAY)
        self.assertEqual(segs[0].start, at("11:00"))
        self.assertEqual([s.start.strftime("%H:%M") for s in segs[:4]], ["11:00", "11:01", "11:06", "11:20"])
        self.assertEqual(segs[-1].end, at("11:00") + timedelta(minutes=default_plan().total_min))

    def test_state(self):
        segs = segments(default_plan(), DAY)
        self.assertEqual(state_at(segs, at("10:59")).phase, "before")
        st = state_at(segs, at("11:21", 30))
        self.assertEqual((st.phase, segs[st.index].activity.name), ("running", "Зарядка для глаз"))
        self.assertEqual(fmt_left(st.remaining), "03:30")
        self.assertEqual(state_at(segs, at("13:00")).phase, "after")

    def test_defaults_remind_and_break(self):
        a = {x.name: x for x in default_plan().schedule}
        self.assertFalse(a["ПРЕЗЕНТАЦИЯ"].reminds, "о презентации не напоминаем")
        self.assertTrue(a["Зарядка для глаз"].reminds and a["Выводы"].reminds)
        self.assertTrue(a["ПЕРЕРЫВ"].breaks and a["ПЕРЕРЫВ"].kind == "break")
        self.assertEqual(a["Зарядка для глаз"].kind, "eyes")
        self.assertFalse(Activity("Выводы", remind=False).reminds, "явная отметка важнее")
        self.assertTrue(Activity("Отдых", is_break=True).breaks)

    def test_json_from_agenda_page_and_roundtrip(self):
        page = {"start": "9:05", "scale": "medium",
                "schedule": [{"name": "Приветствие", "demo": "on", "min": 1}, {"name": "Перерыв", "demo": "none", "min": 10}]}
        p = plan_from(page, "Из HTML")
        self.assertEqual((p.title, p.start, len(p.schedule)), ("Из HTML", "09:05", 2))
        back = plan_from(json.loads(json.dumps(plan_to(p))))
        self.assertEqual(plan_to(back), plan_to(p))

    def test_bad_json_messages(self):
        for bad, text in (({"start": "25:00", "schedule": [{"name": "a", "min": 1}]}, "времени"),
                          ({"start": "11:00", "schedule": []}, "пустое"),
                          ({"start": "11:00", "schedule": [{"name": "", "min": 1}]}, "пустое название"),
                          ({"start": "11:00", "schedule": [{"name": "a", "min": 0}]}, "больше нуля"),
                          ([1, 2], "объект")):
            with self.assertRaises(ValueError) as e:
                plan_from(bad)
            self.assertIn(text, str(e.exception).lower().replace("время", "времени"))


PLAN = Plan("Тест", "11:00", [Activity("Приветствие", DEMO_ON, 2), Activity("Зарядка", DEMO_OFF, 3),
                              Activity("ПРЕЗЕНТАЦИЯ", DEMO_ON, 5), Activity("ПЕРЕРЫВ", DEMO_NONE, 4),
                              Activity("Выводы", DEMO_OFF, 2)])


class LessonsTest(unittest.TestCase):
    def test_lessons_split_by_breaks(self):
        from webinar.model import lessons
        segs = segments(PLAN, DAY)
        got = [[x.activity.name for x in g] for g in lessons(segs)]
        self.assertEqual(got, [["Приветствие", "Зарядка", "ПРЕЗЕНТАЦИЯ"], ["Выводы"]])
        self.assertEqual(lessons([]), [])

    def test_reorder_lessons_keeps_breaks_in_place(self):
        from webinar.model import reorder_lessons, split_lessons
        A = lambda n, m=5: Activity(n, DEMO_ON, m)                       # noqa: E731
        B = lambda: Activity("ПЕРЕРЫВ", DEMO_NONE, 10, is_break=True)    # noqa: E731
        sched = [A("a1"), A("a2"), B(), A("b1"), B(), A("c1"), A("c2")]
        groups, seps = split_lessons(sched)
        self.assertEqual([[x.name for x in g] for g in groups], [["a1", "a2"], ["b1"], ["c1", "c2"]])
        self.assertEqual([len(x) for x in seps], [0, 1, 1, 0])
        out = reorder_lessons(sched, [2, 0, 1])
        self.assertEqual([x.name for x in out], ["c1", "c2", "ПЕРЕРЫВ", "a1", "a2", "ПЕРЕРЫВ", "b1"])
        lead = [B(), A("x"), B(), A("y"), B()]                             # перерывы в начале и в конце
        self.assertEqual([x.name for x in reorder_lessons(lead, [1, 0])], ["ПЕРЕРЫВ", "y", "ПЕРЕРЫВ", "x", "ПЕРЕРЫВ"])
        with self.assertRaises(ValueError):
            reorder_lessons(sched, [0, 0, 1])

    def test_own_lesson_length_in_template_json(self):
        p = plan_from({"start": "11:00", "lesson_min": 90, "schedule": [{"name": "a", "min": 1}]})
        self.assertEqual(p.lesson_min, 90)
        self.assertEqual(plan_from(plan_to(p)).lesson_min, 90)
        q = plan_from({"start": "11:00", "schedule": [{"name": "a", "min": 1}]})
        self.assertIsNone(q.lesson_min, "нет поля — как в настройках")
        self.assertNotIn("lesson_min", plan_to(q))


class SchedulerTest(unittest.TestCase):
    def make(self, t: datetime):
        clock = FakeClock(t)
        s = Scheduler(clock)
        events: list[tuple[str, str]] = []
        s.heads_up.connect(lambda seg: events.append(("head", seg.activity.name)))
        s.block_started.connect(lambda seg: events.append(("start", seg.activity.name)))
        s.finished.connect(lambda: events.append(("finished", "")))
        s.set_plan(PLAN, DAY)
        return s, clock, events

    def walk(self, s, clock, until: datetime, step=timedelta(seconds=15)):
        while clock.t < until:
            clock.t += step
            s.poll()

    def test_whole_webinar_events_in_order_once(self):
        s, clock, events = self.make(at("10:58"))
        s.start()
        self.walk(s, clock, at("11:20"))
        self.assertEqual(events, [
            ("head", "Зарядка"), ("start", "Зарядка"),            # за минуту и в начале
            ("head", "ПЕРЕРЫВ"), ("start", "ПЕРЕРЫВ"),               # только напоминания — заставку включает ведущий
            ("head", "Выводы"),                                   # за минуту до конца перерыва — пора возвращаться
            ("start", "Выводы"),                                  # конец перерыва — начало «Выводов»
            ("finished", ""),
        ], "о приветствии и презентации не напоминаем; каждое событие — один раз")

    def test_nothing_before_start_button(self):
        s, clock, events = self.make(at("11:00"))
        self.walk(s, clock, at("11:20"))
        self.assertEqual(events, [], "пока эфир не включён — только табло")

    def test_started_late_reports_current_block_only(self):
        s, clock, events = self.make(at("11:12"))          # посреди перерыва (11:10–11:14)
        s.start()
        self.assertEqual(events, [("start", "ПЕРЕРЫВ")], "о прошлых блоках — ничего")

    def test_stop_silences(self):
        s, clock, events = self.make(at("11:11"))
        s.start()
        s.stop()
        events.clear()
        self.walk(s, clock, at("11:20"))
        self.assertEqual(events, [], "после остановки — тишина")

    def test_replan_same_template_does_not_repeat_events(self):
        """Во время эфира поменяли время старта или сохранили тот же шаблон — уже отправленное не повторяется
        (иначе — второе напоминание и пересозданная заставка перерыва: пауза и ±мин ведущего терялись)."""
        s, clock, events = self.make(at("11:11"))          # идёт перерыв
        s.start()
        self.assertEqual(events, [("start", "ПЕРЕРЫВ")])
        s.set_plan(PLAN, DAY)                               # тот же шаблон — пересчёт
        s.start()                                           # окно включает эфир снова — он уже идёт
        self.assertEqual(len(events), 1, "ничего не повторилось")
        other = Plan("Другой", "11:00", [Activity("ПЕРЕРЫВ", DEMO_NONE, 30)])
        s.set_plan(other, DAY)                              # другой шаблон — с чистого листа
        self.assertEqual(events[-1:], [("start", "ПЕРЕРЫВ")])

    def test_heads_up_off(self):
        s, clock, events = self.make(at("10:58"))
        s.heads_up_min = 0
        s.start()
        self.walk(s, clock, at("11:06"))
        self.assertEqual(events, [("start", "Зарядка")])


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------- шаблоны и окна

from webinar import store as wstore  # noqa: E402
from webinar.ui import screens  # noqa: E402
from webinar.ui import notify, overlay  # noqa: E402
from PySide6.QtWidgets import QLabel as QLabel_, QPushButton as QPushButton_  # noqa: E402

from webinar.ui.editor import C_HANDLE, C_MIN, C_NAME, ROW_MIME, PlanEditor  # noqa: E402
from webinar.ui.main_window import MainWindow  # noqa: E402
from webinar.ui.settings_dialog import SettingsDialog  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self):
        for f in wstore.DATA_DIR.glob("plans*"):
            f.unlink()
        self._templates = wstore.TEMPLATES_DIR
        wstore.TEMPLATES_DIR = Path(tempfile.mkdtemp(prefix="webinar-templates-"))   # пустая — встроенный пример

    def tearDown(self):
        wstore.TEMPLATES_DIR = self._templates

    def test_first_run_takes_templates_folder(self):
        """Новая установка получает шаблоны из templates/; битый файл и повтор id пропускаются."""
        d = wstore.TEMPLATES_DIR
        a = {"id": "a1", "title": "Вторая пара", "start": "13:00", "schedule": [{"name": "Код", "min": 40}]}
        (d / "2 вторая.json").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
        (d / "1 первая.json").write_text(json.dumps({**a, "id": "b2", "title": "Первая пара"}, ensure_ascii=False),
                                         encoding="utf-8")
        (d / "3 копия.json").write_text(json.dumps(a), encoding="utf-8")
        (d / "4 битый.json").write_text("{не json", encoding="utf-8")
        st = wstore.PlanStore()
        self.assertEqual([p.title for p in st.plans], ["Первая пара", "Вторая пара"])
        self.assertTrue(wstore.PLANS_FILE.exists(), "сразу сохранены как свои")
        (d / "5 новый.json").write_text(json.dumps({**a, "id": "c3", "title": "Новый"}), encoding="utf-8")
        self.assertEqual(len(wstore.PlanStore().plans), 2, "свои шаблоны уже есть — папку больше не читаем")

    def test_shipped_templates_are_valid(self):
        """Шаблоны, которые едут с программой, читаются и укладываются в урок 45 мин."""
        files = sorted(self._templates.glob("*.json"))
        for f in files:
            p = plan_from(json.loads(f.read_text(encoding="utf-8-sig")))
            p.part_min = 45
            self.assertEqual(p.over_limit(), [], f.name)

    def test_first_run_has_example_and_roundtrip(self):
        st = wstore.PlanStore()
        self.assertEqual(len(st.plans), 1)
        st.plans.append(plan_from({"title": "Практикум", "start": "18:30", "schedule": [{"name": "Код", "min": 40}]}))
        st.save()
        again = wstore.PlanStore()
        self.assertEqual([p.title for p in again.plans], [st.plans[0].title, "Практикум"])
        self.assertEqual(again.plans[1].start, "18:30")

    def test_broken_file_recovered_from_backup(self):
        st = wstore.PlanStore()
        st.plans[0].title = "Мой вебинар"
        st.save()
        st.save()                                   # вторая запись оставляет копию первой
        wstore.PLANS_FILE.write_text("{не json", encoding="utf-8")
        again = wstore.PlanStore()
        self.assertEqual(again.plans[0].title, "Мой вебинар")
        self.assertIn("резервной копии", again.warning)
        broken = list(wstore.DATA_DIR.glob("plans.json.broken-*"))
        self.assertEqual(len(broken), 1, "битый файл отложен, а не затёрт")
        self.assertEqual(broken[0].read_text(encoding="utf-8"), "{не json")
        self.assertIn(broken[0].name, again.warning)
        again.save()
        again.save()                                # два сохранения: копия .bak — из хороших данных
        self.assertEqual(wstore.PlanStore().plans[0].title, "Мой вебинар")
        broken[0].unlink()

    def test_empty_plans_file_message(self):
        wstore.PLANS_FILE.write_text('{"plans": []}', encoding="utf-8")
        st = wstore.PlanStore()
        self.assertEqual(st.warning, "", "пустой список — как первый запуск, без ложного «не найден»")
        self.assertTrue(st.plans)


class UpdaterTest(unittest.TestCase):
    """Обновления из GitHub Releases — без сети: ответ GitHub подставлен."""

    def test_versions(self):
        from webinar import updater
        self.assertEqual(updater.version_key("1.2"), updater.version_key("1.2.0"))
        self.assertTrue(updater.is_newer("1.10.0", "1.9.3"))
        self.assertFalse(updater.is_newer("1.2.0", "1.2.0"))
        self.assertFalse(updater.is_newer("мусор", "1.0.0"))

    def test_pick_latest_timer_release_only(self):
        from webinar import updater
        asset = lambda v: {"name": f"webinar-timer-update-{v}.exe", "size": 60_000_000,  # noqa: E731
                           "browser_download_url": f"https://x/{v}.exe"}
        releases = [
            {"tag_name": "v0.9.0", "assets": [asset("0.9.0")]},                        # AutoPrintCode — мимо
            {"tag_name": "webinar-v1.5.0", "draft": True, "assets": [asset("1.5.0")]},  # черновик — мимо
            {"tag_name": "webinar-v1.4.0", "assets": []},                               # без установщика — мимо
            {"tag_name": "webinar-v1.3.0", "body": "Новое", "html_url": "https://r/1.3.0", "assets": [asset("1.3.0")]},
            {"tag_name": "webinar-v1.2.5", "assets": [asset("1.2.5")]},
        ]
        r = updater.pick_latest(releases)
        self.assertEqual((r.version, r.notes, r.asset_url), ("1.3.0", "Новое", "https://x/1.3.0.exe"))
        self.assertIsNone(updater.pick_latest([{"tag_name": "v0.6.3"}]))
        # релиз выложили под чужим тегом (v0.6.5) — версия берётся из имени установщика
        wrong_tag = [{"tag_name": "v0.6.5", "name": "AUTO_WEB 1.3.0", "assets": [asset("1.3.0")]}]
        self.assertEqual(updater.pick_latest(wrong_tag).version, "1.3.0")

    def test_settings_updates_section(self):
        from webinar import updater
        dlg = SettingsDialog(wstore.Settings())
        self.assertFalse(dlg.check_btn.isEnabled(), "из исходников — обновление через git")
        self.assertIn("git pull", dlg.update_status.text())
        self.assertTrue(dlg.auto_update.isChecked(), "автопроверка — по умолчанию включена")
        dlg.auto_update.setChecked(False)
        self.assertFalse(dlg.result_settings().auto_update_check)

        rel = updater.Release("9.9.0", "Что нового: всё", "https://x/9.9.0.exe", 1)
        orig = updater.can_update
        updater.can_update = lambda: True
        try:
            live = SettingsDialog(wstore.Settings(), release=rel, is_live=lambda: True)
        finally:
            updater.can_update = orig
        self.assertFalse(live.install_btn.isHidden())
        self.assertEqual(live.install_btn.text(), "⬇ Установить 9.9.0")
        self.assertIn("Что нового: всё", live.update_status.text())
        live.install_update()                               # идёт эфир — не ставить
        self.assertIn("Идёт эфир", live.update_status.text())
        self.assertIsNone(live._thread, "скачивание не началось")


class _WindowBase(unittest.TestCase):
    """Главное окно с подменными часами (10:58) и тестовым шаблоном PLAN."""

    def setUp(self):
        for f in wstore.DATA_DIR.glob("plans*"):
            f.unlink()
        self.clock = FakeClock(at("10:58"))
        self.store = wstore.PlanStore()
        self.store.plans = [copy.deepcopy(PLAN)]      # «Старт» сохраняется в шаблон — общий PLAN не портить
        self.win = MainWindow(self.store, wstore.Settings(), self.clock)
        self.win.scheduler._timer.stop()            # время двигает тест

    def tearDown(self):
        self.win.quit_app()

    def start_break_from_card(self):
        """«☕ Начать перерыв» в напоминании о перерыве."""
        card = next(c for c in self.win.notifier.cards if c.seg.activity.breaks)
        card.next.emit(card)
        return self.win.overlay

    def walk(self, until: datetime):
        while self.clock.t < until:
            self.clock.t += timedelta(seconds=15)
            self.win.scheduler.poll()



class StartTimeSavedTest(_WindowBase):
    """«Старт» сразу сохраняется в выбранном шаблоне: виден в списке и переживает перезапуск таймера."""

    def setUp(self):
        super().setUp()
        a, b = copy.deepcopy(PLAN), copy.deepcopy(PLAN)   # общий PLAN не трогаем
        a.id, a.title, a.start = "a", "Первая пара", "11:00"
        b.id, b.title, b.start = "b", "Вторая пара", "13:00"
        self.store.plans = [a, b]
        self.win._fill_plans("a")

    def set_start(self, hhmm: str):
        self.win.start_edit.setTime(self.win.start_edit.time().fromString(hhmm, "HH:mm"))

    def test_saved_to_template_and_list(self):
        self.set_start("21:00")
        self.win._start_save.timeout.emit()                 # прошли 0,6 с
        self.assertEqual(self.store.get("a").start, "21:00")
        self.assertIn("21:00 ·", self.win.plans.currentItem().text())
        again = wstore.PlanStore()                           # перезапуск: шаблоны читаются с диска
        self.assertEqual(again.get("a").start, "21:00")

    def test_switch_template_right_away_keeps_time_in_its_template(self):
        self.set_start("21:30")
        self.win.plans.setCurrentRow(1)                      # сразу другой шаблон — до отложенного сохранения
        self.assertEqual(self.store.get("a").start, "21:30", "время — в тот шаблон, где его меняли")
        self.assertEqual(self.store.get("b").start, "13:00", "другой шаблон не задет")
        self.assertEqual(self.win.start_edit.time().toString("HH:mm"), "13:00")

    def test_close_right_after_change_saves(self):
        self.set_start("20:15")
        self.win.quit_app()
        self.assertEqual(wstore.PlanStore().get("a").start, "20:15")

    def test_start_from_activity_does_not_change_template(self):
        """«Начать эфир с этой активности» сдвигает старт только для этого эфира — в шаблоне обычное время."""
        self.clock.t = at("11:23")
        self.win.start_from(self.win.scheduler.segs[1])
        self.win._start_save.timeout.emit()
        self.assertTrue(self.win.run_btn.isChecked())
        self.assertNotEqual(self.win.start_edit.time().toString("HH:mm"), "11:00")
        self.assertEqual(self.store.get("a").start, "11:00")

    def test_live_start_edit_applied_once_after_editing(self):
        """Во время эфира правка «Старта» применяется по окончании правки, а не на каждом шаге стрелки."""
        self.win.run_btn.setChecked(True)
        applied = []
        self.win.scheduler.set_plan = lambda plan, f=self.win.scheduler.set_plan: (applied.append(plan.start), f(plan))[1]
        for hhmm in ("11:01", "11:02", "11:03"):
            self.set_start(hhmm)
        self.assertEqual(applied, [], "пока правят — эфир по-прежнему по старому времени")
        self.win._start_save.timeout.emit()
        self.assertTrue(applied and set(applied) == {"11:03"}, f"только итоговое время, без 11:01 и 11:02: {applied}")

    def test_copy_template_during_broadcast_keeps_it_running(self):
        self.win.run_btn.setChecked(True)
        self.win.duplicate_plan()
        self.assertTrue(self.win.run_btn.isChecked(), "эфир не остановлен")
        self.assertEqual(self.win.current_plan().id, "a", "выбранным остался шаблон эфира")
        self.assertEqual(len(self.store.plans), 3)


class WindowsTest(_WindowBase):
    def test_agenda_and_start_time(self):
        self.win.start_edit.setTime(self.win.start_edit.time().fromString("11:00", "HH:mm"))
        self.assertEqual(len(self.win.rows), len(PLAN.schedule))
        self.win.run_btn.setChecked(True)
        self.assertEqual(self.win.hero_label.text(), "ДО НАЧАЛА")
        self.assertEqual(self.win.hero_timer.text(), "02:00")

    def test_stopped_broadcast_board_stands_still(self):
        """Эфир не идёт или остановлен — табло стоит: без отсчёта, подсветки текущего блока и заполнения полосы."""
        self.clock.t = at("11:05")                           # по часам идёт «ПРЕЗЕНТАЦИЯ»
        self.win.scheduler.poll()
        idle = ("ЭФИР НЕ ИДЁТ", "16:00")
        self.assertEqual((self.win.hero_label.text(), self.win.hero_timer.text()), idle)
        self.assertEqual({r._mode for r in self.win.rows}, {""}, "ни один блок не «идёт»")
        self.assertIsNone(self.win.overall.now, "полоса эфира пустая")
        self.assertEqual(self.win.overall_lbl.text(), "всего 16:00 · 11:00–11:16")
        self.assertIn("Эфир не идёт", self.win.status.text())
        self.win.run_btn.setChecked(True)
        self.assertEqual(self.win.hero_label.text(), "СЕЙЧАС")
        self.assertEqual(self.win.rows[2]._mode, "now")
        self.win.run_btn.setChecked(False)                   # «■ Остановить эфир»
        self.assertEqual((self.win.hero_label.text(), self.win.hero_timer.text()), idle, "сразу, без ожидания")
        self.clock.t = at("11:06")
        self.win.scheduler.poll()
        self.assertEqual(self.win.hero_timer.text(), "16:00", "и дальше не тикает")
        self.assertEqual({r._mode for r in self.win.rows}, {""})

    def test_layout_fits_narrow_and_wide_window(self):
        """Отсчёт не обрезается в узком окне, повестка остаётся читаемой, старт виден целиком."""
        from PySide6.QtGui import QFontMetrics
        self.clock.t = at("02:00")                           # «До начала 9:00:00» — самый длинный отсчёт
        self.win.run_btn.setChecked(True)
        for width in (1020, 1700):
            self.win.resize(width, 800)
            self.win.show()
            app.processEvents()
            t = self.win.hero_timer
            self.assertLessEqual(QFontMetrics(t.font()).horizontalAdvance(t.text()), t.width(), width)
            self.assertGreaterEqual(self.win.agenda_scroll.width(), 340, width)
            e = self.win.start_edit
            self.assertLess(e.fontMetrics().horizontalAdvance("23:50"), e.lineEdit().width(), "старт виден")
            b = self.win.break_min
            self.assertLess(b.fontMetrics().horizontalAdvance("120 мин"), b.lineEdit().width(), "длительность перерыва видна")
        self.assertEqual(len(self.win.agenda.findChildren(type(self.win.rows[0]))), len(self.win.rows),
                         "старых строк повестки не осталось")

    def test_reminders_on_control_screen_until_acked(self):
        self.win.run_btn.setChecked(True)
        self.walk(at("11:02"))                        # «Зарядка» — с 11:02
        cards = self.win.notifier.cards
        self.assertEqual([(c.seg.activity.name, c.heads_up) for c in cards], [("Зарядка", False)],
                         "«сейчас» заменило «скоро»")
        area = screens.control_screen(self.win.settings).availableGeometry()
        self.assertTrue(area.contains(cards[0].geometry()), "карточка — на мониторе управления")
        self.walk(at("11:05"))
        self.assertEqual(len(self.win.notifier.cards), 1, "висит, пока не отметили, даже после конца блока")
        self.win.notifier.close(cards[0])
        self.assertEqual(self.win.notifier.cards, [])

    def test_break_overlay_on_demo_screen_stays_until_hidden(self):
        self.win.run_btn.setChecked(True)
        self.walk(at("11:10"))                        # перерыв 11:10–11:14
        self.assertIsNone(self.win.overlay, "по расписанию — только напоминание, заставку включает ведущий")
        o = self.start_break_from_card()
        self.assertIsNotNone(o)
        self.assertEqual(o.geometry(), screens.demo_screen(self.win.settings).geometry(), "весь экран демонстрации")
        self.assertEqual(o.left_text(), "04:00")
        self.walk(at("11:15"))
        self.assertIs(self.win.overlay, o, "после конца перерыва заставка ждёт, пока её уберут")
        self.assertEqual(o.left_text(), "ПРОДОЛЖАЕМ")
        self.assertFalse([c for c in self.win.notifier.cards if c.seg.activity.breaks], "вместо карточки — пульт")
        panel = self.win.break_panel
        self.assertTrue(screens.control_screen(self.win.settings).availableGeometry().contains(panel.geometry()))
        panel.refresh()
        self.assertEqual(panel.big.text(), "00:00")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(o, Qt.MouseButton.LeftButton)  # случайный щелчок и Esc по экрану демонстрации — не убирают
        QTest.keyClick(o, Qt.Key.Key_Escape)
        self.assertTrue(o.isVisible())
        self.assertIs(self.win.overlay, o)
        panel.stop_btn.click()                        # «Убрать» на пульте
        self.assertIsNone(self.win.overlay)
        self.assertFalse(panel.isVisible(), "пульт ушёл вместе с заставкой")

    def test_break_any_time_from_window_and_tray(self):
        """Перерыв в любой момент — без эфира, кнопкой в окне и из трея; план не сдвигается."""
        before = [s.start for s in self.win.scheduler.segs]
        self.win.break_min.setValue(7)
        self.win.break_btn.click()                           # эфир не ведётся — всё равно можно
        o = self.win.overlay
        self.assertIsNotNone(o)
        self.assertEqual(o.geometry(), screens.demo_screen(self.win.settings).geometry())
        self.assertEqual((o.end - self.clock.t, o.left_text()), (timedelta(minutes=7), "07:00"))
        self.assertEqual(self.win.notifier.cards, [], "у ведущего — пульт, а не карточка")
        self.assertEqual(self.win.break_panel.big.text(), "07:00")
        self.assertEqual(self.win.break_btn.text(), "■ Убрать с экрана")
        self.win.break_btn.click()                           # повторное нажатие — убрать
        self.assertEqual((self.win.overlay, self.win.notifier.cards), (None, []))
        self.assertEqual(self.win.break_btn.text(), "☕ Перерыв сейчас")

        self.win._fill_tray_break()                          # меню в трее
        items = [a.text() for a in self.win.tray_break.actions() if a.text()]
        self.assertEqual(items, ["☕ 7 мин (как в окне)", "5 мин", "10 мин", "15 мин", "20 мин", "■ Убрать заставку"])
        self.assertFalse(self.win.tray_break.actions()[-1].isEnabled(), "убирать пока нечего")
        next(a for a in self.win.tray_break.actions() if a.text() == "15 мин").trigger()
        self.assertEqual(self.win.overlay.left_text(), "15:00")
        self.win._fill_tray_break()
        self.win.tray_break.actions()[-1].trigger()          # «Убрать заставку» из трея
        self.assertIsNone(self.win.overlay)
        self.assertEqual([s.start for s in self.win.scheduler.segs], before, "расписание не сдвинулось")
        self.assertEqual(wstore.Settings.load().manual_break_min, 7, "длительность запомнилась")

    def test_eyes_any_time_from_window_and_tray(self):
        """Зарядка в любой момент, как перерыв: видео гимнастики — на экран демонстрации; повторно — убрать."""
        from PySide6.QtGui import QColor, QImage
        img = Path(wstore.DATA_DIR) / "eyes_now.png"
        q = QImage(32, 18, QImage.Format.Format_RGB32)
        q.fill(QColor("green"))
        q.save(str(img))
        self.win.settings.eyes_media = "нет-такого-файла.mp4"
        self.assertFalse(self.win.start_eyes(), "видео нет — подсказка, а не пустой экран")
        self.assertIsNone(self.win.media)
        self.win.settings.eyes_media = str(img)
        self.win.eyes_btn.click()                            # эфир не ведётся — всё равно можно
        self.assertIsNotNone(self.win.media)
        self.assertEqual(self.win.media.geometry(), screens.demo_screen(self.win.settings).geometry())
        self.assertEqual(self.win.eyes_btn.text(), "■ Убрать с экрана")
        self.win.eyes_btn.click()
        self.assertIsNone(self.win.media)
        self.assertEqual(self.win.eyes_btn.text(), "👁 Зарядка сейчас")
        tray = next(a for a in self.win.tray.contextMenu().actions() if a.text() == "👁 Зарядка сейчас")
        tray.trigger()                                       # из трея
        self.assertIsNotNone(self.win.media)
        self.win._hide_demo()

    def test_break_panel_pause_and_minutes(self):
        """Пульт перерыва: пауза замораживает отсчёт у зрителей, ±1 мин, «Заново»; после конца +1 мин — снова отсчёт."""
        self.win.start_break(10)
        o, panel = self.win.overlay, self.win.break_panel
        self.clock.t += timedelta(minutes=3)
        panel.refresh()
        self.assertEqual((o.left_text(), panel.big.text()), ("07:00", "07:00"))
        self.assertEqual(panel.progress.value(), 300)
        panel.pause_btn.click()
        self.assertEqual(panel.pause_btn.text(), "▶ Продолжить")
        self.clock.t += timedelta(minutes=2)
        self.assertEqual(o.left_text(), "07:00", "на паузе отсчёт стоит")
        panel.pause_btn.click()
        self.clock.t += timedelta(minutes=1)
        self.assertEqual(o.left_text(), "06:00")
        panel.more_btn.click()
        self.assertEqual(o.left_text(), "07:00")
        panel.less_btn.click()
        panel.less_btn.click()
        self.assertEqual(o.left_text(), "05:00")
        panel.restart_btn.click()
        self.assertEqual(o.left_text(), "09:00", "заново — на всю (уже изменённую) длительность")
        self.clock.t += timedelta(minutes=12)
        panel.refresh()
        self.assertEqual((o.left_text(), panel.big.text()), ("ПРОДОЛЖАЕМ", "00:00"))
        panel.more_btn.click()
        self.assertEqual(o.left_text(), "01:00", "время вышло, +1 мин — ещё минута отсчёта")
        for _ in range(3):
            panel.less_btn.click()
        self.assertEqual(o.left_text(), "ПРОДОЛЖАЕМ", "не меньше нуля")
        self.win._hide_break()
        self.assertIsNone(self.win.overlay)

    def test_break_panel_seek_like_video(self):
        """Ползунок пульта перерыва перематывает отсчёт, как у видео: щелчок — сразу, перетаскивание — по отпусканию."""
        self.win.start_break(10)
        o, panel, bar = self.win.overlay, self.win.break_panel, self.win.break_panel.progress
        self.assertTrue(bar.isEnabled())
        bar.setValue(500)
        bar.sliderMoved.emit(500)                       # щелчок по середине полосы
        self.assertEqual((o.left_text(), panel.big.text()), ("05:00", "05:00"))
        bar.setSliderDown(True)                         # тянут ползунок
        bar.setValue(800)
        bar.sliderMoved.emit(800)
        self.assertEqual(panel.big.text(), "02:00", "на пульте видно, что будет")
        self.assertEqual(o.left_text(), "05:00", "у зрителей — пока прежнее")
        bar.setSliderDown(False)                        # отпустили
        self.assertEqual(o.left_text(), "02:00")
        panel.pause_btn.click()
        self.clock.t += timedelta(minutes=1)
        bar.setValue(100)
        bar.sliderMoved.emit(100)
        self.assertEqual(o.left_text(), "09:00", "на паузе перемотка тоже работает")
        self.assertTrue(o.paused, "и отсчёт остаётся на паузе")
        bar.setValue(1000)
        bar.sliderMoved.emit(1000)
        self.assertEqual(o.left_text(), "ПРОДОЛЖАЕМ", "в конец — время вышло")
        self.win._hide_break()

    def test_curtain_text_from_settings(self):
        """Текст занавеса — из настроек (на экране заглавными, на пульте — как написан); пусто — «Сейчас продолжим»;
        длинный текст переносится и уменьшается, чтобы поместиться на экране."""
        from PySide6.QtCore import QRectF
        self.assertEqual(wstore.Settings().curtain_text, "Сейчас продолжим")
        self.win.settings.curtain_text = "Технические неполадки Zoom"
        self.win.show_curtain()
        self.assertEqual(self.win.curtain.text, "ТЕХНИЧЕСКИЕ НЕПОЛАДКИ ZOOM")
        self.assertIn("«Технические неполадки Zoom»", self.win.curtain_panel.title.text())
        self.win.hide_curtain()
        self.win.settings.curtain_text = "   "
        self.win.show_curtain()
        self.assertEqual(self.win.curtain.text, "СЕЙЧАС ПРОДОЛЖИМ")
        self.win.hide_curtain()
        rect = QRectF(0, 0, 1000, 300)
        long = "ОЧЕНЬ ДЛИННАЯ НАДПИСЬ " * 6
        self.assertLess(overlay.fit_px(rect, long, 100), overlay.fit_px(rect, "КОРОТКО", 100))

        dlg = SettingsDialog(self.win.settings, self.win)
        dlg.curtain_text.setText("  Пауза на минуту ")
        self.assertEqual(dlg.result_settings().curtain_text, "Пауза на минуту")
        dlg._test_curtain()                                  # проба — на экране демонстрации
        probe = [w for w in dlg._probe if isinstance(w, overlay.CurtainOverlay)]
        self.assertEqual(probe[0].text, "ПАУЗА НА МИНУТУ")
        dlg.reject()
        dlg.deleteLater()

    def test_emergency_curtain(self):
        """«🎭 Занавес»: экран демонстрации закрыт «Сейчас продолжим», у ведущего — пульт «Убрать занавес»;
        перерыв под занавесом остаётся; убирается только кнопкой (или той же клавишей)."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.win.start_break(5)
        o = self.win.overlay
        self.win.curtain_btn.click()
        c, panel = self.win.curtain, self.win.curtain_panel
        self.assertIsNotNone(c)
        self.assertEqual(c.geometry(), screens.demo_screen(self.win.settings).geometry())
        self.assertTrue(screens.control_screen(self.win.settings).availableGeometry().contains(panel.geometry()))
        self.assertEqual(self.win.curtain_btn.text(), "■ Убрать занавес")
        QTest.mouseClick(c, Qt.MouseButton.LeftButton)
        QTest.keyClick(c, Qt.Key.Key_Escape)
        self.assertTrue(c.isVisible(), "случайный щелчок и Esc не убирают")
        panel.stop_btn.click()
        self.assertIsNone(self.win.curtain)
        self.assertFalse(c.isVisible() or panel.isVisible())
        self.assertIs(self.win.overlay, o, "перерыв под занавесом остался")
        self.assertTrue(o.isVisible())
        self.assertEqual(self.win.curtain_btn.text(), self.win._curtain_text())
        self.assertIn("Занавес", self.win.curtain_btn.text())
        self.win._hide_break()

    def test_curtain_hotkey_toggles(self):
        """Глобальная клавиша (сообщение WM_HOTKEY от Windows) включает и убирает занавес."""
        import ctypes
        from ctypes import wintypes
        from PySide6.QtCore import QByteArray
        from webinar import hotkey
        key = self.win.curtain_key
        msg = wintypes.MSG(None, hotkey.WM_HOTKEY, key.id, 0)
        for expect in (True, False):
            handled = key.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"), ctypes.addressof(msg))
            self.assertTrue(handled[0])
            app.processEvents()
            self.assertEqual(self.win.curtain is not None, expect)
        other = wintypes.MSG(None, hotkey.WM_HOTKEY, key.id + 100, 0)
        self.assertFalse(key.nativeEventFilter(QByteArray(b"windows_generic_MSG"), ctypes.addressof(other))[0])

    def test_curtain_key_parse(self):
        """Клавиша занавеса: по умолчанию Scroll Lock; буква без Ctrl/Alt не годится (мешала бы печатать)."""
        from webinar import hotkey
        self.assertEqual(wstore.Settings().curtain_key, "ScrollLock")
        self.assertEqual(hotkey.parse("ScrollLock"), (0, 0x91))
        self.assertEqual(hotkey.parse("Ctrl+Alt+Z"), (hotkey.MOD_CONTROL | hotkey.MOD_ALT, ord("Z")))
        self.assertEqual(hotkey.parse("F9"), (0, 0x78))
        self.assertEqual(hotkey.parse("Shift+F12"), (hotkey.MOD_SHIFT, 0x7B))
        for bad in ("", "Z", "Shift+Z", "Space", "Ctrl+Alt+Z, Ctrl+X"):
            self.assertIsNone(hotkey.parse(bad), bad)

    def test_curtain_key_from_settings(self):
        """Клавишу занавеса меняют в ⚙ Настройках: подпись кнопки — новая; неподходящая не сохраняется."""
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QKeySequence
        dlg = SettingsDialog(self.win.settings, self.win)
        self.assertEqual(dlg.result_settings().curtain_key, "ScrollLock")
        dlg.curtain_key.setKeySequence(QKeySequence("Ctrl+Alt+K"))
        self.assertEqual(dlg.result_settings().curtain_key, "Ctrl+Alt+K")
        dlg.curtain_key.setKeySequence(QKeySequence(Qt.Key.Key_Q))
        self.assertIn("мешало бы печатать", dlg.curtain_hint.text())
        self.assertEqual(dlg.result_settings().curtain_key, "Ctrl+Alt+K", "буква без Ctrl/Alt — остаётся прежняя")
        dlg.curtain_key.clear()
        self.assertEqual(dlg.result_settings().curtain_key, "", "выключить")
        dlg.deleteLater()

        self.win.settings.curtain_key = "Ctrl+Alt+K"
        self.win._register_curtain_key()
        if self.win.curtain_key.ok:                          # сочетание может быть занято на этом компьютере
            self.assertEqual(self.win.curtain_btn.text(), "🎭 Занавес · Ctrl+Alt+K")
        self.win.settings.curtain_key = ""
        self.win._register_curtain_key()
        self.assertEqual(self.win.curtain_btn.text(), "🎭 Занавес")
        self.assertFalse(self.win.curtain_key.ok)

    def test_switching_demo_never_uncovers_screen(self):
        """Зарядка → перерыв, занавес → перерыв: прежнее уходит только когда новое уже на экране (без мелькания)."""
        from PySide6.QtGui import QColor, QImage
        img = Path(wstore.DATA_DIR) / "eyes_swap.png"
        q = QImage(32, 18, QImage.Format.Format_RGB32)
        q.fill(QColor("green"))
        q.save(str(img))
        self.win._show_media(str(img))
        self.win.show_curtain()
        old_media, old_curtain = self.win.media, self.win.curtain
        seen = []
        for w in (old_media, old_curtain):
            w.closed.connect(lambda: seen.append(self.win.overlay is not None and self.win.overlay.isVisible()))
        self.win.start_break(5)
        self.assertEqual(seen, [True, True], "в момент закрытия прежнего заставка перерыва уже видна")
        self.assertIsNone(self.win.media)
        self.assertIsNone(self.win.curtain)
        self.assertEqual((self.win.eyes_btn.text(), self.win.curtain_btn.text()),
                         ("👁 Зарядка сейчас", self.win._curtain_text()))
        self.win._hide_break()

    def test_panel_stop_removes_its_own_screen(self):
        """«Убрать» на пульте закрывает свою заставку, даже если окно таймера уже «забыло» про неё."""
        self.win.start_break(5)
        o, panel = self.win.overlay, self.win.break_panel
        self.win.overlay = None                              # рассинхрон: окно считает, что заставки нет
        panel.stop_btn.click()
        self.assertFalse(o.isVisible(), "заставка ушла с экрана демонстрации")
        self.assertFalse(panel.isVisible(), "и пульт вместе с ней")
        self.assertEqual(self.win.break_btn.text(), "☕ Перерыв сейчас")

    def test_lesson_panels_and_overall_timer(self):
        """Повестка: каждый урок — панель с заголовком, перерыв между панелями; сверху — прошло/осталось."""
        from webinar.ui.lessons import LessonPanel
        panels = self.win.lesson_panels
        self.assertEqual([(p.title.text(), p.info.text()) for p in panels],
                         [("УРОК 1", "11:00–11:10 · 10 мин"), ("УРОК 2", "11:14–11:16 · 2 мин")])
        self.assertEqual([len(p.findChildren(type(self.win.rows[0]))) for p in panels], [3, 1])
        brk = self.win.rows[3]
        self.assertNotIsInstance(brk.parent(), LessonPanel, "перерыв — между панелями, не внутри")
        self.win.run_btn.setChecked(True)
        self.assertEqual(self.win.overall_lbl.text(), "до начала 02:00 · всего 16:00")
        self.clock.t = at("11:05", 30)
        self.win.scheduler.poll()
        self.assertEqual(self.win.overall_lbl.text(), "прошло 05:30 · осталось 10:30")
        self.assertEqual([p.state for p in panels], ["now", ""])
        self.clock.t = at("11:15")
        self.win.scheduler.poll()
        self.assertEqual([p.state for p in panels], ["past", "now"])
        self.clock.t = at("12:00")
        self.win.scheduler.poll()
        self.assertEqual(self.win.overall_lbl.text(), "всего 16:00 · 11:00–11:16")
        parts = [(k, label) for k, _a, _b, label in self.win.overall._parts]
        self.assertEqual(parts, [("lesson", "Урок 1 · 10 мин"), ("break", "☕ 4"), ("lesson", "Урок 2 · 2 мин")])

    def test_lesson_names_on_board(self):
        named = copy.deepcopy(PLAN)
        named.lesson_names = ["Теория"]
        self.store.plans = [named]
        self.win._fill_plans(named.id)
        self.assertEqual([p.title.text() for p in self.win.lesson_panels], ["УРОК 1 · Теория", "УРОК 2"])
        self.assertEqual([label for k, _a, _b, label in self.win.overall._parts if k == "lesson"],
                         ["Теория · 10 мин", "Урок 2 · 2 мин"])

    def test_break_started_early_keeps_host_adjustments(self):
        """«☕ Начать перерыв» на «скоро перерыв» — заставка раньше времени, на всю длительность;
        в начале перерыва по расписанию она та же (пауза не теряется)."""
        self.win.run_btn.setChecked(True)
        self.walk(at("11:09"))                               # перерыв 11:10–11:14, предупреждение за минуту
        o = self.start_break_from_card()
        self.assertIsNotNone(o)
        self.assertEqual(o.left_text(), "04:00", "перерыв не короче из-за раннего начала")
        o.pause()
        self.walk(at("11:11"))                               # перерыв начался по расписанию
        self.assertIs(self.win.overlay, o, "та же заставка")
        self.assertTrue(o.paused, "пауза ведущего сохранилась")

    def test_scheduled_break_never_starts_by_itself(self):
        """Перерыв провели раньше кнопкой и убрали — в его время по расписанию заставка сама не появляется."""
        self.win.run_btn.setChecked(True)
        self.walk(at("11:08"))
        self.win.start_break(2)                              # «☕ Перерыв сейчас» раньше расписания
        self.win._hide_break()
        self.walk(at("11:16"))                               # весь перерыв по расписанию прошёл
        self.assertIsNone(self.win.overlay, "ничего не запустилось само")
        self.assertFalse(self.win.break_panel is not None and self.win.break_panel.isVisible(), "и пульта нет")

    def test_late_break_gets_full_length(self):
        """Ведущий задержался — перерыв всё равно на всю длительность с момента нажатия."""
        self.win.run_btn.setChecked(True)
        self.walk(at("11:12"))                               # перерыв 11:10–11:14, ведущий задержался на 2 мин
        o = self.start_break_from_card()
        self.assertEqual(o.left_text(), "04:00", "полные 4 мин с момента нажатия")
        self.win._hide_break()

    def test_snoozed_break_card_does_not_come_back_during_break(self):
        """«⏰ 1 мин» на «скоро перерыв», а перерыв уже идёт с пультом — карточка «сейчас» не появляется."""
        from webinar.ui import notify as wnotify
        self.win.run_btn.setChecked(True)
        self.walk(at("11:09"))
        card = next(c for c in self.win.notifier.cards if c.seg.activity.breaks)
        old = wnotify.SNOOZE_MS
        wnotify.SNOOZE_MS = 0
        try:
            self.win.notifier.snooze(card)
            self.win.start_break()                           # ведущий начал перерыв — у него пульт
            self.walk(at("11:11"))
            app.processEvents()
            app.processEvents()
        finally:
            wnotify.SNOOZE_MS = old
        self.assertIsNotNone(self.win.break_panel)
        self.assertFalse([c for c in self.win.notifier.cards if c.seg.activity.breaks], "только пульт")

    def test_replan_while_live_does_not_repeat_reminder(self):
        """Во время эфира поправили «Старт сегодня» на минуту — о текущем блоке второй раз не напоминает."""
        self.win.run_btn.setChecked(True)
        self.walk(at("11:11"))                               # идёт перерыв
        o = self.start_break_from_card()
        o.add(timedelta(minutes=2))
        self.win.start_edit.setTime(self.win.start_edit.time().addSecs(60))   # 11:01 — перерыв всё ещё идёт
        self.assertIs(self.win.overlay, o, "заставка не пересоздана — +2 мин ведущего на месте")

    def test_new_day_refreshes_agenda(self):
        """Таймер провёл ночь в трее — утром повестка на сегодня, а не «эфир завершён» вчерашний."""
        first = self.win.scheduler.segs[0].start
        self.clock.t = self.clock.t + timedelta(days=1)
        self.win.scheduler.poll()
        self.assertEqual(self.win.scheduler.segs[0].start, first + timedelta(days=1))
        self.assertEqual(self.win.hero_sub.text().split(" · ")[0], "Старт в 11:00")
        self.win.run_btn.setChecked(True)
        self.assertEqual(self.win.hero_label.text(), "ДО НАЧАЛА", "сегодняшний эфир — ещё впереди")

    def test_settings_save_keeps_positions_moved_meanwhile(self):
        """Пока открыты настройки, передвинули пульт — «Сохранить» не откатывает его место."""
        orig = SettingsDialog.exec

        def fake_exec(dlg):
            self.win.settings.player_pos = "10,20"           # пульт передвинули, пока окно открыто
            dlg.heads.setValue(3)                            # а в окне поменяли только «Предупреждать»
            return 1
        SettingsDialog.exec = fake_exec
        try:
            self.win.open_settings()
        finally:
            SettingsDialog.exec = orig
        self.assertEqual((self.win.settings.player_pos, self.win.settings.heads_up_min), ("10,20", 3))

    def test_start_from_selected_activity(self):
        """Двойной щелчок по активности — эфир с неё: старт пересчитан, эфир включён, напоминание о ней — сразу."""
        self.clock.t = at("15:30", 20)
        row = self.win.rows[1]                               # «Зарядка» (после «Приветствия» 2 мин)
        row.mouseDoubleClickEvent(None)
        self.assertEqual(self.win.start_edit.time().toString("HH:mm"), "15:28")
        self.assertTrue(self.win.run_btn.isChecked(), "эфир включён")
        self.assertEqual(self.win.scheduler.state().index, 1, "идёт выбранная активность")
        self.assertEqual([(c.seg.activity.name, c.heads_up) for c in self.win.notifier.cards], [("Зарядка", False)])
        self.win.notifier.clear()
        self.win.rows[1].start_here.emit(self.win.rows[1].seg)   # во время эфира — ещё раз с того же места
        self.assertEqual([c.seg.activity.name for c in self.win.notifier.cards], ["Зарядка"], "напомнило снова")

    def test_live_broadcast_resumes_after_restart(self):
        """Таймер перезапустили во время эфира — эфир продолжается с тем же стартом, а не сначала."""
        self.clock.t = at("11:03")
        self.win.run_btn.setChecked(True)
        self.assertEqual(wstore.Settings.load().live, f"{PLAN.id}|11:00|2026-10-26")
        again = MainWindow(self.store, wstore.Settings.load(), self.clock)
        again.scheduler._timer.stop()
        try:
            self.assertTrue(again.run_btn.isChecked(), "эфир продолжен")
            self.assertEqual(again.start_edit.time().toString("HH:mm"), "11:00")
            self.assertEqual(again.scheduler.state().index, 1)
        finally:
            again.run_btn.setChecked(False)
            again.quit_app()
        self.assertEqual(wstore.Settings.load().live, "", "остановили — продолжать нечего")
        self.clock.t = at("12:00")                           # эфир (11:00–11:16) уже кончился
        s = wstore.Settings.load()
        s.live = f"{PLAN.id}|11:00|2026-10-26"
        late = MainWindow(self.store, s, self.clock)
        late.scheduler._timer.stop()
        self.assertFalse(late.run_btn.isChecked(), "кончившийся эфир не продолжается")
        late.quit_app()

    def test_reminder_card_texts_and_action_button(self):
        """Карточка понятная: что происходит и сколько; кнопка действия — только если есть что показать."""
        from PySide6.QtWidgets import QPushButton
        from PySide6.QtGui import QColor, QImage
        img = Path(wstore.DATA_DIR) / "eyes_card.png"
        q = QImage(16, 9, QImage.Format.Format_RGB32)
        q.fill(QColor("green"))
        q.save(str(img))
        self.win.settings.eyes_media = str(img)
        self.win.run_btn.setChecked(True)
        self.walk(at("11:01"))                               # за минуту до «Зарядки» (11:02)
        card = self.win.notifier.cards[0]
        buttons = lambda c: [b.text() for b in c.findChildren(QPushButton)]   # noqa: E731
        self.assertEqual((card.label.text(), card.left.text()), ("СКОРО НАЧНЁТСЯ", "через 01:00"))
        self.assertEqual(buttons(card), ["▶ Показать картинку", "⏰ Напомнить через минуту", "✓ Понятно"])
        self.clock.t = at("11:03")
        card.refresh()
        self.assertEqual((card.label.text(), card.left.text()), ("ИДЁТ СЕЙЧАС", "осталось 02:00"))
        self.clock.t = at("11:06")
        card.refresh()
        self.assertEqual((card.label.text(), card.left.text()), ("ВРЕМЯ ВЫШЛО", "закончилась"))
        plain = self.win.notifier.show(self.win.scheduler.segs[4], False)   # «Выводы» — показывать нечего
        self.assertEqual(buttons(plain), ["⏰ Напомнить через минуту", "✓ Понятно"], "без лишней кнопки")
        brk = self.win.notifier.show(self.win.scheduler.segs[3], True)      # «скоро перерыв»
        self.assertIn("☕ Начать перерыв", buttons(brk))

    def test_update_found_shows_header_button(self):
        from webinar import updater
        self.assertTrue(self.win.update_btn.isHidden())
        self.win._on_update_found(updater.Release("9.9.0", "", "https://x", 1))
        self.assertFalse(self.win.update_btn.isHidden())
        self.assertEqual(self.win.update_btn.text(), "⬆ Обновление 9.9.0")

    def test_theme_switch_on_the_fly(self):
        """☀/🌙 в заголовке: тема меняется сразу — таблица стилей, повестка, карточки; выбор запоминается."""
        from webinar.ui import style
        try:
            self.assertEqual((style.current, self.win.theme_btn.text()), ("dark", "☀"))
            self.win.run_btn.setChecked(True)
            self.walk(at("11:01"))
            card = self.win.notifier.cards[0]
            dark_card = card.frame.styleSheet()
            self.win.theme_btn.click()
            self.assertEqual((style.current, self.win.theme_btn.text()), ("light", "🌙"))
            self.assertIn(style.THEMES["light"]["BG"], app.styleSheet())
            self.assertEqual(wstore.Settings.load().theme, "light", "запомнено")
            self.assertNotEqual(card.frame.styleSheet(), dark_card, "карточка перекрашена")
            self.assertIn(style.THEMES["light"]["CARD_SOON"][0], card.frame.styleSheet())
            self.assertTrue(self.win.run_btn.isChecked(), "эфир не прервался")
            self.win.theme_btn.click()
            self.assertEqual(style.current, "dark")
        finally:
            style.apply("dark")
            app.setStyleSheet(style.APP_QSS)

    def test_light_palette_complete(self):
        from webinar.ui import style
        self.assertEqual(set(style.THEMES["light"]), set(style.THEMES["dark"]), "у тем одинаковый набор цветов")

    def test_video_has_player_on_control_monitor(self):
        """У видео — пульт на мониторе управления (у картинки — нет); «Убрать» — видео и пульт уходят вместе."""
        from PySide6.QtCore import QEvent
        from shiboken6 import isValid
        video = Path(wstore.DATA_DIR) / "eyes.mp4"
        video.write_bytes(b"")
        self.win._show_media(str(video))
        panel = self.win.player_panel
        self.assertIsNotNone(panel)
        self.assertTrue(screens.control_screen(self.win.settings).availableGeometry().contains(panel.geometry()))
        self.assertEqual(panel.title.text(), "eyes")
        from PySide6.QtWidgets import QWidget
        self.assertEqual(self.win.media.findChildren(QWidget), [],
                         "кадры рисуются в самом окне, как заставка перерыва (QVideoWidget через Direct3D моргал)")
        from PySide6.QtMultimedia import QMediaPlayer
        self.win.media._on_status(QMediaPlayer.MediaStatus.EndOfMedia)
        self.assertIsNotNone(self.win.media, "видео кончилось — стоп-кадр, экран не открывается сам")
        self.assertTrue(self.win.media.isVisible())
        panel.stop_btn.click()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIsNone(self.win.media)
        self.assertFalse(isValid(panel) and panel.isVisible(), "пульт ушёл вместе с видео")
        self.assertIsNone(self.win.player_panel)
        self.assertEqual(self.win.eyes_btn.text(), "👁 Зарядка сейчас")

        from PySide6.QtGui import QColor, QImage
        img = Path(wstore.DATA_DIR) / "eyes_pic.png"
        q = QImage(32, 18, QImage.Format.Format_RGB32)
        q.fill(QColor("green"))
        q.save(str(img))
        self.win._show_media(str(img))
        self.assertIsNone(self.win.player_panel, "у картинки пульта нет")
        self.win._hide_demo()

    def test_player_panel_seek_pause_volume(self):
        """Пульт: пауза/играть, ±10 с (не дальше начала и конца), с начала, громкость, перетаскивание."""
        from PySide6.QtCore import QObject, QPoint, Signal
        from PySide6.QtMultimedia import QMediaPlayer

        from webinar.ui.player import PlayerPanel, fmt_ms

        class FakePlayer(QObject):
            positionChanged = Signal(int)
            durationChanged = Signal(int)
            playbackStateChanged = Signal(object)

            def __init__(self):
                super().__init__()
                self.pos, self.state = 5_000, QMediaPlayer.PlaybackState.PlayingState

            def position(self): return self.pos
            def duration(self): return 60_000
            def playbackState(self): return self.state
            def setPosition(self, ms): self.pos = ms
            def play(self): self.state = QMediaPlayer.PlaybackState.PlayingState
            def pause(self): self.state = QMediaPlayer.PlaybackState.PausedState

        class FakeAudio:
            vol, muted = 1.0, False
            def volume(self): return self.vol
            def setVolume(self, v): self.vol = v
            def isMuted(self): return self.muted
            def setMuted(self, m): self.muted = m

        p, a = FakePlayer(), FakeAudio()
        screen = screens.control_screen(self.win.settings)
        panel = PlayerPanel(p, a, "Гимнастика", screen)
        self.assertEqual(panel.time.text(), "0:05 / 1:00")
        self.assertEqual(panel.play_btn.text(), "❚❚ Пауза")
        panel.play_btn.click()
        self.assertEqual(p.state, QMediaPlayer.PlaybackState.PausedState)
        self.assertEqual(panel.play_btn.text(), "▶ Играть")
        panel.play_btn.click()
        self.assertEqual(p.state, QMediaPlayer.PlaybackState.PlayingState)
        panel.back_btn.click()
        self.assertEqual(p.pos, 0, "назад — не раньше начала")
        panel.fwd_btn.click()
        self.assertEqual(p.pos, 10_000)
        for _ in range(6):
            panel.fwd_btn.click()
        self.assertLess(p.pos, 60_000, "вперёд — не до самого конца: видео не закрывается само")
        panel.restart_btn.click()
        self.assertEqual((p.pos, panel.slider.value()), (0, 0))
        panel.volume.setValue(40)
        self.assertAlmostEqual(a.vol, 0.4)
        panel.mute_btn.click()
        self.assertTrue(a.muted)
        self.assertEqual(panel.mute_btn.text(), "🔇")
        self.assertEqual(fmt_ms(3_725_000), "1:02:05")

        area = screen.availableGeometry()
        panel.place()                                        # по умолчанию — внизу по центру
        self.assertTrue(area.contains(panel.geometry()))
        self.assertAlmostEqual(panel.geometry().center().x(), area.center().x(), delta=2)
        far = PlayerPanel(p, a, "x", screen, QPoint(-5000, 99999))     # чужая позиция — всё равно на экране
        far.place()
        self.assertTrue(area.contains(far.geometry()))
        moved = []
        panel.dropped.connect(moved.append)
        panel._drag_from = QPoint(0, 0)
        panel.move(area.left() + 40, area.top() + 50)
        panel.mouseReleaseEvent(None)
        self.assertEqual(moved, [QPoint(40, 50)])
        for w in (panel, far):
            w.close()

    def test_stop_clears_everything(self):
        self.win.run_btn.setChecked(True)
        self.walk(at("11:11"))
        self.assertIsNotNone(self.start_break_from_card())
        self.win.run_btn.setChecked(False)
        self.assertEqual((self.win.notifier.cards, self.win.overlay), ([], None))
        self.walk(at("11:20"))
        self.assertEqual(self.win.notifier.cards, [], "эфир не ведётся — напоминаний нет")

    def test_plans_new_duplicate_delete(self):
        self.win.plans.setCurrentRow(0)
        self.win.duplicate_plan()
        self.assertEqual([p.title for p in self.store.plans], ["Тест", "Тест (копия)"])
        self.assertNotEqual(self.store.plans[0].id, self.store.plans[1].id)
        self.assertEqual(self.win.current_plan().title, "Тест (копия)", "копия выбрана")
        self.assertEqual([p.title for p in wstore.PlanStore().plans], ["Тест", "Тест (копия)"], "сохранено")


class ButtonsAndMediaTest(_WindowBase):
    """Кнопки напоминания и файл активности на экране демонстрации."""

    def test_snooze_close_next(self):
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtGui import QColor, QImage
        img = Path(wstore.DATA_DIR) / "eyes.png"
        q = QImage(64, 36, QImage.Format.Format_RGB32)
        q.fill(QColor("green"))
        q.save(str(img))
        self.win.settings.eyes_media = str(img)
        self.win.run_btn.setChecked(True)
        self.walk(at("11:02"))
        card = self.win.notifier.cards[0]
        self.assertEqual(card.seg.activity.name, "Зарядка")

        notify.SNOOZE_MS, old = 50, notify.SNOOZE_MS        # «через минуту» — в тесте через 50 мс
        try:
            card.snoozed.emit(card)
            self.assertEqual(self.win.notifier.cards, [], "спрятано")
            loop = QEventLoop()
            QTimer.singleShot(200, loop.quit)
            loop.exec()
            self.assertEqual([c.seg.activity.name for c in self.win.notifier.cards], ["Зарядка"], "напомнило снова")
        finally:
            notify.SNOOZE_MS = old

        card = self.win.notifier.cards[0]
        card.next.emit(card)                                 # «Далее ▶»
        self.assertEqual(self.win.notifier.cards, [])
        self.assertIsNotNone(self.win.media, "гимнастика — на экране демонстрации")
        self.assertEqual(self.win.media.geometry(), screens.demo_screen(self.win.settings).geometry())
        self.win._hide_demo()
        self.assertIsNone(self.win.media)

    def test_card_tint_follows_phase(self):
        """Что предстоит и что идёт — разными оттенками; карточка «скоро» сама перекрашивается в «сейчас»."""
        seg = segments(PLAN, DAY)[1]                         # «Зарядка» 11:02–11:05
        self.clock.t = at("11:01")
        card = notify.Card(seg, True, self.clock)
        self.assertEqual(card.phase, "soon")
        soon_css = card.frame.styleSheet()
        self.clock.t = at("11:03")
        card.refresh()
        self.assertEqual(card.phase, "now")
        self.assertNotEqual(card.frame.styleSheet(), soon_css, "другой оттенок")
        self.clock.t = at("11:06")
        card.refresh()
        self.assertEqual((card.phase, card.label.text()), ("over", "ВРЕМЯ ВЫШЛО"))
        backgrounds = {notify.phase_style(ph)[0] for ph in ("soon", "now", "over")}
        self.assertEqual(len(backgrounds), 3, "у фаз разные фоны")
        card.close()

    def test_drag_card_saves_position(self):
        """Карточку перетащили мышью — столбик переехал, позиция сохранена и действует для следующих."""
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        self.win.run_btn.setChecked(True)
        self.walk(at("11:02"))
        card = self.win.notifier.cards[0]
        self.assertLessEqual(card.width(), notify.WIDTH, "компактная карточка")
        area = screens.control_screen(self.win.settings).availableGeometry()
        start = card.pos()
        grip = QPoint(card.width() // 2, 6)                  # верхний край — не кнопка
        h = card.windowHandle()
        QTest.mousePress(h, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, grip)
        QTest.mouseMove(h, grip + QPoint(-200, 150))
        # карточка переехала вместе с курсором — он снова над той же точкой карточки
        QTest.mouseRelease(h, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, grip)
        self.assertEqual(card.pos(), start + QPoint(-200, 150), "карточка там, где отпустили")
        self.assertEqual(self.win.settings.note_pos, f"{card.x() - area.left()},{card.y() - area.top()}")
        self.assertEqual(wstore.Settings.load().note_pos, self.win.settings.note_pos, "сохранено в файл")

        self.walk(at("11:09"))                               # следующее напоминание — «скоро перерыв»
        names = [c.seg.activity.name for c in self.win.notifier.cards]
        self.assertIn("ПЕРЕРЫВ", names)
        self.assertEqual(self.win.notifier.cards[0].pos(), card.pos(), "столбик начинается с той же точки")

        self.win.notifier.anchor = QPoint(10_000, 10_000)    # монитор сменили — не уехать за край
        self.win.notifier.layout()
        for c in self.win.notifier.cards:
            self.assertTrue(area.contains(c.geometry()), "карточка на экране")

    def test_block_media_overrides_settings_and_missing_file_ignored(self):
        seg = segments(Plan("x", "11:00", [Activity("Зарядка для глаз", DEMO_OFF, 5, media="нет-такого.mp4")]), DAY)[0]
        self.win.settings.eyes_media = ""
        self.assertEqual(self.win.media_of(seg), "", "нет файла — ничего не показываем")
        self.win._start_activity(seg)
        self.assertIsNone(self.win.media)

    def test_break_title_font_is_furore_when_installed(self):
        from PySide6.QtGui import QFontDatabase
        f = overlay.title_font(100)
        expected = "Furore" if "Furore" in QFontDatabase.families() else "Segoe UI"
        self.assertEqual((f.family(), f.pixelSize()), (expected, 100))

    def test_add_lesson(self):
        """«+ Добавить урок»: перерыв и блок на всю продолжительность урока; уроки разделены линиями."""
        dlg = PlanEditor(Plan("x", "11:00", [Activity("Теория", DEMO_ON, 45)]), lesson_min=60, break_min=15)
        self.assertEqual(dlg.table.marks, [], "один урок — разделять нечего")
        dlg.add_lesson()
        s = dlg.plan.schedule
        self.assertEqual([(a.name, a.min, a.breaks) for a in s],
                         [("Теория", 45, False), ("ПЕРЕРЫВ", 15, True), ("Урок 2", 60, False)])
        self.assertEqual(dlg.table.marks, [0, 1, 2], "линии: начало, до и после перерыва")
        self.assertIn("2-й урок: <b>60</b>/60", dlg.parts_lbl.text())
        dlg.plan.schedule.append(Activity("ПЕРЕРЫВ", DEMO_NONE, 5, is_break=True))
        dlg.add_lesson()                                     # в конце уже перерыв — второй не добавляется
        self.assertEqual([a.name for a in dlg.plan.schedule][-2:], ["ПЕРЕРЫВ", "Урок 3"])

    def test_add_block_after_selected_or_at_end(self):
        """«+ Добавить блок» — после выбранного блока; ничего не выбрано — в конец. Урок — всегда в конец."""
        dlg = PlanEditor(Plan("x", "11:00", [Activity("a", DEMO_ON, 5), Activity("b", DEMO_ON, 5),
                                             Activity("c", DEMO_ON, 5)]), lesson_min=0)
        names = lambda: [a.name for a in dlg.plan.schedule]            # noqa: E731
        dlg._add()
        self.assertEqual(names(), ["a", "b", "c", "Новый блок"], "не выбрано — в конец")
        self.assertEqual(dlg.table.selected, 3, "новый блок сразу выбран")
        dlg.table.select(0)
        dlg._add()
        self.assertEqual(names(), ["a", "Новый блок", "b", "c", "Новый блок"], "после выбранного")
        name0 = dlg.table.cellWidget(0, C_NAME)
        self.assertEqual(dlg.table.row_of(name0), 0)
        self.assertIsNone(dlg.table.row_of(dlg.title), "поле не из таблицы")
        dlg.table.select(2)
        dlg.add_lesson()
        self.assertEqual(names()[-2:], ["ПЕРЕРЫВ", "Урок 2"], "урок — всегда в конец")

    def test_editor_unsubscribes_from_app_focus(self):
        """Редактор подписывается на смену фокуса во всём приложении — и отписывается при закрытии."""
        dlg = PlanEditor(PLAN)
        dlg.reject()
        import warnings
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            app.focusChanged.disconnect(dlg._focus_changed)        # уже отписан — PySide только предупреждает
        self.assertTrue(any("Failed to disconnect" in str(w.message) for w in caught))

    def test_lesson_lines_stay_in_place_after_scroll(self):
        """Прокрутили таблицу — слой с линиями границ уроков не уезжает вместе с полями (линии съезжали)."""
        p = Plan("x", "11:00", [Activity(f"a{i}", DEMO_ON, 1) for i in range(30)]
                 + [Activity("ПЕРЕРЫВ", DEMO_NONE, 10, is_break=True), Activity("b", DEMO_ON, 1)])
        dlg = PlanEditor(p, lesson_min=0)
        dlg.resize(900, 400)
        dlg.show()
        app.processEvents()
        dlg.table.scrollToBottom()
        app.processEvents()
        self.assertGreater(dlg.table.verticalScrollBar().value(), 0, "таблица прокручена")
        self.assertEqual(dlg.table._lessons.geometry(), dlg.table.viewport().rect())
        dlg.close()

    def test_lessons_reorder_from_strip(self):
        """Полоса «Уроки»: плитка на урок; перестановка переносит все блоки урока и его название."""
        p = Plan("x", "11:00", [Activity("a1", DEMO_ON, 5), Activity("a2", DEMO_ON, 5),
                                Activity("ПЕРЕРЫВ", DEMO_NONE, 10, is_break=True), Activity("b1", DEMO_ON, 7)])
        dlg = PlanEditor(p, lesson_min=45)
        strip = dlg.lessons_list
        self.assertEqual([strip.item(i).text() for i in range(strip.count())],
                         ["⠿ 1 · без названия · 10 мин", "⠿ 2 · без названия · 7 мин"])
        dlg.set_lesson_name(0, "  Теория ")
        self.assertEqual(strip.item(0).text(), "⠿ 1 · Теория · 10 мин")
        dlg.reorder_lessons([1, 0])
        self.assertEqual([a.name for a in dlg.plan.schedule], ["b1", "ПЕРЕРЫВ", "a1", "a2"])
        self.assertEqual([strip.item(i).text() for i in range(strip.count())],
                         ["⠿ 1 · без названия · 7 мин", "⠿ 2 · Теория · 10 мин"], "название — вместе с уроком")
        dlg.set_lesson_name(0, "Практика")
        dlg._save()
        self.assertEqual(dlg.result_plan.lesson_names, ["Практика", "Теория"])
        self.assertEqual(plan_from(plan_to(dlg.result_plan)).lesson_names, ["Практика", "Теория"])
        one = PlanEditor(Plan("y", "11:00", [Activity("a", DEMO_ON, 5)]), lesson_min=45)
        self.assertEqual(one.lessons_list.count(), 1, "один урок — тоже можно назвать")

    def test_lock_lesson_timing(self):
        """«Зафиксировать тайминг»: блоки урока только для просмотра, не двигаются, внутрь не вставить; разморозить —
        снова можно. Фиксация хранится в шаблоне и едет с уроком при перестановке."""
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QSpinBox
        p = Plan("x", "11:00", [Activity("a1", DEMO_ON, 20), Activity("a2", DEMO_ON, 25),
                                Activity("ПЕРЕРЫВ", DEMO_NONE, 10, is_break=True), Activity("b1", DEMO_ON, 30)])
        dlg = PlanEditor(p, lesson_min=45)
        mins = dlg.table.cellWidget(0, C_MIN)
        mins.show()
        app.processEvents()
        self.assertGreater(mins.lineEdit().width(), 20, "число видно")
        self.assertEqual(mins.buttonSymbols(), QSpinBox.ButtonSymbols.UpDownArrows, "стрелки ▲▼ есть")
        wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        app.sendEvent(mins, wheel)
        self.assertEqual(mins.value(), 20, "колёсико мыши не меняет минуты")
        QTest.keyClick(mins, Qt.Key.Key_Up)
        self.assertEqual(dlg.plan.schedule[0].min, 20, "урок заполнен (20 + 25 = 45) — больше нельзя")
        QTest.keyClick(mins, Qt.Key.Key_Down)
        self.assertEqual(dlg.plan.schedule[0].min, 19, "↓ — минус минута")
        mins.lineEdit().selectAll()
        QTest.keyClicks(mins, "99")
        self.assertLessEqual(dlg.plan.schedule[0].min, 20, "больше свободного в уроке не ввести")
        mins.setValue(20)
        dlg.set_lesson_locked(0, True)
        names = lambda: [a.name for a in dlg.plan.schedule]            # noqa: E731
        self.assertFalse(dlg.table.cellWidget(0, C_MIN).isEnabled(), "минуты не правятся")
        self.assertFalse(dlg.table.cellWidget(1, C_NAME).isEnabled())
        self.assertTrue(dlg.table.cellWidget(3, C_MIN).isEnabled(), "другой урок — правится")
        self.assertEqual(dlg.table.cellWidget(0, C_HANDLE).text(), "🔒")
        self.assertTrue(dlg.lessons_list.item(0).text().startswith("⠿ 🔒 1"))
        dlg.table.select(0)
        dlg._add()
        self.assertEqual(names(), ["a1", "a2", "ПЕРЕРЫВ", "b1"], "внутрь зафиксированного урока — нельзя")
        self.assertIn("зафиксирован", dlg.notice.text())
        dlg.move_row(0, 4)                                   # блок зафиксированного урока — не переносится
        dlg.move_row(3, 1)                                   # и внутрь него — тоже
        dlg._remove(0)
        self.assertEqual(names(), ["a1", "a2", "ПЕРЕРЫВ", "b1"])
        dlg.reorder_lessons([1, 0])                          # переставить уроки целиком — можно
        self.assertEqual(names(), ["b1", "ПЕРЕРЫВ", "a1", "a2"])
        self.assertEqual([a.locked for a in dlg.plan.schedule], [False, False, True, True], "замок — с уроком")
        dlg._save()
        again = plan_from(plan_to(dlg.result_plan))
        self.assertEqual([a.locked for a in again.schedule], [False, False, True, True], "сохраняется в шаблоне")
        self.assertFalse(dlg.table.cellWidget(2, C_MIN).isEnabled(), "заморожено — минуты неактивны")
        dlg.set_lesson_locked(1, False)                      # разморозить
        self.assertTrue(dlg.table.cellWidget(2, C_MIN).isEnabled(), "после разморозки — снова со стрелками")
        dlg.table.select(2)
        dlg._add()
        self.assertEqual(names(), ["b1", "ПЕРЕРЫВ", "a1", "Новый блок", "a2"], "после разморозки — снова можно")

    def test_own_lesson_length_in_editor(self):
        """У шаблона может быть своя продолжительность урока; «Как в настройках» — из общих настроек."""
        p = Plan("x", "11:00", [Activity("a", DEMO_ON, 50)])
        dlg = PlanEditor(p, lesson_min=45)
        self.assertEqual((dlg.lesson_edit.value(), dlg.plan.part_min), (None, 45))
        self.assertEqual(dlg.plan.over_limit(), [(1, 50)])
        dlg.lesson_edit.setValue(60)
        dlg.lesson_edit.changed.emit(60)
        self.assertEqual((dlg.plan.lesson_min, dlg.plan.part_min, dlg.plan.over_limit()), (60, 60, []))
        dlg.lesson_edit.mode.setCurrentIndex(dlg.lesson_edit.mode.findData("custom"))
        dlg.lesson_edit.custom.setValue(90)
        self.assertEqual((dlg.plan.lesson_min, dlg.plan.part_min), (90, 90), "своя — 90 мин")
        self.assertFalse(dlg.lesson_edit.custom.isHidden())
        dlg._save()
        self.assertEqual(dlg.result_plan.lesson_min, 90)
        again = PlanEditor(dlg.result_plan, lesson_min=45)
        self.assertEqual((again.lesson_edit.value(), again.plan.part_min), (90, 90), "открылся со своей")
        again.lesson_edit.mode.setCurrentIndex(again.lesson_edit.mode.findData("follow"))
        self.assertEqual((again.plan.lesson_min, again.plan.part_min), (None, 45))
        self.assertTrue(again.lesson_edit.custom.isHidden())

    def test_lesson_length_widget_values(self):
        from webinar.ui.lessons import LessonLengthEdit
        w = LessonLengthEdit()
        for v in (45, 60, 0, 75):
            w.setValue(v)
            self.assertEqual(w.value(), v)
        self.assertEqual(w.mode.findData("follow"), -1, "в общих настройках «как в настройках» нет")

    def test_lesson_length_in_settings(self):
        """Продолжительность урока — в общих настройках; редактор шаблона берёт её оттуда."""
        s = wstore.Settings()
        self.assertEqual(s.lesson_min, 45)
        dlg = SettingsDialog(s)
        dlg.lesson.setValue(40)
        self.assertEqual(dlg.result_settings().lesson_min, 40)
        self.win.settings.lesson_min = 40
        captured = []
        orig = PlanEditor.exec
        PlanEditor.exec = lambda ed: captured.append(ed) or 0
        try:
            self.win.edit_plan()
        finally:
            PlanEditor.exec = orig
        ed = captured[0]
        self.assertEqual((ed.plan.part_min, ed.lesson_edit.value()), (40, None), "как в настройках — 40")
        self.assertIn("Как в настройках · 40 мин", ed.lesson_edit.mode.currentText())
        self.assertEqual(plan_from({"start": "11:00", "schedule": [{"name": "a", "min": 1}]}).part_min, 45)


class BreakOverlayThemeTest(unittest.TestCase):
    """Заставку видят зрители: надписи белые при любой теме окна таймера (в светлой были тёмными и пропадали)."""

    def test_text_is_light_in_light_theme(self):
        from PySide6.QtGui import QGuiApplication
        from webinar.ui import style
        from webinar.ui.overlay import BreakOverlay
        app = QApplication.instance() or QApplication([])
        style.apply("light")
        try:
            now = datetime(2026, 10, 27, 13, 0)
            ov = BreakOverlay(QGuiApplication.primaryScreen(), now + timedelta(minutes=9, seconds=38), lambda: now)
            ov.resize(640, 360)
            img = ov.grab().toImage()
            # самый светлый пиксель в полосе с отсчётом «09:38» (фон — тёмный градиент)
            brightest = max(img.pixelColor(x, y).lightness() for x in range(200, 440, 2) for y in range(190, 250, 2))
            ov.close()
            self.assertGreater(brightest, 220)
            # время вышло: «ПРОДОЛЖАЕМ» и под ним «ПЕРЕРЫВ ЗАВЕРШЁН» — обе строки видны
            done = BreakOverlay(QGuiApplication.primaryScreen(), now, lambda: now)
            done.resize(640, 360)
            img = done.grab().toImage()
            band = lambda y0, y1: max(img.pixelColor(x, y).lightness() for x in range(120, 520, 2) for y in range(y0, y1, 2))
            self.assertGreater(band(120, 175), 220, "ПРОДОЛЖАЕМ")
            self.assertGreater(band(195, 230), 220, "ПЕРЕРЫВ ЗАВЕРШЁН")
            done.close()
            # свой цвет из настроек: отсчёт рисуется им (самый «красный» пиксель — красный)
            red = BreakOverlay(QGuiApplication.primaryScreen(), now + timedelta(minutes=5), lambda: now, "", "Перерыв", "#FF0000")
            red.resize(640, 360)
            img = red.grab().toImage()
            reddest = max((img.pixelColor(x, y) for x in range(200, 440, 2) for y in range(190, 250, 2)),
                          key=lambda c: c.red() - c.green())
            red.close()
            self.assertGreater(reddest.red(), 220)
            self.assertLess(reddest.green(), 60)
        finally:
            style.apply("dark")


class SettingsSaveTest(unittest.TestCase):
    def test_save_after_identify_closes_dialog(self):
        """«Сохранить» не закрывало окно, если перед этим показывали номера мониторов (значки уже удалены)."""
        from PySide6.QtCore import QEventLoop, QTimer
        dlg = SettingsDialog(wstore.Settings())
        dlg._keep(screens.identify(dlg._collect(), ms=50))
        loop = QEventLoop()
        QTimer.singleShot(300, loop.quit)
        loop.exec()                                          # значки закрылись и удалились
        dlg.show()
        dlg.accept()
        self.assertFalse(dlg.isVisible())
        self.assertEqual(dlg.result(), 1)

    def test_reminder_clickable_while_settings_or_editor_open(self):
        """Щелчок «как от Windows» (через окно): карточка нажимается, пока открыты настройки или редактор."""
        from PySide6.QtCore import QEventLoop, Qt, QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        for make in (lambda: SettingsDialog(wstore.Settings()), lambda: PlanEditor(PLAN)):
            dlg = make()
            result = {}

            def click_card(dlg=dlg, result=result):
                card = notify.Card(segments(PLAN, DAY)[1], False, datetime.now)
                card.show()
                card.acked.connect(lambda c: result.setdefault("clicked", True))
                btn = next(b for b in card.findChildren(QPushButton) if b.text() == "✓ Понятно")
                QTest.mouseClick(card.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 btn.mapTo(card, btn.rect().center()))
                card.close()
                result["modality"] = dlg.windowModality()
                dlg.reject()

            QTimer.singleShot(50, click_card)
            dlg.exec()                                       # как в программе — exec(), не show()
            self.assertEqual(result.get("modality"), Qt.WindowModality.WindowModal, type(dlg).__name__)
            self.assertTrue(result.get("clicked"), f"кнопка карточки не нажалась при открытом {type(dlg).__name__}")
            QEventLoop().processEvents()

    def test_media_paths_relative_to_app_folder(self):
        """Файлы из папки приложения хранятся относительными путями — папку webinar_timer можно перенести."""
        inside = wstore.MEDIA_DIR / "Фон.jpg"
        self.assertEqual(wstore.portable(str(inside)), "media/Фон.jpg")
        self.assertEqual(Path(wstore.resolve("media/Фон.jpg")), inside)
        outside = str(Path(tempfile.gettempdir()) / "чужой.mp4")
        self.assertEqual(wstore.portable(outside), outside, "вне папки — как есть")
        self.assertEqual(wstore.existing("media/нет-такого.mp4"), "")
        s = wstore.Settings()
        self.assertEqual((s.break_image, s.eyes_media), ("media/Фон.jpg", "media/Гимнастика для глаз.mp4"))
        self.assertEqual(wstore.APP_DIR.name, "webinar_timer")

    def test_media_roundtrip(self):
        p = plan_from({"start": "11:00", "schedule": [{"name": "Зарядка", "min": 5, "media": "C:/v/eyes.mp4"}]})
        self.assertEqual(p.schedule[0].media, "C:/v/eyes.mp4")
        self.assertEqual(plan_to(p)["schedule"][0]["media"], "C:/v/eyes.mp4")


class EditorTest(unittest.TestCase):
    def test_video_length_in_editor(self):
        """У блока с видео — длина ролика; длиннее блока — «⚠» и «подогнать минуты»; урок не позволяет — отказ."""
        from webinar import media_info
        video = Path(tempfile.mkdtemp()) / "Гимнастика.mp4"
        video.write_bytes(b"")
        media_info._cache[media_info._key(str(video))] = 6 * 60_000 + 30_000      # ролик 6:30
        p = Plan("x", "11:00", [Activity("Зарядка для глаз", DEMO_OFF, 5), Activity("Теория", DEMO_ON, 30)])
        dlg = PlanEditor(p, lesson_min=45, eyes_media=str(video))
        length, fit = dlg._lengths[0]
        self.assertEqual(length.text(), "⚠ 6:30", "видео из настроек длиннее 5-минутного блока")
        self.assertFalse(fit.isHidden())
        self.assertEqual(dlg._lengths[1][0].text(), "", "у блока без видео — ничего")
        fit.click()
        self.assertEqual(dlg.plan.schedule[0].min, 7, "минуты — по ролику, с округлением вверх")
        self.assertEqual(dlg._lengths[0][0].text(), "6:30")
        self.assertTrue(dlg._lengths[0][1].isHidden())

        full = Plan("y", "11:00", [Activity("Зарядка для глаз", DEMO_OFF, 5), Activity("Теория", DEMO_ON, 40)])
        dlg = PlanEditor(full, lesson_min=45, eyes_media=str(video))
        dlg._lengths[0][1].click()
        self.assertEqual(dlg.plan.schedule[0].min, 5, "урок заполнен — минуты не меняются")
        self.assertIn("не помещается", dlg.notice.text())

    def test_editor_columns_leave_room_for_name(self):
        """Колонка минут — по трём цифрам, а не по полю ввода; окно не сжимается так, что пропадает название блока."""
        p = Plan("x", "11:00", [Activity("Зарядка для глаз", DEMO_OFF, 5), Activity("СР прошлого занятия", DEMO_ON, 30)])
        dlg = PlanEditor(p, lesson_min=45)
        hh = dlg.table.horizontalHeader()
        self.assertEqual(hh.sectionResizeMode(C_MIN), hh.ResizeMode.Fixed, "минуты не раздуваются по полю ввода")
        dlg.resize(300, 600)
        dlg.show()
        QApplication.processEvents()
        name = dlg.fontMetrics().horizontalAdvance("ЗАРЯДКА ДЛЯ ГЛАЗ")
        self.assertGreaterEqual(hh.sectionSize(C_NAME), name, "название блока видно и в самом узком окне")
        self.assertEqual(dlg.table.horizontalScrollBar().maximum(), 0, "таблица не уезжает вбок")
        dlg.close()

    def test_video_panel_plan_line(self):
        """Пульт видео: сколько осталось, когда закончится и насколько ролик выходит за план блока."""
        from webinar.ui.player import plan_line
        now = at("11:02")
        self.assertEqual(plan_line(0, 0, now, at("11:05")), ("", 0), "длина ещё не известна")
        self.assertEqual(plan_line(60_000, 253_000, now, at("11:05")),
                         ("осталось 3:13 · закончится в 11:05 · по плану до 11:05", 0), "13 с — не опоздание")
        self.assertEqual(plan_line(0, 390_000, now, at("11:05")),
                         ("осталось 6:30 · закончится в 11:08 · по плану до 11:05, +4 мин", 4))
        self.assertEqual(plan_line(0, 390_000, now, None), ("осталось 6:30 · закончится в 11:08", 0),
                         "видео не из повестки — без плана")

    def test_edit_and_json(self):
        dlg = PlanEditor(PLAN)
        dlg.title.setText("Новый")
        dlg._add()
        dlg.table.cellWidget(5, C_NAME).setText("Перерыв на кофе")
        self.assertTrue(dlg.plan.schedule[5].breaks, "по названию — перерыв")
        dlg.move_row(5, 4)                                  # перетащили на строку выше
        dlg._save()
        p = dlg.result_plan
        self.assertEqual((p.title, p.id, p.schedule[4].name), ("Новый", PLAN.id, "Перерыв на кофе"))
        self.assertEqual(len(PLAN.schedule), 5, "исходный шаблон не меняется до сохранения")

        dlg = PlanEditor(PLAN)
        dlg.json.setPlainText('{"start": "9:30", "schedule": [{"name": "Код", "demo": "on", "min": 45}]}')
        dlg._apply_json()
        self.assertEqual((dlg.start.time().toString("HH:mm"), len(dlg.plan.schedule)), ("09:30", 1))
        dlg.json.setPlainText("{плохой")
        dlg._apply_json()
        self.assertIn("Не получилось", dlg.error.text())

    def test_enter_finishes_input(self):
        """Enter в поле — выход из поля (ввод зафиксирован); блок не добавляется (раньше жал «+ Добавить блок»)."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        dlg = PlanEditor(PLAN)
        dlg.show()
        name = dlg.table.cellWidget(1, C_NAME)
        name.setFocus()
        QTest.keyClicks(name, " intro")                     # латиница: QTest.keyClicks в PySide падает на кириллице
        QTest.keyClick(name, Qt.Key.Key_Return)
        app.processEvents()
        self.assertEqual((len(dlg.plan.schedule), dlg.isVisible(), dlg.result_plan), (5, True, None))
        self.assertFalse(name.hasFocus(), "вышли из поля")
        self.assertEqual(dlg.plan.schedule[1].name, "Зарядка intro", "введённое сохранено")
        spin = dlg.table.cellWidget(1, C_MIN)
        spin.setFocus()
        QTest.keyClick(spin, Qt.Key.Key_Return)
        self.assertFalse(spin.hasFocus(), "и из счётчика минут")
        last = dlg.table.cellWidget(4, C_NAME)
        last.setFocus()
        QTest.keyClick(last, Qt.Key.Key_Return)
        self.assertEqual(len(dlg.plan.schedule), 5, "и в последнем блоке Enter ничего не добавляет")
        settings = SettingsDialog(wstore.Settings())
        self.assertFalse(any(b.autoDefault() or b.isDefault() for b in settings.findChildren(QPushButton_)))
        dlg.close()

    def test_drag_rows(self):
        """Перенос блоков мышью: вниз, вверх, на своё место; бросок над таблицей — через dropEvent."""
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        dlg = PlanEditor(PLAN)
        names = lambda: [a.name for a in dlg.plan.schedule]  # noqa: E731
        self.assertEqual(names(), ["Приветствие", "Зарядка", "ПРЕЗЕНТАЦИЯ", "ПЕРЕРЫВ", "Выводы"])
        dlg.move_row(0, 3)                                  # первый — перед четвёртым
        self.assertEqual(names(), ["Зарядка", "ПРЕЗЕНТАЦИЯ", "Приветствие", "ПЕРЕРЫВ", "Выводы"])
        dlg.move_row(4, 0)                                  # последний — в начало
        self.assertEqual(names()[0], "Выводы")
        before = names()
        dlg.move_row(2, 2)
        dlg.move_row(2, 3)
        self.assertEqual(names(), before, "на своё место — без изменений")
        self.assertIsInstance(dlg.table.cellWidget(0, C_HANDLE), QLabel_)

        dlg.resize(900, 600)
        dlg.show()
        mime = QMimeData()
        mime.setData(ROW_MIME, b"0")
        rect = dlg.table.visualRect(dlg.table.model().index(3, C_NAME))
        drop = QDropEvent(QPointF(rect.center().x(), rect.bottom() - 2), Qt.DropAction.MoveAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        first = names()[0]
        dlg.table.dropEvent(drop)                            # нижняя половина 4-й строки — встать после неё
        self.assertEqual(names()[3], first)
        dlg.close()

    def test_spin_arrows_clickable_in_every_style(self):
        """Стрелки ▲▼ счётчиков (минуты, старт) нажимаются: поле ввода не перекрывает кнопки.
        В стиле windows11 (Windows 11) поле раньше закрывало стрелки — они не нажимались."""
        from PySide6.QtWidgets import QSpinBox, QStyle, QStyleFactory, QStyleOptionSpinBox, QTimeEdit
        from webinar.ui.style import APP_QSS
        old_style, old_qss = app.style().name(), app.styleSheet()
        try:
            for name in QStyleFactory.keys():
                app.setStyle(name)
                app.setStyleSheet(APP_QSS)
                for w in (QSpinBox(), QTimeEdit()):
                    w.resize(118, 29)
                    w.show()
                    app.processEvents()
                    opt = QStyleOptionSpinBox()
                    w.initStyleOption(opt)
                    for sc in (QStyle.SubControl.SC_ScrollBarAddLine, QStyle.SubControl.SC_ScrollBarSubLine):
                        r = w.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, sc, w)
                        self.assertIsNone(w.childAt(r.center()), f"{name}: {type(w).__name__} {sc.name}")
                    w.close()
        finally:
            app.setStyle(old_style)
            app.setStyleSheet(old_qss)

    def test_part_limit_45(self):
        """Части занятия до и после перерыва — не больше 45 минут: счётчик не даёт превысить, сохранить нельзя."""
        p = default_plan()
        self.assertEqual([p.part_total(x) for x in p.parts()], [45, 45], "пример: 45 + перерыв + 45")
        dlg = PlanEditor(p)
        spin = dlg.table.cellWidget(1, C_MIN)              # «Целеполагание», 1-я часть заполнена
        spin.stepUp()
        self.assertEqual((spin.value(), dlg.plan.schedule[1].min), (5, 5), "часть полна — не увеличить")
        dlg.table.cellWidget(2, C_MIN).setValue(10)          # презентацию 14 → 10: освободилось 4 мин
        spin.stepUp()
        self.assertEqual(dlg.plan.schedule[1].min, 6, "теперь можно")
        self.assertEqual(spin.maximum(), 9)
        brk = dlg.table.cellWidget(6, C_MIN)                 # сам перерыв не ограничен
        brk.setValue(30)
        self.assertEqual(dlg.plan.schedule[6].min, 30)
        self.assertIn("42</b>/45", dlg.parts_lbl.text())      # 45 − 4 + 1

        dlg.move_row(8, 2)                                   # презентацию 2-й части (20 мин) — в 1-ю
        self.assertEqual([t for _n, t in dlg.plan.over_limit()], [62])
        dlg._save()
        self.assertIsNone(dlg.result_plan, "превышение — не сохраняется")
        self.assertIn("1-й урок — 62 мин из 45", dlg.error.text())

        free = PlanEditor(dlg.plan, lesson_min=0)            # в настройках — «без предела»
        self.assertEqual((free.lesson_edit.value(), free.plan.part_min), (None, 0), "как в настройках — без предела")
        free._save()
        self.assertEqual(free.result_plan.part_min, 0)
        self.assertEqual(plan_from(plan_to(free.result_plan)).part_min, 0, "предел — в JSON шаблона")
        self.assertEqual(PlanEditor(p, lesson_min=40).plan.part_min, 40, "предел — из общих настроек")

    def test_settings_dialog_screens(self):
        s = wstore.Settings()
        dlg = SettingsDialog(s)
        self.assertEqual(dlg.demo.count(), len(screens.screens()))
        out = dlg.result_settings()
        self.assertEqual(screens.demo_screen(out).name(), dlg.demo.currentData())


from webinar import planned as wplanned  # noqa: E402

AUTOSTART: list[bool] = []
wplanned.set_autostart = AUTOSTART.append      # реестр Windows тесты не трогают


class PlannedLiveTest(_WindowBase):
    """«⏰ Запланировать»: эфир на дату и время включается сам; «Начало — по моей кнопке»."""

    def tearDown(self):
        self.win.settings.planned = ""                 # иначе выход спросит «запланирован эфир — выйти?»
        super().tearDown()

    def plan_at(self, day, start: str) -> None:
        self.win.settings.planned = wplanned.Planned(PLAN.id, day, start).dump()
        self.win._show_planned()

    def test_start_time_with_seconds(self):
        from webinar.model import parse_hms
        self.assertEqual(parse_hms("19:02:30"), (19, 2, 30))
        self.assertEqual(parse_hms("9:05"), (9, 5, 0))
        self.assertEqual(segments(Plan("x", "11:02:30", [Activity("A", DEMO_ON, 1)]), DAY)[0].start, at("11:02", 30))
        with self.assertRaises(ValueError):
            parse_hms("11:02:75")

    def test_planned_turns_live_on_before_start(self):
        """За 10 минут до начала — «Вести эфир» включается сам, со стартом из плана; план снят, автозапуск убран."""
        self.plan_at(DAY, "11:30")
        self.assertIn("11:30", self.win.planned_lbl.text())
        self.clock.t = at("11:19")
        self.win.scheduler.poll()
        self.assertFalse(self.win.run_btn.isChecked(), "рано")
        self.clock.t = at("11:20")
        AUTOSTART.clear()
        self.win.scheduler.poll()
        self.assertTrue(self.win.run_btn.isChecked(), "эфир включён")
        self.assertEqual(self.win.start_edit.time().toString("HH:mm"), "11:30")
        self.assertEqual(self.win.scheduler.state().phase, "before", "отсчёт «до начала»")
        self.assertEqual(self.win.settings.planned, "")
        self.assertEqual(AUTOSTART, [False])
        self.assertEqual(self.store.get(PLAN.id).start, "11:00", "время в шаблоне не меняется")

    def test_planned_other_day_and_missed(self):
        """На завтра — ждёт; кончившийся (таймер не работал) — снимается, эфир не включается."""
        self.plan_at(DAY + timedelta(days=1), "11:00")
        self.win.scheduler.poll()
        self.assertTrue(self.win.settings.planned, "завтрашний — ждёт")
        self.assertIn(f"{DAY + timedelta(days=1):%d.%m.%Y}", self.win.planned_lbl.text())
        self.plan_at(DAY, "09:00")                     # 09:00–09:16 давно прошёл
        self.win.scheduler.poll()
        self.assertEqual(self.win.settings.planned, "")
        self.assertFalse(self.win.run_btn.isChecked())

    def test_planned_waits_for_running_broadcast(self):
        """Идёт другой эфир — запланированный его не прерывает."""
        self.win.run_btn.setChecked(True)
        self.plan_at(DAY, "11:05")
        self.clock.t = at("11:00")
        self.win.scheduler.poll()
        self.assertTrue(self.win.settings.planned, "ждёт конца идущего эфира")
        self.win.run_btn.setChecked(False)

    def test_schedule_dialog(self):
        from webinar.ui.schedule_dialog import ScheduleDialog
        dlg = ScheduleDialog(self.store.plans, PLAN.id, at("10:58"), None, False)
        self.assertEqual(dlg.time.time().toString("HH:mm"), "11:00", "время — из шаблона")
        dlg.time.setTime(dlg.time.time().fromString("10:30", "HH:mm"))
        dlg._accept()
        self.assertIsNone(dlg.result_planned, "прошедшее время не принимается")
        self.assertFalse(dlg.error.isHidden())
        dlg.time.setTime(dlg.time.time().fromString("19:00", "HH:mm"))
        dlg._accept()
        self.assertEqual(dlg.result_planned.dump(), f"{PLAN.id}|2026-10-26|19:00")

    def test_start_by_button(self):
        """Начало по кнопке: до старта — отсчёт, после — «ждём начала +N», напоминаний нет; кнопка — расписание
        от этой секунды; перезапуск таймера продолжает и ожидание, и начатый кнопкой эфир."""
        self.win.by_button.setChecked(True)
        self.win.run_btn.setChecked(True)
        self.assertTrue(self.win._waiting)
        self.assertFalse(self.win.go_btn.isHidden())
        self.assertFalse(self.win.scheduler.running, "напоминаний до кнопки нет")
        self.assertEqual(self.win.hero_label.text(), "ДО НАЧАЛА")
        self.clock.t = at("11:02", 30)
        self.win.scheduler.poll()
        self.assertEqual(self.win.hero_label.text(), "ЖДЁМ НАЧАЛА")
        self.assertEqual(self.win.hero_timer.text(), "+02:30")
        self.assertEqual(self.win.notifier.cards, [])
        self.assertTrue(wstore.Settings.load().live.endswith("|wait"))

        again = MainWindow(self.store, wstore.Settings.load(), self.clock)   # перезапуск во время ожидания
        again.scheduler._timer.stop()
        self.assertTrue(again.run_btn.isChecked() and again._waiting, "ожидание продолжено")
        again.run_btn.setChecked(False)
        again.quit_app()
        self.win.run_btn.setChecked(False)
        self.win.run_btn.setChecked(True)

        self.win.go_now()
        self.assertFalse(self.win._waiting)
        self.assertTrue(self.win.go_btn.isHidden())
        self.assertTrue(self.win.scheduler.running)
        self.assertEqual(self.win.scheduler.segs[0].start, at("11:02", 30), "расписание — от нажатия")
        self.assertEqual(self.win.scheduler.state().index, 0)
        self.assertEqual(wstore.Settings.load().live, f"{PLAN.id}|11:02:30|2026-10-26")
        self.assertEqual(self.store.get(PLAN.id).start, "11:00", "в шаблоне — прежнее время")

        self.clock.t = at("11:04", 40)
        again = MainWindow(self.store, wstore.Settings.load(), self.clock)   # перезапуск после начала
        again.scheduler._timer.stop()
        try:
            self.assertTrue(again.run_btn.isChecked())
            self.assertFalse(again._waiting, "начатый эфир кнопки не ждёт")
            self.assertEqual(again.scheduler.segs[0].start, at("11:02", 30))
            self.assertEqual(again.scheduler.state().index, 1, "11:04:40 — вторая активность (с 11:04:30)")
        finally:
            again.run_btn.setChecked(False)
            again.quit_app()
        self.win.run_btn.setChecked(False)
        self.win.by_button.setChecked(False)
