import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import NamedTuple

import pyautogui

import excel_job
import fias_job
import plan_job
import updater
from engine import Control, JobError, NotFound, Stopped
from version import VERSION

DEFAULT_PATH = ""

DEFAULT_HINT = (
    "1. Заполните поля и нажмите «Запустить», окно свернётся.\n"
    "2. Откройте нужную программу и нажмите Ctrl + 1.\n"
    "Ctrl + 9 пауза, Ctrl + 0 продолжить, Ctrl + 2 остановить.\n"
    "Аварийно: резко уведите курсор мыши в левый верхний угол экрана."
)


class Field(NamedTuple):
    name: str
    label: str
    kind: str
    default: object = ""
    width: int = 14


FILES = {
    "excel": {
        "label": "Файл Excel",
        "title": "Выберите файл Excel",
        "types": [("Excel", "*.xlsx *.xlsm"), ("Все файлы", "*.*")],
        "setting": "path",
    },
    "mdb": {
        "label": "Проект МИ-Сервис (.mdb)",
        "title": "Выберите проект МИ-Сервис",
        "types": [("Проект МИ-Сервис", "*.mdb"), ("Все файлы", "*.*")],
        "setting": "mdb_path",
    },
}

TABS = [
    ("excel", "Данные квартир", excel_job, "excel", [
        Field("first", "Номер первой квартиры", "int"),
        Field("last", "Номер последней квартиры", "int"),
        Field("row", "Номер строки, на которой заканчивается поиск", "int"),
    ]),
    ("plan", "План этажа", plan_job, "excel", [
        Field("first", "Номер первой квартиры", "int"),
        Field("last", "Номер последней квартиры", "int"),
        Field("scale", "Масштаб", "text"),
        Field("row", "Самая нижняя строка для поиска квартиры", "int"),
    ]),
    ("fias", "Сверка ФИАС", fias_job, "mdb", [
        Field("index", "Обновлять почтовый индекс", "flag", True),
        Field("oktmo", "Обновлять ОКТМО", "flag", False),
        Field("dadata", "Ключ DaData (необязательно)", "optional", "", 30),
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


def variable_value(variable):
    value = variable.get()
    return value.strip() if isinstance(value, str) else value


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

        self.file_label = tk.StringVar()
        ttk.Label(frame, textvariable=self.file_label).grid(row=0, column=0, sticky="w")
        self.paths = {
            kind: tk.StringVar(value=self.settings.get(spec["setting"], DEFAULT_PATH))
            for kind, spec in FILES.items()
        }
        self.path_entry = ttk.Entry(frame, width=60)
        self.path_entry.grid(row=1, column=0, sticky="we", pady=(2, 10))
        ttk.Button(frame, text="Обзор...", command=self.browse).grid(row=1, column=1, padx=(6, 0), pady=(2, 10))

        self.notebook = ttk.Notebook(frame)
        self.notebook.grid(row=2, column=0, columnspan=2, sticky="we")
        for key, title, module, file_kind, fields in TABS:
            tab = ttk.Frame(self.notebook, padding=12)
            self.notebook.add(tab, text=title)
            saved = self.settings.get(key, {})
            for index, field in enumerate(fields):
                if field.kind == "flag":
                    variable = tk.BooleanVar(value=saved.get(field.name, field.default))
                    ttk.Checkbutton(tab, text=field.label, variable=variable).grid(
                        row=index, column=0, columnspan=2, sticky="w", pady=3
                    )
                else:
                    ttk.Label(tab, text=field.label).grid(row=index, column=0, sticky="w", pady=3)
                    variable = tk.StringVar(value=saved.get(field.name, field.default))
                    ttk.Entry(tab, textvariable=variable, width=field.width).grid(
                        row=index, column=1, sticky="e", padx=(16, 0), pady=3
                    )
                self.vars[(key, field.name)] = variable
            tab.columnconfigure(0, weight=1)

        self.hint = tk.StringVar(value=DEFAULT_HINT)
        ttk.Label(frame, textvariable=self.hint, justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 8))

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

        self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)
        self.on_tab_changed()

        if updater.can_update():
            self.start_button.state(["disabled"])
            self.status.set("Проверяю обновления...")
            threading.Thread(target=self.check_updates, daemon=True).start()

        root.after(100, self.poll)

    def current_tab(self):
        return TABS[self.notebook.index(self.notebook.select())]

    def on_tab_changed(self, event=None):
        key, title, module, file_kind, fields = self.current_tab()
        self.file_label.set(FILES[file_kind]["label"])
        self.path_entry.configure(textvariable=self.paths[file_kind])
        self.hint.set(getattr(module, "HINT", DEFAULT_HINT))

    def check_updates(self):
        try:
            updater.run(lambda text: self.events.put(("status", text)))
        except Exception:
            pass
        self.events.put(("ready", "Готов к работе"))

    def browse(self):
        key, title, module, file_kind, fields = self.current_tab()
        spec = FILES[file_kind]
        chosen = filedialog.askopenfilename(title=spec["title"], filetypes=spec["types"])
        if chosen:
            self.paths[file_kind].set(chosen)

    def read_values(self, key, fields):
        values = []
        for field in fields:
            value = variable_value(self.vars[(key, field.name)])
            if field.kind == "flag":
                values.append(bool(value))
                continue
            if not value:
                if field.kind == "optional":
                    values.append("")
                    continue
                raise ValueError(f"Заполните поле: {field.label}")
            if field.kind == "int":
                try:
                    values.append(int(value))
                except ValueError:
                    raise ValueError(f"Поле «{field.label}» должно быть целым числом")
            else:
                values.append(value)
        return values

    def start(self):
        key, title, module, file_kind, fields = self.current_tab()
        spec = FILES[file_kind]
        path = self.paths[file_kind].get().strip()
        if not path or not Path(path).is_file():
            messagebox.showerror("Ошибка", f"{spec['label']}: файл не найден. Выберите его кнопкой «Обзор...»")
            return
        try:
            values = self.read_values(key, fields)
        except ValueError as error:
            messagebox.showerror("Ошибка", str(error))
            return

        self.settings[spec["setting"]] = path
        self.settings[key] = {field.name: variable_value(self.vars[(key, field.name)]) for field in fields}
        save_settings(self.settings)

        self.control = Control(lambda text: self.events.put(("status", text)), self.ask)
        self.start_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.status.set(getattr(module, "START_TEXT", "Загружаю Excel..."))
        self.root.update_idletasks()
        if getattr(module, "SCREEN_AUTOMATION", True):
            self.root.iconify()
        threading.Thread(target=self.work, args=(self.control, module, path, values), daemon=True).start()

    def stop(self):
        if self.control:
            self.control.stop()

    def ask(self, text):
        answer = queue.Queue(maxsize=1)
        self.events.put(("ask", (text, answer)))
        return answer.get()

    def work(self, control, module, path, values):
        try:
            with control:
                result = module.run(control, path, *values)
            if result:
                self.events.put(("report", result))
            else:
                self.events.put(("done", "Готово"))
        except Stopped:
            self.events.put(("done", "Остановлено"))
        except (NotFound, JobError) as error:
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
                if kind == "ask":
                    question, answer = text
                    answer.put(messagebox.askyesno("Подтверждение", question, parent=self.root))
                    continue
                self.status.set(text.splitlines()[0] if text else "")
                if kind in ("done", "error", "report"):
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
        elif kind == "report":
            messagebox.showinfo("Готово", text)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
