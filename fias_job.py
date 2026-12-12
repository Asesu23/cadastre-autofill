import logging
from pathlib import Path

from engine import JobError, Stopped
from fias_sync import workflow
from fias_sync.db import DatabaseError
from fias_sync.providers.dadata import DadataProvider
from fias_sync.providers.fias import FiasProvider
from fias_sync.providers.http import HttpClient, enable_system_certificates
from fias_sync.service import SyncCancelled, SyncOptions

SCREEN_AUTOMATION = False
START_TEXT = "Запускаю проверку..."
HINT = (
    "1. Закройте проект в MapInfo и выберите файл .mdb проекта.\n"
    "2. Нажмите «Запустить»: программа создаст резервную копию и отчёт .xlsx рядом с проектом.\n"
    "3. Если найдутся расхождения, перед записью в базу будет вопрос.\n"
    "Ctrl + 2 остановить."
)


class ReportHandler(logging.Handler):
    def __init__(self, report):
        super().__init__(logging.INFO)
        self.report = report

    def emit(self, record):
        self.report(record.getMessage())


def build_providers(dadata_key):
    http = HttpClient()
    providers = [FiasProvider(http, address_type=2), FiasProvider(http, address_type=1)]
    if dadata_key:
        providers.append(DadataProvider(http, dadata_key))
    return providers


def confirmation_text(outcome, session):
    lines = workflow.summary_lines(outcome.rows)
    return (
        "Результат сверки:\n"
        + "\n".join(lines)
        + f"\n\nАдресов для записи в базу: {len(outcome.updates)}.\n"
        + f"Резервная копия: {session.backup.name}\n\n"
        + "Записать изменения в проект?"
    )


def run(control, path, update_index, update_oktmo, dadata_key):
    enable_system_certificates()
    logger = logging.getLogger("fias_sync")
    handler = ReportHandler(control.report)
    logger.addHandler(handler)
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        session = workflow.start_session(Path(path))
        outcome = workflow.check(
            session,
            build_providers(dadata_key),
            SyncOptions(update_index=update_index, update_oktmo=update_oktmo),
            cancelled=control.stopped,
        )
        written = 0
        if outcome.updates and control.confirm(confirmation_text(outcome, session)):
            written = workflow.write(session, outcome)
        report_path = workflow.save_report(session, outcome)
    except SyncCancelled:
        raise Stopped()
    except (workflow.WorkflowError, DatabaseError) as error:
        raise JobError(str(error))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)

    lines = ["Готово."] + workflow.summary_lines(outcome.rows)
    if written:
        lines.append(f"Записано адресов в проект: {written}")
    elif outcome.updates:
        lines.append("Изменения в проект не записывались")
    lines.append(f"Отчёт: {report_path.name}")
    lines.append(f"Резервная копия: {session.backup.name}")
    return "\n".join(lines)
