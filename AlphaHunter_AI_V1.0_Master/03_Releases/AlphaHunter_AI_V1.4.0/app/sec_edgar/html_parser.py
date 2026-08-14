from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup


@dataclass
class ParsedFilingText:
    title: str
    plain_text: str
    detected_items: list[str]


ITEM_PATTERN = re.compile(
    r"\bItem\s+([1-9]\.\d{2})\b",
    flags=re.IGNORECASE,
)


def parse_filing_html(content: bytes) -> ParsedFilingText:
    soup = BeautifulSoup(content, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = soup.get_text("\n", strip=True)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    items = []
    for match in ITEM_PATTERN.finditer(text):
        item = match.group(1)
        if item not in items:
            items.append(item)

    return ParsedFilingText(
        title=title,
        plain_text=text,
        detected_items=items,
    )


def split_8k_items(text: str) -> dict[str, str]:
    matches = list(ITEM_PATTERN.finditer(text))
    if not matches:
        return {}

    result: dict[str, str] = {}
    for i, match in enumerate(matches):
        item = match.group(1)
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        section = text[start:end].strip()
        if item not in result or len(section) > len(result[item]):
            result[item] = section
    return result
