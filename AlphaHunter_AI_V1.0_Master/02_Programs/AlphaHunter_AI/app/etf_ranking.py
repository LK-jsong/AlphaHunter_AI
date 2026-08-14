from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import math
import re
import sqlite3
import time
from typing import Callable

import numpy as np
import pandas as pd
import requests

from app.config import settings
from app.market_data import MarketDataError, MoomooOpenDProvider, normalize_ohlcv, period_date_range
from app.opend_process import ensure_opend_running


class EtfDataError(RuntimeError):
    pass


ETF_UNIVERSE = (
    {"market": "US", "ticker": "VTI", "provider_symbol": "VTI.US", "name": "Vanguard Total Stock Market ETF", "category": "米国株式・全市場", "currency": "USD", "seed_price": 370, "seed_return": 0.10, "seed_risk": "中", "seed_score": 96},
    {"market": "US", "ticker": "VOO", "provider_symbol": "VOO.US", "name": "Vanguard S&P 500 ETF", "category": "米国株式・大型株", "currency": "USD", "seed_price": 680, "seed_return": 0.105, "seed_risk": "中", "seed_score": 94},
    {"market": "US", "ticker": "VT", "provider_symbol": "VT.US", "name": "Vanguard Total World Stock ETF", "category": "全世界株式", "currency": "USD", "seed_price": 145, "seed_return": 0.085, "seed_risk": "中", "seed_score": 92},
    {"market": "US", "ticker": "SCHD", "provider_symbol": "SCHD.US", "name": "Schwab U.S. Dividend Equity ETF", "category": "米国株式・配当", "currency": "USD", "seed_price": 32, "seed_return": 0.095, "seed_risk": "中", "seed_score": 88},
    {"market": "US", "ticker": "QQQM", "provider_symbol": "QQQM.US", "name": "Invesco NASDAQ 100 ETF", "category": "米国株式・成長", "currency": "USD", "seed_price": 265, "seed_return": 0.15, "seed_risk": "高", "seed_score": 85},
    {"market": "US", "ticker": "VXUS", "provider_symbol": "VXUS.US", "name": "Vanguard Total International Stock ETF", "category": "米国外株式", "currency": "USD", "seed_price": 75, "seed_return": 0.06, "seed_risk": "中", "seed_score": 82},
    {"market": "US", "ticker": "BND", "provider_symbol": "BND.US", "name": "Vanguard Total Bond Market ETF", "category": "米国債券・総合", "currency": "USD", "seed_price": 74, "seed_return": 0.03, "seed_risk": "低", "seed_score": 80},
    {"market": "US", "ticker": "GLDM", "provider_symbol": "GLDM.US", "name": "SPDR Gold MiniShares Trust", "category": "金", "currency": "USD", "seed_price": 85, "seed_return": 0.08, "seed_risk": "中", "seed_score": 76},
    {"market": "JP", "ticker": "1306", "provider_symbol": "1306.TSE", "name": "NEXT FUNDS TOPIX連動型上場投信", "category": "日本株式・全市場", "currency": "JPY", "seed_price": 410, "seed_return": 0.06, "seed_risk": "中", "seed_score": 95},
    {"market": "JP", "ticker": "2558", "provider_symbol": "2558.TSE", "name": "MAXIS 米国株式（S&P500）上場投信", "category": "米国株式・大型株", "currency": "JPY", "seed_price": 3500, "seed_return": 0.105, "seed_risk": "中", "seed_score": 93},
    {"market": "JP", "ticker": "2559", "provider_symbol": "2559.TSE", "name": "MAXIS 全世界株式（オール・カントリー）上場投信", "category": "全世界株式", "currency": "JPY", "seed_price": 27000, "seed_return": 0.085, "seed_risk": "中", "seed_score": 91},
    {"market": "JP", "ticker": "1321", "provider_symbol": "1321.TSE", "name": "NEXT FUNDS 日経225連動型上場投信", "category": "日本株式・大型株", "currency": "JPY", "seed_price": 48000, "seed_return": 0.08, "seed_risk": "中", "seed_score": 87},
    {"market": "JP", "ticker": "1545", "provider_symbol": "1545.TSE", "name": "NEXT FUNDS NASDAQ-100（為替ヘッジなし）", "category": "米国株式・成長", "currency": "JPY", "seed_price": 36000, "seed_return": 0.15, "seed_risk": "高", "seed_score": 84},
    {"market": "JP", "ticker": "1343", "provider_symbol": "1343.TSE", "name": "NEXT FUNDS 東証REIT指数連動型上場投信", "category": "国内REIT", "currency": "JPY", "seed_price": 2100, "seed_return": 0.04, "seed_risk": "中", "seed_score": 79},
    {"market": "JP", "ticker": "2510", "provider_symbol": "2510.TSE", "name": "NEXT FUNDS 国内債券・NOMURA-BPI総合", "category": "日本債券・総合", "currency": "JPY", "seed_price": 900, "seed_return": 0.005, "seed_risk": "低", "seed_score": 75},
    {"market": "JP", "ticker": "1326", "provider_symbol": "1326.TSE", "name": "SPDRゴールド・シェア", "category": "金", "currency": "JPY", "seed_price": 52000, "seed_return": 0.08, "seed_risk": "中", "seed_score": 74},
)


@dataclass(frozen=True)
class EtfMetrics:
    price: float
    price_date: str
    annual_return: float
    annual_volatility: float
    max_drawdown: float
    history_years: float
    risk_score: float
    risk_label: str
    recommendation_score: float
    reason: str


class EodhdClient:
    def __init__(self, token: str, base_url: str, timeout: float = 30, session=None):
        self.token = token.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self._last_request = 0.0

    def _get(self, path: str, **params):
        if not self.token:
            raise EtfDataError("EODHD_API_TOKENが未設定です。.envへAPIトークンを設定してください。")
        wait = 0.25 - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()
        try:
            response = self.session.get(
                f"{self.base_url}/{path.lstrip('/')}",
                params={"api_token": self.token, "fmt": "json", **params},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise EtfDataError(f"EODHDへの接続に失敗しました: {exc.__class__.__name__}") from exc
        if response.status_code != 200:
            raise EtfDataError(f"EODHDがHTTP {response.status_code}を返しました。契約プランと利用上限を確認してください。")
        try:
            payload = response.json()
        except ValueError as exc:
            raise EtfDataError("EODHDから不正なJSON応答を受信しました。") from exc
        if isinstance(payload, dict) and (payload.get("error") or payload.get("message")):
            raise EtfDataError(f"EODHDエラー: {payload.get('error') or payload.get('message')}")
        return payload

    def profile(self, symbol: str) -> dict:
        payload = self._get(f"v1.1/fundamentals/{symbol}")
        if not isinstance(payload, dict):
            raise EtfDataError(f"EODHD ETF固有情報の形式が不正です: {symbol}")
        return payload

    def history(self, symbol: str, period: str) -> pd.DataFrame:
        start, end = period_date_range(period)
        payload = self._get(
            f"eod/{symbol}", **{"from": start, "to": end, "period": "d", "order": "a"}
        )
        if not isinstance(payload, list):
            raise EtfDataError(f"EODHD価格履歴の形式が不正です: {symbol}")
        return normalize_ohlcv(pd.DataFrame(payload))


def _number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip().replace(",", "").replace("%", "")
    try:
        result = float(text)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def _ratio(value) -> float | None:
    result = _number(value)
    if result is None:
        return None
    if "%" in str(value) or result > 1:
        result /= 100
    return result


def _find_key(payload, names: set[str]):
    if isinstance(payload, dict):
        for key, value in payload.items():
            normalized = str(key).lower().replace("_", "").replace(" ", "")
            if normalized in names and value not in (None, ""):
                return value
        for value in payload.values():
            found = _find_key(value, names)
            if found not in (None, ""):
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _find_key(value, names)
            if found not in (None, ""):
                return found
    return None


def leverage_fields(profile: dict, fallback: dict) -> dict:
    """Return signed leverage and classification from ETF metadata and description."""
    general = profile.get("General") if isinstance(profile.get("General"), dict) else {}
    etf_data = profile.get("ETF_Data") if isinstance(profile.get("ETF_Data"), dict) else {}
    raw_ratio = _find_key(
        etf_data,
        {"leverage", "leverageratio", "leveragefactor", "targetleverage", "multiple"},
    )
    leveraged_flag = _find_key(etf_data, {"leveraged", "isleveraged"})
    text = " ".join(
        str(value or "")
        for value in (
            general.get("Name"), general.get("Description"), general.get("Category"),
            fallback.get("name"), fallback.get("category"), raw_ratio,
        )
    )
    normalized = text.upper()
    inverse = bool(re.search(r"\b(INVERSE|SHORT|BEAR|ULTRASHORT)\b|インバース|ベア", normalized))
    ratio = _number(raw_ratio)
    if ratio is None:
        ratio_match = re.search(r"(?<![\d.])([123](?:\.\d+)?)\s*(?:X|倍)\b", normalized)
        ratio = float(ratio_match.group(1)) if ratio_match else None
    if ratio is not None:
        ratio = abs(ratio)
    leveraged = (
        (ratio is not None and not math.isclose(ratio, 1.0))
        or str(leveraged_flag).strip().lower() in {"1", "true", "yes", "y"}
        or bool(re.search(r"\b(LEVERAGED|ULTRA(?:PRO|SHORT)?)\b|レバレッジ", normalized))
    )
    if inverse:
        return {"leverage_multiplier": -(ratio or 1.0), "leverage_type": "INVERSE"}
    if leveraged:
        return {"leverage_multiplier": ratio, "leverage_type": "LEVERAGED"}
    return {"leverage_multiplier": 1.0, "leverage_type": "STANDARD"}


def profile_fields(profile: dict, fallback: dict) -> dict:
    general = profile.get("General") if isinstance(profile.get("General"), dict) else {}
    name = general.get("Name") or fallback["name"]
    category = general.get("Category") or _find_key(profile.get("ETF_Data", {}), {"category", "fundcategory"}) or fallback["category"]
    expense = _ratio(_find_key(profile.get("ETF_Data", {}), {"expenseratio", "netexpenseratio", "annualholdingsratio"}))
    net_assets = _number(_find_key(profile.get("ETF_Data", {}), {"netassets", "totalassets", "assetsunder management", "assetsundermanagement", "aum"}))
    leverage = leverage_fields(profile, fallback)
    return {
        "name": str(name), "category": str(category), "expense_ratio": expense,
        "net_assets": net_assets, **leverage,
    }


def calculate_etf_metrics(history: pd.DataFrame, profile: dict, category: str) -> EtfMetrics:
    frame = normalize_ohlcv(history)
    prices = frame.get("adjusted_close", frame["close"]).fillna(frame["close"]).astype(float)
    if len(prices) < 40:
        raise EtfDataError("推奨指数の計算には40営業日以上の価格履歴が必要です。")
    dates = pd.to_datetime(frame["date"])
    elapsed_days = max(1, int((dates.iloc[-1] - dates.iloc[0]).days))
    history_years = elapsed_days / 365.25
    annual_return = float((prices.iloc[-1] / prices.iloc[0]) ** (365.25 / elapsed_days) - 1)
    returns = prices.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    annual_volatility = float(returns.std(ddof=0) * math.sqrt(252))
    drawdown = prices / prices.cummax() - 1
    max_drawdown = float(drawdown.min())
    risk_score = float(np.clip(annual_volatility * 180 + abs(max_drawdown) * 70, 0, 100))
    risk_label = "低" if risk_score < 32 else "中" if risk_score < 62 else "高"
    expense = _ratio(_find_key(profile.get("ETF_Data", {}), {"expenseratio", "netexpenseratio"}))
    return_points = float(np.clip((annual_return + 0.02) / 0.17 * 30, 0, 30))
    volatility_points = float(np.clip(25 * (1 - annual_volatility / 0.45), 0, 25))
    drawdown_points = float(np.clip(20 * (1 - abs(max_drawdown) / 0.65), 0, 20))
    history_points = float(np.clip(history_years / 10 * 15, 0, 15))
    cost_points = 5.0 if expense is None else float(np.clip(10 * (1 - expense / 0.01), 0, 10))
    recommendation = round(float(np.clip(return_points + volatility_points + drawdown_points + history_points + cost_points, 0, 100)), 1)
    return_text = f"長期年率{annual_return * 100:.1f}%"
    risk_text = f"年率変動率{annual_volatility * 100:.1f}%・最大下落{max_drawdown * 100:.1f}%"
    cost_text = "経費率情報なし" if expense is None else f"経費率{expense * 100:.2f}%"
    reason = f"{category}。{return_text}、{risk_text}、{cost_text}を基に評価。"
    return EtfMetrics(
        price=float(frame["close"].iloc[-1]), price_date=str(frame["date"].iloc[-1]),
        annual_return=annual_return, annual_volatility=annual_volatility,
        max_drawdown=max_drawdown, history_years=history_years,
        risk_score=round(risk_score, 1), risk_label=risk_label,
        recommendation_score=recommendation, reason=reason,
    )


def ensure_etf_universe(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO etf_instrument(
            market,ticker,provider_symbol,name,category,currency,price,
            long_term_return,risk_label,recommendation_score,
            recommendation_reason,leverage_multiplier,leverage_type,
            metadata_source,price_source
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(market,ticker) DO UPDATE SET
            provider_symbol=excluded.provider_symbol,
            currency=excluded.currency
        """,
        [
            (
                item["market"], item["ticker"], item["provider_symbol"], item["name"],
                item["category"], item["currency"], item["seed_price"],
                item["seed_return"], item["seed_risk"], item["seed_score"],
                "初期参考値。ETF専用再スキャンで実データへ更新してください。",
                1.0, "STANDARD",
                "REFERENCE", "REFERENCE",
            )
            for item in ETF_UNIVERSE
        ],
    )


def etf_rankings_payload(conn: sqlite3.Connection, market: str | None = None) -> dict:
    ensure_etf_universe(conn)
    normalized = market.upper() if market else None
    if normalized not in {None, "US", "JP"}:
        raise ValueError("market must be US or JP")
    rows = conn.execute(
        """
        SELECT * FROM etf_instrument
        WHERE (? IS NULL OR market=?)
        ORDER BY market, recommendation_score DESC, ticker
        """,
        (normalized, normalized),
    ).fetchall()
    return {
        "updated_at": max((row["updated_at"] or "" for row in rows), default="") or None,
        "rows": [dict(row) for row in rows],
        "sources": {"US_PRICE_HISTORY": "MOOMOO_OPEND", "JP_PRICE_HISTORY": "EODHD", "ETF_PROFILE": "EODHD"},
    }


def _save_history(conn, item: dict, frame: pd.DataFrame, source: str) -> None:
    conn.executemany(
        """
        INSERT INTO etf_price_history(
            market,ticker,trade_date,open,high,low,close,adjusted_close,volume,data_source
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(market,ticker,trade_date) DO UPDATE SET
            open=excluded.open, high=excluded.high, low=excluded.low,
            close=excluded.close, adjusted_close=excluded.adjusted_close,
            volume=excluded.volume, data_source=excluded.data_source
        """,
        [
            (
                item["market"], item["ticker"], str(row["date"]),
                _number(row.get("open")), _number(row.get("high")), _number(row.get("low")),
                float(row["close"]), _number(row.get("adjusted_close")), _number(row.get("volume")), source,
            )
            for _, row in frame.iterrows()
        ],
    )


def refresh_etf_rankings(
    conn: sqlite3.Connection,
    progress: Callable[[str, str, str | None], None] | None = None,
    moomoo_provider_factory=MoomooOpenDProvider,
    eodhd_client: EodhdClient | None = None,
) -> dict:
    ensure_etf_universe(conn)
    if progress:
        progress("CONFIG_CHECK", "RUNNING", "ETFデータプロバイダー設定を確認しています")
    client = eodhd_client or EodhdClient(settings.eodhd_api_token, settings.eodhd_base_url, settings.eodhd_timeout_seconds)
    if not client.token:
        raise EtfDataError("EODHD_API_TOKENが未設定です。.envへAPIトークンを設定してください。")
    if progress:
        progress("CONFIG_CHECK", "COMPLETED", f"米国8・日本8商品の更新準備が完了しました")
        progress("OPEND_CONNECTION", "RUNNING", "OpenDへの接続を確認しています")
    started = ensure_opend_running(
        settings.moomoo_host, settings.moomoo_port, settings.moomoo_opend_path,
        settings.moomoo_opend_start_timeout_seconds,
    )
    if progress:
        progress("OPEND_CONNECTION", "COMPLETED", "OpenDを起動して接続しました" if started else "起動済みOpenDへ接続しました")

    profiles: dict[tuple[str, str], dict] = {}
    histories: dict[tuple[str, str], tuple[pd.DataFrame, str]] = {}
    errors: list[str] = []
    us_items = [item for item in ETF_UNIVERSE if item["market"] == "US"]
    jp_items = [item for item in ETF_UNIVERSE if item["market"] == "JP"]

    if progress:
        progress("US_MARKET_DATA", "RUNNING", "Moomooから米国ETFの長期履歴を取得しています")
    provider = moomoo_provider_factory(
        host=settings.moomoo_host, port=settings.moomoo_port, market="US",
        adjustment=settings.moomoo_adjustment,
        request_interval_seconds=settings.moomoo_request_interval_seconds,
    )
    with provider:
        for item in us_items:
            try:
                histories[("US", item["ticker"])] = (provider.history(item["ticker"], settings.etf_history_period), "MOOMOO_OPEND")
            except (MarketDataError, OSError, ValueError) as exc:
                errors.append(f"US.{item['ticker']}: {exc}")
    us_count = sum(key[0] == "US" for key in histories)
    if progress:
        progress("US_MARKET_DATA", "COMPLETED" if us_count == len(us_items) else "PARTIAL", f"米国ETF {us_count}/{len(us_items)}商品を取得")

    if progress:
        progress("ETF_METADATA", "RUNNING", "EODHDからETF固有情報を取得しています")
    for item in ETF_UNIVERSE:
        try:
            profiles[(item["market"], item["ticker"])] = client.profile(item["provider_symbol"])
        except EtfDataError as exc:
            errors.append(f"PROFILE {item['provider_symbol']}: {exc}")
    profile_count = len(profiles)
    if progress:
        progress("ETF_METADATA", "COMPLETED" if profile_count == len(ETF_UNIVERSE) else "PARTIAL", f"ETF固有情報 {profile_count}/{len(ETF_UNIVERSE)}商品を取得")

    if progress:
        progress("JP_MARKET_DATA", "RUNNING", "EODHDから日本ETFの長期履歴を取得しています")
    for item in jp_items:
        try:
            histories[("JP", item["ticker"])] = (client.history(item["provider_symbol"], settings.etf_history_period), "EODHD")
        except (EtfDataError, MarketDataError, ValueError) as exc:
            errors.append(f"JP.{item['ticker']}: {exc}")
    jp_count = sum(key[0] == "JP" for key in histories)
    if progress:
        progress("JP_MARKET_DATA", "COMPLETED" if jp_count == len(jp_items) else "PARTIAL", f"日本ETF {jp_count}/{len(jp_items)}商品を取得")

    if progress:
        progress("RANKING_SAVE", "RUNNING", "推奨指数を計算して保存しています")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    updated = 0
    for item in ETF_UNIVERSE:
        key = (item["market"], item["ticker"])
        if key not in histories:
            continue
        frame, source = histories[key]
        profile = profiles.get(key, {})
        fields = profile_fields(profile, item)
        try:
            metrics = calculate_etf_metrics(frame, profile, fields["category"])
        except EtfDataError as exc:
            errors.append(f"CALC {item['market']}.{item['ticker']}: {exc}")
            continue
        _save_history(conn, item, frame, source)
        conn.execute(
            """
            UPDATE etf_instrument SET
                name=?, category=?, price=?, price_date=?, long_term_return=?,
                annual_volatility=?, max_drawdown=?, history_years=?, risk_score=?,
                risk_label=?, recommendation_score=?, recommendation_reason=?,
                expense_ratio=?, net_assets=?, leverage_multiplier=?, leverage_type=?,
                metadata_source=?, price_source=?,
                profile_json=?, updated_at=?
            WHERE market=? AND ticker=?
            """,
            (
                fields["name"], fields["category"], metrics.price, metrics.price_date,
                metrics.annual_return, metrics.annual_volatility, metrics.max_drawdown,
                metrics.history_years, metrics.risk_score, metrics.risk_label,
                metrics.recommendation_score, metrics.reason, fields["expense_ratio"],
                fields["net_assets"], fields["leverage_multiplier"], fields["leverage_type"],
                "EODHD" if profile else "UNAVAILABLE", source,
                json.dumps(profile, ensure_ascii=False), now, item["market"], item["ticker"],
            ),
        )
        updated += 1
    if updated == 0:
        raise EtfDataError("ETFデータを1件も更新できませんでした。" + (f" {errors[0]}" if errors else ""))
    if progress:
        progress("RANKING_SAVE", "COMPLETED" if updated == len(ETF_UNIVERSE) else "PARTIAL", f"ETFランキング {updated}/{len(ETF_UNIVERSE)}商品を保存")
    return {"updated": updated, "total": len(ETF_UNIVERSE), "errors": errors, "updated_at": now}
