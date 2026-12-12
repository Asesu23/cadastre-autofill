from __future__ import annotations

import csv
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

from .db import AccessStore, DatabaseError, lock_file_for, make_backup, open_access
from .models import FIXABLE_STATUSES, ResultRow
from .providers.base import AddressProvider
from .report import STATUS_ORDER, build_report
from .service import SyncOptions, SyncOutcome, SyncService, mark_applied

log = logging.getLogger("fias_sync")


class WorkflowError(RuntimeError):
    pass


@dataclass
class Session:
    project: Path
    backup: Path
    stamp: str
    driver: str | None = None


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def start_session(project: Path, driver: str | None = None) -> Session:
    project = project.resolve()
    if not project.is_file():
        raise WorkflowError(f"Файл не найден: {project}")
    lock = lock_file_for(project)
    if lock:
        log.warning(
            "Рядом с проектом найден файл блокировки %s: возможно, проект открыт в MapInfo.",
            lock.name,
        )
    try:
        backup = make_backup(project)
    except (OSError, DatabaseError) as exc:
        raise WorkflowError(f"Резервная копия не создана, работа остановлена: {exc}") from exc
    log.info("Резервная копия: %s", backup.name)
    return Session(
        project=project,
        backup=backup,
        stamp=datetime.now().strftime("%Y%m%d_%H%M%S"),
        driver=driver,
    )


def check(
    session: Session,
    providers: Sequence[AddressProvider],
    options: SyncOptions,
    cancelled: Callable[[], bool] | None = None,
) -> SyncOutcome:
    store = AccessStore(lambda: open_access(session.project, session.driver, readonly=True))
    log.info("Читаю проект: %s", session.project.name)
    return SyncService(store, providers, options, cancelled).run()


def write_changes_log(outcome: SyncOutcome, path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["Locations.ID", "Поле", "Было", "Стало"])
        for update in outcome.updates:
            for column, value in update.new.items():
                writer.writerow(
                    [update.location_id, column, update.old.get(column, ""), value]
                )


def write(session: Session, outcome: SyncOutcome, force: bool = False) -> int:
    if not outcome.updates:
        return 0
    lock = lock_file_for(session.project)
    if lock and not force:
        raise WorkflowError(
            f"Найден файл блокировки {lock.name}: закройте проект в MapInfo и повторите."
        )
    changes_log = session.project.with_name(f"fias_changes_{session.stamp}.csv")
    write_changes_log(outcome, changes_log)
    log.info("Журнал изменений: %s", changes_log.name)
    store = AccessStore(lambda: open_access(session.project, session.driver, readonly=False))
    try:
        written = store.apply(outcome.updates)
    except Exception as exc:
        mark_applied(outcome.rows, outcome.updates, ok=False)
        raise WorkflowError(f"Запись в базу не выполнена, изменения откатены: {exc}") from exc
    mark_applied(outcome.rows, outcome.updates, ok=True)
    log.info("Записано адресов: %s", written)
    return written


def save_report(session: Session, outcome: SyncOutcome, path: Path | None = None) -> Path:
    target = unique_path(path or session.project.with_name(f"fias_report_{session.stamp}.xlsx"))
    try:
        build_report(outcome.rows, outcome.houses, target, session.project.name)
    except PermissionError:
        target = unique_path(target.with_name(f"{target.stem}_new.xlsx"))
        build_report(outcome.rows, outcome.houses, target, session.project.name)
    return target


def fixable_count(rows: list[ResultRow]) -> int:
    return sum(1 for row in rows if row.status in FIXABLE_STATUSES)


def summary_lines(rows: list[ResultRow]) -> list[str]:
    counts = Counter(row.status for row in rows)
    return [f"{status}: {counts[status]}" for status in STATUS_ORDER if counts.get(status)]
