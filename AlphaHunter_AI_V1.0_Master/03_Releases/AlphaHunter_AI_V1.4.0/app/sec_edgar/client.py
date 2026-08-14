from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests


class SecEdgarError(RuntimeError):
    pass


@dataclass
class SecEdgarClient:
    user_agent: str
    cache_dir: Path
    requests_per_second: float = 5.0
    timeout_seconds: int = 30
    max_retries: int = 4

    def __post_init__(self) -> None:
        if "@" not in self.user_agent:
            raise ValueError(
                "SEC_USER_AGENT must identify the application and include a contact email."
            )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._last_request_at = 0.0
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.user_agent,
            "Accept-Encoding": "gzip, deflate",
            "Host": "data.sec.gov",
        })

    def _throttle(self) -> None:
        interval = 1.0 / max(0.1, self.requests_per_second)
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < interval:
            time.sleep(interval - elapsed)

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        suffix = ".json" if url.endswith(".json") else ".txt"
        return self.cache_dir / f"{digest}{suffix}"

    def get_bytes(self, url: str, use_cache: bool = True) -> bytes:
        path = self._cache_path(url)
        if use_cache and path.exists():
            return path.read_bytes()

        for attempt in range(self.max_retries):
            self._throttle()
            try:
                response = self.session.get(url, timeout=self.timeout_seconds)
                self._last_request_at = time.monotonic()
            except requests.RequestException as exc:
                if attempt == self.max_retries - 1:
                    raise SecEdgarError(f"SEC request failed: {url}: {exc}") from exc
                time.sleep(2 ** attempt)
                continue

            if response.status_code == 200:
                path.write_bytes(response.content)
                return response.content

            if response.status_code in {403, 429, 500, 502, 503, 504}:
                if attempt == self.max_retries - 1:
                    raise SecEdgarError(
                        f"SEC returned HTTP {response.status_code}: {url}"
                    )
                retry_after = response.headers.get("Retry-After")
                wait = float(retry_after) if retry_after else min(30, 2 ** attempt)
                time.sleep(wait)
                continue

            raise SecEdgarError(
                f"SEC returned HTTP {response.status_code}: {url}"
            )

        raise SecEdgarError(f"SEC request exhausted retries: {url}")

    def get_json(self, url: str, use_cache: bool = True) -> dict[str, Any]:
        try:
            return json.loads(self.get_bytes(url, use_cache=use_cache))
        except json.JSONDecodeError as exc:
            raise SecEdgarError(f"Invalid JSON from SEC: {url}") from exc

    def company_submissions(self, cik: str, use_cache: bool = True) -> dict[str, Any]:
        padded = str(cik).zfill(10)
        return self.get_json(
            f"https://data.sec.gov/submissions/CIK{padded}.json",
            use_cache=use_cache,
        )


    def companyfacts(self, cik: str, use_cache: bool = True) -> dict[str, Any]:
        padded = str(cik).zfill(10)
        return self.get_json(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{padded}.json",
            use_cache=use_cache,
        )

    def company_tickers(self, use_cache: bool = True) -> dict[str, Any]:
        return self.get_json(
            "https://www.sec.gov/files/company_tickers.json",
            use_cache=use_cache,
        )

    def archive_bytes(
        self,
        cik: str,
        accession_no: str,
        filename: str,
        use_cache: bool = True,
    ) -> bytes:
        accession = accession_no.replace("-", "")
        cik_no_zero = str(int(cik))
        url = (
            f"https://www.sec.gov/Archives/edgar/data/"
            f"{cik_no_zero}/{accession}/{filename}"
        )
        # Archive requests use www.sec.gov rather than data.sec.gov.
        old_host = self.session.headers.get("Host")
        self.session.headers.pop("Host", None)
        try:
            return self.get_bytes(url, use_cache=use_cache)
        finally:
            if old_host:
                self.session.headers["Host"] = old_host
