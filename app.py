import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import pyautogui

import excel_job
import plan_job
import updater
from engine import Control, NotFound, Stopped
from version import VERSION

DEFAULT_PATH = ""

TABS = [
    ("excel", "Данные квартир", excel_job, [
        ("first", "Номер первой квартиры", True),
        ("last", "Номер последней квартиры", True),
        ("row", "Номер строки, на которой заканчивается поиск", True),
    ]),
    ("plan", "План этажа", plan_job, [
        ("first", "Номер первой квартиры", True),
        ("last", "Номер последней квартиры", True),
        ("scale", "Масштаб", False),
        ("row", "Самая нижняя строка для поиска квартиры", True),
    ]),
]


def settings_file():
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    return base / "settings.json"


def load_settings():
    try:
        return json.loads(settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        settings_file().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.control = None
        self.settings = load_settings()
        self.vars = {}

        root.title("Помощник кадастрового инженера")
        root.resizable(False, False)

        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")

        ttk.Label(frame, text="Файл Excel").grid(row=0, column=0, sticky="w")
        self.path = tk.StringVar(value=self.settings.get("path", DEFAULT_PATH))
        ttk.Entry(frame, textvariable=self.path, width=60).grid(row=1, column=0, sticky="we", pady=(2, 10))
        ttk.Button(frame, text="Обзор...", command=self.browse).grid(row=1, column=1, padx=(6, 0), pady=(2, 10))

        self.notebook = ttk.Notebook(frame)
        self.notebook.grid(row=2, column=0, columnspan=2, sticky="we")
        for key, title, module, fields in TABS:
            tab = ttk.Frame(self.notebook, padding=12)
            self.notebook.add(tab, text=title)
            saved = self.settings.get(key, {})
            for index, (name, label, numeric) in enumerate(fields):
                ttk.Label(tab, text=label).grid(row=index, column=0, sticky="w", pady=3)
                variable = tk.StringVar(value=saved.get(name, ""))
                self.vars[(key, name)] = variable
                ttk.Entry(tab, textvariable=variable, width=14).grid(row=index, column=1, sticky="e", padx=(16, 0), pady=3)
            tab.columnconfigure(0, weight=1)

        hint = (
            "1. Заполните поля и нажмите «Запустить», окно свернётся.\n"
            "2. Откройте нужную программу и нажмите Ctrl + 1.\n"
            "Ctrl + 9 пауза, Ctrl + 0 продолжить, Ctrl + 2 остановить.\n"
            "Аварийно: резко уведите курсор мыши в левый верхний угол экрана."
        )
        ttk.Label(frame, text=hint, justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 8))

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=2, sticky="we")
        self.start_button = ttk.Button(buttons, text="Запустить", command=self.start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(buttons, text="Остановить", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)

        footer = ttk.Frame(frame)
        footer.grid(row=5, column=0, columnspan=2, sticky="we", pady=(10, 0))
        self.status = tk.StringVar(value="Готов к работе")
        ttk.Label(footer, textvariable=self.status, foreground="#444").pack(side="left")
        version = "dev" if VERSION == "dev" else f"v{VERSION}"
        ttk.Label(footer, text=f"Версия {version}", foreground="#888").pack(side="right")

        if updater.can_update():
            self.start_button.state(["disabled"])
            self.status.set("Проверяю обновления...")
            threading.Thread(target=self.check_updates, daemon=True).start()

        root.after(100, self.poll)

    def check_updates(self):
        try:
            updater.run(lambda text: self.events.put(("status", text)))
        except Exception:
            pass
        self.events.put(("ready", "Готов к работе"))

    def browse(self):
        chosen = filedialog.askopenfilename(
            title="Выберите файл Excel",
            filetypes=[("Excel", "*.xlsx *.xlsm"), ("Все файлы", "*.*")],
        )
        if chosen:
            self.path.set(chosen)

    def read_values(self, key, fields):
        values = []
        for name, label, numeric in fields:
            text = self.vars[(key, name)].get().strip()
            if not text:
                raise ValueError(f"Заполните поле: {label}")
            if numeric:
                try:
                    values.append(int(text))
                except ValueError:
                    raise ValueError(f"Поле «{label}» должно быть целым числом")
            else:
                values.append(text)
        return values

    def start(self):
        key, title, module, fields = TABS[self.notebook.index(self.notebook.select())]
        path = self.path.get().strip()
        if not path or not Path(path).is_file():
            messagebox.showerror("Ошибка", "Файл Excel не найден. Выберите его кнопкой «Обзор...»")
            return
        try:
            values = self.read_values(key, fields)
        except ValueError as error:
            messagebox.showerror("Ошибка", str(error))
            return

        self.settings["path"] = path
        self.settings[key] = {name: self.vars[(key, name)].get().strip() for name, label, numeric in fields}
        save_settings(self.settings)

        self.control = Control(lambda text: self.events.put(("status", text)))
        self.start_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.status.set("Загружаю Excel...")
        self.root.update_idletasks()
        self.root.iconify()
        threading.Thread(target=self.work, args=(self.control, module, path, values), daemon=True).start()

    def stop(self):
        if self.control:
            self.control.stop()

    def work(self, control, module, path, values):
        try:
            with control:
                module.run(control, path, *values)
            self.events.put(("done", "Готово"))
        except Stopped:
            self.events.put(("done", "Остановлено"))
        except NotFound as error:
            self.events.put(("error", str(error)))
        except pyautogui.FailSafeException:
            self.events.put(("done", "Остановлено: курсор ушёл в угол экрана"))
        except (NameError, UnboundLocalError):
            self.events.put(("error", "Не нашёл нужные данные в таблице. Проверьте номер квартиры и номер последней строки поиска."))
        except Exception as error:
            self.events.put(("error", f"{type(error).__name__}: {error}"))

    def poll(self):
        try:
            while True:
                kind, text = self.events.get_nowait()
                self.status.set(text)
                if kind in ("done", "error"):
                    self.finish(kind, text)
                elif kind == "ready":
                    self.start_button.state(["!disabled"])
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def finish(self, kind, text):
        self.control = None
        self.start_button.state(["!disabled"])
        self.stop_button.state(["disabled"])
        self.root.deiconify()
        self.root.lift()
        self.root.bell()
        if kind == "error":
            messagebox.showerror("Ошибка", text)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
