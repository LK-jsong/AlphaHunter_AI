from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class FilingRecord:
    cik: str
    accession_no: str
    filing_date: str
    report_date: str | None
    acceptance_datetime: str | None
    form: str
    primary_document: str
    primary_doc_description: str | None
    items: str | None
    file_number: str | None

    @property
    def available_time(self) -> str:
        if self.acceptance_datetime and len(self.acceptance_datetime) == 14:
            value = self.acceptance_datetime
            return (
                f"{value[0:4]}-{value[4:6]}-{value[6:8]}"
                f"T{value[8:10]}:{value[10:12]}:{value[12:14]}"
            )
        return f"{self.filing_date}T00:00:00"


def _get(values: dict[str, list], key: str, index: int):
    items = values.get(key, [])
    return items[index] if index < len(items) else None


def parse_recent_filings(
    submissions: dict[str, Any],
    allowed_forms: set[str] | None = None,
) -> list[FilingRecord]:
    cik = str(submissions.get("cik", "")).zfill(10)
    recent = submissions.get("filings", {}).get("recent", {})
    accession_numbers = recent.get("accessionNumber", [])
    result: list[FilingRecord] = []

    for i, accession in enumerate(accession_numbers):
        form = _get(recent, "form", i)
        if allowed_forms and form not in allowed_forms:
            continue
        primary_document = _get(recent, "primaryDocument", i)
        if not accession or not form or not primary_document:
            continue
        result.append(FilingRecord(
            cik=cik,
            accession_no=accession,
            filing_date=_get(recent, "filingDate", i),
            report_date=_get(recent, "reportDate", i),
            acceptance_datetime=_get(recent, "acceptanceDateTime", i),
            form=form,
            primary_document=primary_document,
            primary_doc_description=_get(recent, "primaryDocDescription", i),
            items=_get(recent, "items", i),
            file_number=_get(recent, "fileNumber", i),
        ))
    return result
