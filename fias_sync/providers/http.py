from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .base import ProviderError

log = logging.getLogger("fias_sync.http")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class HttpClient:
    def __init__(
        self,
        timeout: float = 30.0,
        delay: float = 0.3,
        retries: int = 3,
        ca_bundle: str | None = None,
        debug_log: Path | None = None,
    ):
        self.timeout = (min(10.0, timeout), timeout)
        self.delay = delay
        self.debug_log = debug_log
        self._last_call = 0.0
        self.session = requests.Session()
        retry = Retry(
            total=retries,
            connect=retries,
            read=retries,
            status=retries,
            backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=None,
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers["User-Agent"] = USER_AGENT
        if ca_bundle:
            self.session.verify = ca_bundle

    def _throttle(self) -> None:
        wait = self.delay - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def _dump(self, method: str, url: str, kwargs: dict, response) -> None:
        if not self.debug_log:
            return
        try:
            with self.debug_log.open("a", encoding="utf-8") as handle:
                handle.write(f"--- {method} {url}\n")
                for key in ("params", "json"):
                    if key in kwargs:
                        handle.write(f"{key}: {kwargs[key]}\n")
                if response is not None:
                    handle.write(f"status: {response.status_code}\n")
                    handle.write(response.text[:4000] + "\n")
        except OSError:
            pass

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        self._throttle()
        kwargs.setdefault("timeout", self.timeout)
        response = None
        try:
            response = self.session.request(method, url, **kwargs)
        except requests.exceptions.SSLError as exc:
            raise ProviderError(
                "Ошибка проверки SSL-сертификата. Если сайт использует российский "
                "корневой сертификат, установите пакет truststore или передайте "
                f"--ca-bundle: {exc}"
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise ProviderError(f"Таймаут запроса к {url}") from exc
        except requests.exceptions.ConnectionError as exc:
            raise ProviderError(f"Нет соединения с {url}: {exc}") from exc
        except requests.exceptions.RequestException as exc:
            raise ProviderError(f"Ошибка запроса к {url}: {exc}") from exc
        finally:
            self._dump(method, url, kwargs, response)
        return response

    def json(self, method: str, url: str, **kwargs: Any) -> Any:
        response = self.request(method, url, **kwargs)
        if response.status_code >= 400:
            raise ProviderError(
                f"{method} {url}: HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{method} {url}: ответ не является JSON: {response.text[:200]}"
            ) from exc


def enable_system_certificates() -> None:
    try:
        import truststore

        truststore.inject_into_ssl()
        log.debug("Используется системное хранилище сертификатов")
    except ImportError:
        log.debug("truststore не установлен, используется набор сертификатов certifi")
