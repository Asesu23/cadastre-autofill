import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

from version import VERSION

REPO = "Asesu23/cadastre-autofill"
ASSET = "CadastreHelper.exe"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
HEADERS = {
    "User-Agent": "cadastre-autofill-updater",
    "Accept": "application/vnd.github+json",
}


def can_update():
    return getattr(sys, "frozen", False) and VERSION != "dev"


def parse(tag):
    return tuple(int(part) for part in tag.lstrip("vV").split("."))


def sibling(suffix):
    current = Path(sys.executable)
    return current.with_name(current.name + suffix)


def cleanup():
    try:
        sibling(".old").unlink()
    except OSError:
        pass


def latest():
    request = urllib.request.Request(API, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=8) as response:
        data = json.load(response)
    if parse(data["tag_name"]) <= parse(VERSION):
        return None
    for asset in data["assets"]:
        if asset["name"] == ASSET:
            return data["tag_name"], asset["browser_download_url"], asset["size"]
    return None


def download(url, size):
    target = sibling(".new")
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=30) as response, open(target, "wb") as file:
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            file.write(chunk)
    if target.stat().st_size != size:
        target.unlink()
        raise OSError("Downloaded file size does not match")
    return target


def install(new):
    current = Path(sys.executable)
    old = sibling(".old")
    current.rename(old)
    try:
        new.rename(current)
    except OSError:
        old.rename(current)
        raise
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([str(current)], env=env, cwd=str(current.parent), close_fds=True)
    os._exit(0)


def run(report):
    if not can_update():
        return
    cleanup()
    report("Проверяю обновления...")
    info = latest()
    if not info:
        return
    tag, url, size = info
    report(f"Скачиваю обновление {tag}...")
    new = download(url, size)
    report("Устанавливаю и перезапускаюсь...")
    install(new)
