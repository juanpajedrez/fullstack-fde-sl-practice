"""Read-only access to the nightly reporting database export."""

import csv
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class Product:
    part_number: str
    unit: str
    list_price: Decimal
    status: str
    replaced_by: str | None


@dataclass(frozen=True)
class ContractPrice:
    price: Decimal
    valid_from: date
    valid_to: date


@dataclass(frozen=True)
class Approver:
    approver_id: str
    name: str
    role: str
    region: str
    backup_id: str | None
    out_from: date | None
    out_to: date | None

    def is_out(self, today: date) -> bool:
        return (
            self.out_from is not None
            and self.out_from <= today
            and (self.out_to is None or today <= self.out_to)
        )


def _date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


@dataclass(frozen=True)
class ReferenceData:
    products: dict[str, Product]
    customer_regions: dict[str, str]
    contracts: dict[tuple[str, str], list[ContractPrice]]
    approvers: dict[str, Approver]
    exported_at: datetime

    @classmethod
    def load(cls, folder: Path) -> "ReferenceData":
        def rows(name: str) -> list[dict[str, str]]:
            with (folder / name).open(encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))

        contracts: dict[tuple[str, str], list[ContractPrice]] = {}
        for r in rows("contract_prices.csv"):
            contracts.setdefault((r["customer_id"], r["part_number"]), []).append(
                ContractPrice(
                    Decimal(r["contract_price"]),
                    date.fromisoformat(r["valid_from"]),
                    date.fromisoformat(r["valid_to"]),
                )
            )
        metadata = json.loads((folder / "export_metadata.json").read_text(encoding="utf-8"))
        return cls(
            products={
                r["part_number"]: Product(
                    r["part_number"],
                    r["unit"],
                    Decimal(r["list_price"]),
                    r["status"],
                    r["replaced_by"] or None,
                )
                for r in rows("products.csv")
            },
            customer_regions={r["customer_id"]: r["region"] for r in rows("customers.csv")},
            contracts=contracts,
            approvers={
                r["approver_id"]: Approver(
                    r["approver_id"],
                    r["name"],
                    r["role"],
                    r["region"],
                    r["backup_approver_id"] or None,
                    _date(r["out_of_office_from"]),
                    _date(r["out_of_office_to"]),
                )
                for r in rows("approvers.csv")
            },
            exported_at=datetime.fromisoformat(metadata["exported_at"]),
        )
