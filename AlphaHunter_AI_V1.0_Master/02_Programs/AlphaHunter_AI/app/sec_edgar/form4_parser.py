from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from lxml import etree


@dataclass
class OwnershipTransaction:
    issuer_cik: str | None
    issuer_ticker: str | None
    owner_name: str | None
    owner_role: str | None
    transaction_date: str | None
    security_title: str | None
    transaction_code: str | None
    acquired_disposed: str | None
    shares: float | None
    price: float | None
    value: float | None
    direct_or_indirect: str | None
    is_derivative: bool


def _text(node, xpath: str) -> str | None:
    value = node.xpath(f"string({xpath})")
    value = value.strip() if isinstance(value, str) else ""
    return value or None


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(Decimal(value.replace(",", "")))
    except (InvalidOperation, ValueError):
        return None


def parse_form4_xml(content: bytes) -> list[OwnershipTransaction]:
    root = etree.fromstring(content)
    issuer_cik = _text(root, "./issuer/issuerCik")
    issuer_ticker = _text(root, "./issuer/issuerTradingSymbol")
    owner_name = _text(root, "./reportingOwner/reportingOwnerId/rptOwnerName")

    relationship = root.xpath("./reportingOwner/reportingOwnerRelationship")
    owner_role = None
    if relationship:
        rel = relationship[0]
        roles = []
        if _text(rel, "./isDirector") == "1":
            roles.append("Director")
        if _text(rel, "./isOfficer") == "1":
            officer_title = _text(rel, "./officerTitle")
            roles.append(officer_title or "Officer")
        if _text(rel, "./isTenPercentOwner") == "1":
            roles.append("10% Owner")
        if _text(rel, "./isOther") == "1":
            roles.append(_text(rel, "./otherText") or "Other")
        owner_role = ", ".join(roles) or None

    result: list[OwnershipTransaction] = []

    for node in root.xpath("./nonDerivativeTable/nonDerivativeTransaction"):
        shares = _number(_text(node, "./transactionAmounts/transactionShares/value"))
        price = _number(_text(node, "./transactionAmounts/transactionPricePerShare/value"))
        result.append(OwnershipTransaction(
            issuer_cik=issuer_cik,
            issuer_ticker=issuer_ticker,
            owner_name=owner_name,
            owner_role=owner_role,
            transaction_date=_text(node, "./transactionDate/value"),
            security_title=_text(node, "./securityTitle/value"),
            transaction_code=_text(node, "./transactionCoding/transactionCode"),
            acquired_disposed=_text(node, "./transactionAmounts/transactionAcquiredDisposedCode/value"),
            shares=shares,
            price=price,
            value=(shares * price) if shares is not None and price is not None else None,
            direct_or_indirect=_text(node, "./ownershipNature/directOrIndirectOwnership/value"),
            is_derivative=False,
        ))

    for node in root.xpath("./derivativeTable/derivativeTransaction"):
        shares = _number(_text(node, "./transactionAmounts/transactionShares/value"))
        price = _number(_text(node, "./transactionAmounts/transactionPricePerShare/value"))
        result.append(OwnershipTransaction(
            issuer_cik=issuer_cik,
            issuer_ticker=issuer_ticker,
            owner_name=owner_name,
            owner_role=owner_role,
            transaction_date=_text(node, "./transactionDate/value"),
            security_title=_text(node, "./securityTitle/value"),
            transaction_code=_text(node, "./transactionCoding/transactionCode"),
            acquired_disposed=_text(node, "./transactionAmounts/transactionAcquiredDisposedCode/value"),
            shares=shares,
            price=price,
            value=(shares * price) if shares is not None and price is not None else None,
            direct_or_indirect=_text(node, "./ownershipNature/directOrIndirectOwnership/value"),
            is_derivative=True,
        ))

    return result
