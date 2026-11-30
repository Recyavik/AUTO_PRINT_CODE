"""1.3.2 — когда программа не ставится или не запускается, человеку есть что прислать:
 * журнал запуска (startup.log) — с первых шагов, ещё до Qt; запуск сорвался — копия на Рабочий стол и окошко
   «пришлите этот файл»; есть и в «Сообщить об ошибке»;
 * установщик ведёт журнал всегда; не установилось — журнал на Рабочий стол;
 * установщик сам закрывает программу, даже открытую в другом сеансе Windows (там её не закрывает
   RestartManager — установка прерывалась с кодом 5).
Без окон на экране.

    python tests/test_v132.py
"""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import quiet  # noqa: E402,F401  — до PySide6: offscreen, своя папка данных

ROOT = Path(__file__).resolve().parent.parent


class StartupLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="apc-startup-"))
        self.desk = Path(tempfile.mkdtemp(prefix="apc-desk-"))

    def test_steps_are_written_as_they_happen(self):
        from autoprint import startup
        boot = startup.Boot(self.dir).begin()
        try:
            boot.step("Qt готов")
            text = (self.dir / startup.LOG_NAME).read_text(encoding="utf-8")   # уже на диске, не в буфере
            self.assertIn("AutoPrintCode", text)
            self.assertIn("Qt готов", text)
            self.assertIn(sys.executable if not getattr(sys, "frozen", False) else "", text)
        finally:
            boot.close()

    def test_failure_copied_to_desktop_with_message(self):
        from autoprint import startup
        shown = []

        def broken_main(boot):
            boot.step("данные: C:\\где-то")
            raise PermissionError("[WinError 5] Отказано в доступе: 'C:\\Program Files\\AutoPrintCode\\data'")

        code = startup.run(broken_main, show=shown.append, desktop=self.desk, directory=self.dir)
        self.assertEqual(code, 1)
        copy = self.desk / startup.DESK_NAME
        self.assertTrue(copy.is_file())
        text = copy.read_text(encoding="utf-8")
        self.assertIn("данные: C:\\где-то", text)                      # на каком шаге сорвалось
        self.assertIn("PermissionError", text)
        self.assertIn("Traceback", text)                                # и где именно
        self.assertEqual(len(shown), 1)
        self.assertIn(str(copy), shown[0])                              # окошко говорит, где файл
        self.assertIn("Пришлите", shown[0])
        self.assertIn("Отказано в доступе", shown[0])

    def test_normal_start_no_dialog_no_desktop_file(self):
        from autoprint import startup
        shown = []
        self.assertEqual(startup.run(lambda boot: 0, show=shown.append, desktop=self.desk, directory=self.dir), 0)
        self.assertEqual(shown, [])
        self.assertFalse((self.desk / startup.DESK_NAME).exists())
        self.assertIn("выход: 0", (self.dir / startup.LOG_NAME).read_text(encoding="utf-8"))

    def test_second_copy_while_first_runs(self):
        """Вторая копия программы (показать окно первой) пишет в тот же журнал, пока первая держит его открытым."""
        from autoprint import startup
        first = startup.Boot(self.dir).begin()
        try:
            first.step("первая запущена")
            self.assertEqual(startup.run(lambda boot: 0, show=None, desktop=self.desk, directory=self.dir), 0)
            first.step("первая работает дальше")
            text = (self.dir / startup.LOG_NAME).read_text(encoding="utf-8")
            self.assertIn("первая запущена", text)
            self.assertIn("выход: 0", text)
            self.assertIn("первая работает дальше", text)
        finally:
            first.close()

    def test_big_log_moves_to_prev(self):
        from autoprint import startup
        (self.dir / startup.LOG_NAME).write_text("x" * (startup.MAX_BYTES + 10), encoding="utf-8")
        startup.Boot(self.dir).begin().close()
        self.assertTrue((self.dir / startup.PREV_NAME).is_file())
        self.assertLess((self.dir / startup.LOG_NAME).stat().st_size, 10_000)

    def test_no_place_to_write_still_starts(self):
        """Писать журнал некуда — программа всё равно запускается (журнал не должен ей мешать)."""
        from autoprint import startup
        bad = self.dir / "файл-а-не-папка"
        bad.write_text("x", encoding="utf-8")
        self.assertEqual(startup.run(lambda boot: (boot.step("шаг"), 0)[1], show=None, desktop=self.desk,
                                     directory=bad), 0)

    def test_selftest_and_exit_codes_pass_through(self):
        from autoprint import startup
        self.assertEqual(startup.run(lambda boot: 3, show=None, desktop=self.desk, directory=self.dir), 3)
        with self.assertRaises(SystemExit):
            startup.run(lambda boot: sys.exit(2), show=None, desktop=self.desk, directory=self.dir)

    def test_app_starts_through_guard(self):
        """app.py запускает main через журнал запуска и отмечает шаги."""
        src = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertRegex(src, r"startup\.run\(main")
        for step in ("Qt готов", "журнал работы", "окно программы", "запущена"):
            self.assertIn(step, src)
        self.assertIn('"--selftest" in sys.argv', src.split("startup.run(")[1][:300])   # сборка — без окошек

    def test_report_has_startup_log(self):
        from autoprint import report, startup
        d = startup.log_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / startup.LOG_NAME).write_text("13:40:00 [1] данные: X\n", encoding="utf-8")
        (d / startup.PREV_NAME).write_text("прошлый запуск\n", encoding="utf-8")
        out = Path(tempfile.mkdtemp(prefix="apc-rep-")) / "r.zip"
        report.save_zip(report.collect(include_settings=False), out)
        names = zipfile.ZipFile(out).namelist()
        self.assertIn("logs/startup.log", names)
        self.assertIn("logs/startup.prev.log", names)


class InstallerTest(unittest.TestCase):
    """Сценарий установщика (Inno Setup): проверяется на настоящей Windows — здесь только, что всё на месте."""

    def setUp(self):
        self.iss = (ROOT / "installer" / "AutoPrintCode.iss").read_text(encoding="utf-8")

    def test_always_logs(self):
        self.assertRegex(self.iss, r"(?m)^SetupLogging=yes")

    def test_failed_install_puts_log_on_desktop(self):
        self.assertIn("procedure DeinitializeSetup", self.iss)
        body = self.iss.split("procedure DeinitializeSetup")[1]
        self.assertIn("{log}", body)
        self.assertIn("{userdesktop}", body)
        self.assertIn("журнал установки", body)

    def test_closes_program_itself_before_copying(self):
        body = self.iss.split("function PrepareToInstall")[1].split("end;")[0]
        self.assertIn("taskkill", body)
        self.assertIn("AutoPrintCode.exe", body)
        self.assertIn("AutoPrintCodeWindow.exe", body)
        # обновление из программы запускает установщик её дочерним процессом: «/T» (всё дерево) закрыл бы и его
        args = re.findall(r"taskkill\.exe'\), '([^']*)'", body)
        self.assertEqual(len(args), 2)
        for a in args:
            self.assertNotIn("/T", a.split())

    def test_failed_update_keeps_installed_version(self):
        """Сорвавшаяся установка не ломает уже стоящую программу. Раньше [InstallDelete] удалял _internal и window
        ДО копирования, а откат при ошибке удаляет только новые файлы — оставалась программа без библиотек
        («Failed to load Python DLL»). Теперь прежние отодвигаются (.setup-bak) и при неудаче возвращаются."""
        prep = self.iss.split("function PrepareToInstall")[1].split("\nend;")[0]
        self.assertIn("MoveAside", prep)                                    # занято — стоп до изменений
        deinit = self.iss.split("procedure DeinitializeSetup")[1].split("\nend;")[0]
        self.assertIn("RestoreAside", deinit)                               # сорвалось — прежняя версия на место
        self.assertLess(deinit.index("RestoreAside"), deinit.index("{log}"))
        self.assertIn("WantRelaunch", deinit)                               # обновление из программы — она снова
        self.assertIn("ExecAsOriginalUser", deinit)                         # открыта, прежней версии
        steps = self.iss.split("procedure CurStepChanged")[1].split("\nend;")[0]
        self.assertIn("DropAside", steps)                                   # получилось — копии убрать
        move = self.iss.split("function MoveAside")[1].split("\nend;")[0]
        for item in ("_internal", "window", "{#AppExe}"):
            self.assertIn(item, self.iss.split("function AsideItem")[1].split("\nend;")[0])
        self.assertIn("RenameFile", move)
        self.assertIn("FilesBusy", move)
        self.assertRegex(self.iss, r"ru\.FilesBusy=.*не тронута")
        for leftover in ("_internal.setup-bak", "window.setup-bak"):
            self.assertIn(leftover, self.iss.split("[UninstallDelete]")[1].split("[Code]")[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
