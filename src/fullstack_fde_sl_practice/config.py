"""Settings: the YAML policy file plus a few environment variables."""

import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[2]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VicePresident(_Strict):
    id: str


class ApprovalPolicy(_Strict):
    specialist_threshold: Decimal = Field(ge=0, le=100)
    manager_threshold: Decimal = Field(ge=0, le=100)
    net_total_threshold: Decimal = Field(gt=0)
    regional_managers: dict[str, str]
    vp: VicePresident
    backups: dict[str, str] = {}

    @model_validator(mode="after")
    def _thresholds_in_order(self):
        if self.specialist_threshold >= self.manager_threshold:
            raise ValueError("specialist_threshold must be below manager_threshold")
        return self


class ReviewPolicy(_Strict):
    min_extraction_confidence: float = Field(ge=0, le=1)
    stock_max_age_hours: float = Field(gt=0)
    export_max_age_hours: float = Field(gt=0)


class DuplicatePolicy(_Strict):
    window_hours: float = Field(gt=0)


class StockApiConfig(_Strict):
    base_url: str
    timeout_seconds: float = Field(gt=0)
    max_attempts: int = Field(ge=1)
    backoff_seconds: float = Field(ge=0)
    max_backoff_seconds: float = Field(ge=0)
    cooldown_seconds: float = Field(ge=0)


class ClockConfig(_Strict):
    timezone: str
    fixed_now: AwareDatetime | None = None

    def now(self) -> datetime:
        """Business time: used for price validity, data age and out-of-office checks."""
        zone = ZoneInfo(self.timezone)
        return self.fixed_now.astimezone(zone) if self.fixed_now else datetime.now(zone)


class PolicyConfig(_Strict):
    approval: ApprovalPolicy
    review: ReviewPolicy
    duplicates: DuplicatePolicy
    stock_api: StockApiConfig
    clock: ClockConfig


def load_policy(path: Path) -> PolicyConfig:
    return PolicyConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Settings:
    policy: PolicyConfig
    reporting_db: Path = ROOT / "data" / "reporting_db"
    db_path: Path = ROOT / "var" / "quotes.db"
    auth_secret: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        policy_path = os.getenv("POLICY_PATH") or ROOT / "config" / "approval_policy.yaml"
        policy = load_policy(Path(policy_path))
        if url := os.getenv("STOCK_API_URL"):
            stock_api = policy.stock_api.model_copy(update={"base_url": url})
            policy = policy.model_copy(update={"stock_api": stock_api})
        return cls(
            policy=policy,
            db_path=Path(os.getenv("DB_PATH") or cls.db_path),
            auth_secret=os.getenv("AUTH_SECRET", ""),
        )
