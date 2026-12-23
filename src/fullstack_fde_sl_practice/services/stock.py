"""Step 4: read stock from an API that sometimes fails."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from pydantic import AwareDatetime, BaseModel

from ..config import StockApiConfig

log = logging.getLogger(__name__)
MAX_PARTS_PER_REQUEST = 50


class StockReading(BaseModel):
    part_number: str
    warehouses: dict[str, int]
    as_of: AwareDatetime


class _StockResponse(BaseModel):
    items: list[StockReading]
    not_found: list[str]


@dataclass
class StockCheck:
    readings: dict[str, StockReading] = field(default_factory=dict)
    not_found: set[str] = field(default_factory=set)
    available: bool = True  # False when the API could not be read, even after retries


class StockUnavailable(Exception):
    pass


class StockService:
    def __init__(
        self,
        config: StockApiConfig,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.config = config
        self.transport = transport
        self.sleep = sleep
        self._cooldown_until = 0.0  # in time.monotonic() seconds

    def check(self, part_numbers: list[str]) -> StockCheck:
        """Never raises for an API problem: the caller flags the quote for the specialist."""
        parts = list(dict.fromkeys(part_numbers))
        result = StockCheck()
        with httpx.Client(
            base_url=self.config.base_url,
            timeout=self.config.timeout_seconds,
            transport=self.transport,
        ) as client:
            for i in range(0, len(parts), MAX_PARTS_PER_REQUEST):
                try:
                    response = self._fetch(client, parts[i : i + MAX_PARTS_PER_REQUEST])
                except StockUnavailable as e:
                    log.warning("stock check failed: %s", e)
                    return StockCheck(available=False)
                result.readings |= {item.part_number: item for item in response.items}
                result.not_found |= set(response.not_found)
        return result

    def _fetch(self, client: httpx.Client, parts: list[str]) -> _StockResponse:
        cooling_down = time.monotonic() < self._cooldown_until
        attempts = 1 if cooling_down else self.config.max_attempts
        problem = ""
        for attempt in range(1, attempts + 1):
            retry_after = 0.0
            try:
                response = client.get("/v1/stock", params={"part_numbers": ",".join(parts)})
                if response.status_code == 200:
                    result = _StockResponse.model_validate_json(response.content)
                    self._cooldown_until = 0.0
                    return result
                problem = f"HTTP {response.status_code}"
                if response.status_code < 500:
                    raise StockUnavailable(problem)  # our request is wrong; retrying cannot help
                retry_after = _retry_after(response)
            except (httpx.TransportError, ValueError) as e:  # ValueError: malformed body
                problem = type(e).__name__
            if attempt < attempts:
                backoff = self.config.backoff_seconds * 2 ** (attempt - 1)
                self.sleep(min(max(backoff, retry_after), self.config.max_backoff_seconds))
        if not cooling_down:
            self._cooldown_until = time.monotonic() + self.config.cooldown_seconds
        raise StockUnavailable(f"{problem} after {attempts} attempt(s)")


def _retry_after(response: httpx.Response) -> float:
    try:
        return float(response.json()["retry_after_seconds"])
    except (ValueError, KeyError, TypeError):
        return 0.0
