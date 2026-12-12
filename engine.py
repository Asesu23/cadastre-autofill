import threading
import time

import keyboard


class Stopped(Exception):
    pass


class NotFound(Exception):
    pass


class JobError(Exception):
    pass


class Control:
    def __init__(self, report, ask=None):
        self.report = report
        self.ask = ask
        self.stop_event = threading.Event()
        self.run_event = threading.Event()
        self.run_event.set()
        self.removers = []

    def __enter__(self):
        self.removers.append(keyboard.add_hotkey('Ctrl + 2', self.stop))
        self.removers.append(keyboard.add_hotkey('Ctrl + 9', self.pause))
        self.removers.append(keyboard.add_hotkey('Ctrl + 0', self.resume))
        return self

    def __exit__(self, exc_type, exc, traceback):
        for remove in self.removers:
            keyboard.remove_hotkey(remove)
        self.removers = []
        return False

    def stop(self):
        self.stop_event.set()
        self.run_event.set()

    def pause(self):
        self.run_event.clear()
        self.report("Пауза. Ctrl + 0 чтобы продолжить")

    def resume(self):
        self.run_event.set()
        self.report("Продолжаю")

    def check(self):
        self.run_event.wait()
        if self.stop_event.is_set():
            raise Stopped()

    def stopped(self):
        self.run_event.wait()
        return self.stop_event.is_set()

    def confirm(self, text):
        self.check()
        if self.ask is None:
            return False
        answer = self.ask(text)
        self.check()
        return answer

    def sleep(self, seconds):
        self.check()
        time.sleep(seconds)

    def wait_for_start(self):
        started = threading.Event()
        remove = keyboard.add_hotkey('Ctrl + 1', started.set)
        self.report("Откройте нужную программу и нажмите Ctrl + 1")
        try:
            while not started.wait(0.1):
                if self.stop_event.is_set():
                    raise Stopped()
        finally:
            keyboard.remove_hotkey(remove)
        self.report("Работаю")
