from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .db import DatabaseError
from .models import STATUS_DIFF, STATUS_EMPTY
from .providers.base import AddressProvider
from .providers.dadata import DadataProvider
from .providers.fias import FiasProvider
from .providers.http import HttpClient, enable_system_certificates
from .service import SyncCancelled, SyncOptions
from . import workflow

log = logging.getLogger("fias_sync")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fias_sync",
        description="Сверка и обновление кодов ФИАС и индексов помещений в проекте МИ-Сервис (.mdb).",
    )
    parser.add_argument("project", nargs="?", help="путь к .mdb проекта (если не указан, откроется окно выбора файла)")
    parser.add_argument("--fix", action="store_true", help="записать изменения в базу без вопросов")
    parser.add_argument("--no-prompt", action="store_true", help="не задавать вопрос о записи, только отчет")
    parser.add_argument("--force", action="store_true", help="писать в базу, даже если рядом найден файл блокировки .ldb")
    parser.add_argument("--report", help="путь к .xlsx отчету (по умолчанию рядом с проектом)")
    parser.add_argument(
        "--provider",
        choices=("auto", "fias", "dadata"),
        default="auto",
        help="источник данных: auto (ФИАС, затем DaData при наличии ключа), fias или dadata",
    )
    parser.add_argument(
        "--address-type",
        choices=("auto", "1", "2"),
        default="auto",
        help="иерархия ФИАС: 2 муниципальная, 1 административная, auto пробует обе",
    )
    parser.add_argument("--dadata-key", default=os.environ.get("DADATA_API_KEY"), help="API-ключ DaData (или переменная DADATA_API_KEY)")
    parser.add_argument("--fias-token", default=os.environ.get("FIAS_MASTER_TOKEN"), help="токен ФИАС вручную, если автоматическое получение не работает")
    parser.add_argument("--no-index", action="store_true", help="не обновлять почтовый индекс")
    parser.add_argument("--update-oktmo", action="store_true", help="обновлять также ОКТМО")
    parser.add_argument("--limit", type=int, help="обработать только первые N помещений")
    parser.add_argument("--timeout", type=float, default=30.0, help="таймаут запроса, секунды")
    parser.add_argument("--delay", type=float, default=0.3, help="пауза между запросами, секунды")
    parser.add_argument("--ca-bundle", help="файл с корневыми сертификатами для проверки SSL")
    parser.add_argument("--driver", help="имя ODBC-драйвера Access")
    parser.add_argument("--debug-http", action="store_true", help="сохранять сырые ответы API в fias_http_debug.log")
    parser.add_argument("--verbose", action="store_true", help="подробный лог")
    return parser


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def pick_project_file() -> Path | None:
    try:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askopenfilename(
            title="Выберите проект МИ-Сервис",
            filetypes=[("Проект МИ-Сервис", "*.mdb"), ("Все файлы", "*.*")],
        )
        root.destroy()
    except Exception as exc:
        log.error("Окно выбора файла недоступно: %s", exc)
        return None
    return Path(chosen) if chosen else None


def build_providers(args: argparse.Namespace, http: HttpClient) -> list[AddressProvider]:
    providers: list[AddressProvider] = []
    if args.provider in ("auto", "fias"):
        types = (2, 1) if args.address_type == "auto" else (int(args.address_type),)
        for address_type in types:
            providers.append(
                FiasProvider(http, address_type=address_type, token=args.fias_token)
            )
    if args.provider == "dadata" or (args.provider == "auto" and args.dadata_key):
        if not args.dadata_key:
            raise SystemExit("Для --provider dadata нужен --dadata-key или DADATA_API_KEY")
        providers.append(DadataProvider(http, args.dadata_key))
    return providers


def confirm_write(count: int) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        answer = input(f"Записать изменения для {count} адресов в базу? [y/N]: ")
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes", "д", "да")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    enable_system_certificates()

    project = Path(args.project) if args.project else pick_project_file()
    if project is None:
        log.error("Файл проекта не выбран.")
        return 2

    try:
        session = workflow.start_session(project, args.driver)
        debug_log = session.project.with_name("fias_http_debug.log") if args.debug_http else None
        http = HttpClient(
            timeout=args.timeout,
            delay=args.delay,
            ca_bundle=args.ca_bundle,
            debug_log=debug_log,
        )
        options = SyncOptions(
            update_index=not args.no_index,
            update_oktmo=args.update_oktmo,
            limit=args.limit,
        )
        outcome = workflow.check(session, build_providers(args, http), options)
    except (workflow.WorkflowError, DatabaseError) as exc:
        log.error("%s", exc)
        return 1
    except SyncCancelled:
        log.error("Прервано.")
        return 2
    except KeyboardInterrupt:
        log.error("Прервано пользователем.")
        return 2

    rows, updates = outcome.rows, outcome.updates
    log.info(
        "К исправлению: %s помещений (%s не совпадают, %s пустые), адресов для записи: %s",
        workflow.fixable_count(rows),
        sum(1 for r in rows if r.status == STATUS_DIFF),
        sum(1 for r in rows if r.status == STATUS_EMPTY),
        len(updates),
    )

    wants_write = bool(updates) and (
        args.fix or (not args.no_prompt and confirm_write(len(updates)))
    )
    exit_code = 0
    if wants_write:
        try:
            workflow.write(session, outcome, force=args.force)
        except workflow.WorkflowError as exc:
            log.error("%s", exc)
            exit_code = 1
    elif updates:
        log.info("Изменения в базу не записывались (запустите с --fix или ответьте y).")

    report_path = workflow.save_report(
        session, outcome, Path(args.report) if args.report else None
    )
    log.info("Отчет: %s", report_path)
    log.info("Итог по %s помещениям:", len(rows))
    for line in workflow.summary_lines(rows):
        log.info("  %s", line)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
