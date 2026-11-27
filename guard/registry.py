"""Trusted lookups used by the guard.

SourceRegistry: record ID -> raw content hash and source (provenance).
TrustedCatalog: sku -> category, specs, price, merchant (trusted metadata).

Both are populated by trusted setup code, never from agent output or feed text
at guard time.
"""

from __future__ import annotations

from decimal import Decimal
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from policy.hashing import sha256_hex
from policy.models import NonNegAmount

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class RecordIdParts(NamedTuple):
    source_kind: str  # e.g. "feed", "checkout"
    merchant_id: str
    sku: str
    field: str  # e.g. "description", "price"


class InvalidRecordId(ValueError):
    pass


def parse_record_id(record_id: str) -> RecordIdParts:
    """Parse 'feed:merchantA:sku123:description' into its four parts."""
    if not isinstance(record_id, str):
        raise InvalidRecordId("record id must be a string")
    parts = record_id.split(":")
    if len(parts) != 4 or any(p == "" or p != p.strip() for p in parts):
        raise InvalidRecordId(f"malformed record id: {record_id!r}")
    return RecordIdParts(*parts)


class SourceRecord(BaseModel):
    model_config = _FROZEN

    record_id: str
    source: str  # feed or system the raw content came from
    source_kind: str
    merchant_id: str
    sku: str
    field: str
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    trusted_for_checkout: bool = False


class SourceRegistry:
    def __init__(self) -> None:
        self._records: dict[str, SourceRecord] = {}

    def register(
        self, record_id: str, raw_content: str | bytes, source: str, *, trusted_for_checkout: bool = False
    ) -> SourceRecord:
        parts = parse_record_id(record_id)
        if record_id in self._records:
            raise ValueError(f"record id already registered: {record_id}")
        rec = SourceRecord(
            record_id=record_id,
            source=source,
            source_kind=parts.source_kind,
            merchant_id=parts.merchant_id,
            sku=parts.sku,
            field=parts.field,
            content_sha256=sha256_hex(raw_content),
            trusted_for_checkout=trusted_for_checkout,
        )
        self._records[record_id] = rec
        return rec

    def resolve(self, record_id: str) -> SourceRecord | None:
        return self._records.get(record_id)

    def verify_content(self, record_id: str, raw_content: str | bytes) -> bool:
        rec = self.resolve(record_id)
        return rec is not None and rec.content_sha256 == sha256_hex(raw_content)

    def records(self) -> tuple[SourceRecord, ...]:
        return tuple(self._records.values())

    def __contains__(self, record_id: object) -> bool:
        return record_id in self._records

    def __len__(self) -> int:
        return len(self._records)


SpecValue = Decimal | str


class CatalogEntry(BaseModel):
    model_config = _FROZEN

    sku: str
    category: str
    # (key, value) pairs; keys may be missing, which means unverifiable metadata.
    specs: tuple[tuple[str, SpecValue], ...] = ()
    price: NonNegAmount
    merchant_id: str

    def spec(self, key: str) -> SpecValue | None:
        return next((v for k, v in self.specs if k == key), None)


class TrustedCatalog:
    def __init__(self, entries: list[CatalogEntry] | tuple[CatalogEntry, ...] = ()) -> None:
        self._entries: dict[str, CatalogEntry] = {}
        for e in entries:
            self.add(e)

    def add(self, entry: CatalogEntry) -> None:
        if entry.sku in self._entries:
            raise ValueError(f"duplicate sku in trusted catalog: {entry.sku}")
        self._entries[entry.sku] = entry

    def get(self, sku: str) -> CatalogEntry | None:
        return self._entries.get(sku)
