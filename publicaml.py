"""PublicAML address screening for the opt-in TRON pilot."""
import asyncio
import math
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from wallet_address import valid_wallet_address

URL = "https://intelapi.publicaml.org/v2/enrich"
TIMEOUT_SECONDS = 15
RISK_LEVELS = {
    "LOW": "Низкий", "MEDIUM": "Средний", "MODERATE": "Средний",
    "HIGH": "Высокий", "CRITICAL": "Критический",
}
RISK_REASONS = {
    "sanction": "санкционные списки",
    "scam": "сигналы мошенничества",
    "theft": "сигналы, связанные с хищением",
    "stolen-funds-recipient": "сигналы о получении похищенных средств",
    "mixer": "связь с миксером",
    "issuer-freeze": "сигналы заморозки эмитентом",
}


class ScreeningUnavailable(Exception):
    """The provider did not return a usable response."""


@dataclass(frozen=True)
class Screening:
    checked_at: datetime
    level: str | None = None
    score: float | None = None
    reasons: tuple[str, ...] = ()


def _number(value):
    if type(value) not in (int, float) or not 0 <= value <= 100:
        return None
    return float(value) if math.isfinite(value) else None


def _object(value):
    return value if isinstance(value, dict) else {}


def parse_screening(payload, address: str, checked_at: datetime) -> Screening:
    root = _object(payload)
    entities = root.get("entities")
    not_found = root.get("not_found", [])
    if not isinstance(entities, list) or not isinstance(not_found, list):
        raise ScreeningUnavailable()
    entity = next(
        (e for e in entities if isinstance(e, dict)
         and e.get("wallet_address") == address and e.get("chain") in ("TRON", "TRX")),
        None,
    )
    if entity is None:
        if any(isinstance(e, dict) and e.get("wallet_address") == address
               and e.get("chain") in ("TRON", "TRX")
               and e.get("reason") != "invalid_address_format" for e in not_found):
            return Screening(checked_at)
        # An empty successful result without per-address details is also no data.
        if not entities and not not_found:
            return Screening(checked_at)
        raise ScreeningUnavailable()
    risk = _object(entity.get("risk"))
    score = _number(risk.get("score"))
    level = risk.get("level")
    if risk.get("scored") is False or score is None or level in (None, "UNKNOWN", "UNSCORED"):
        return Screening(checked_at)
    if not isinstance(level, str) or level not in RISK_LEVELS:
        raise ScreeningUnavailable()

    reasons = []
    legal = _object(_object(entity.get("axes")).get("legal_status"))
    if legal.get("category") == "sanction":
        designation = _object(legal.get("designation"))
        suffix = " (OFAC)" if designation.get("authority") == "OFAC" else ""
        reasons.append(f"Санкционный сигнал{suffix}.")

    breakdown = _object(risk.get("breakdown"))
    signals = breakdown.get("propagated_sources")
    for signal in signals if isinstance(signals, list) else ():
        signal = _object(signal)
        category = signal.get("category")
        label = RISK_REASONS.get(category) if isinstance(category, str) else None
        if label:
            text = f"Сигнал: {label}."
            if text not in reasons:
                reasons.append(text)
        if len(reasons) >= 3:
            break

    for key, name in (("direct_exposure", "Прямые сигналы"), ("indirect_exposure", "Косвенные сигналы")):
        exposure = _number(breakdown.get(key))
        if exposure is not None and exposure > 0:
            reasons.append(f"{name}: {exposure:g}/100.")

    return Screening(checked_at, RISK_LEVELS[level], score, tuple(reasons))


async def check_tron_address(address: str) -> Screening:
    if not valid_wallet_address(address, "TRC20"):
        raise ValueError("Invalid TRON address")

    async def request():
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=4.0), follow_redirects=False,
        ) as client:
            response = await client.post(URL, json={
                "addresses": [{"wallet_address": address, "chain": "TRON"}],
                "include": ["risk", "axes"],
            })
            response.raise_for_status()
            return response.json()

    try:
        payload = await asyncio.wait_for(request(), timeout=TIMEOUT_SECONDS)
    except (TimeoutError, httpx.HTTPError, ValueError):
        raise ScreeningUnavailable() from None
    return parse_screening(payload, address, datetime.now(timezone.utc))


def format_screening(screening: Screening) -> str:
    lines = ["AML-проверка · TRON (TRC20)"]
    if screening.score is None:
        lines.append("Результат: недостаточно данных.")
    else:
        lines.append(f"Риск: {screening.level} ({screening.score:g}/100).")
        lines.extend(screening.reasons or ("Причины: провайдер не указал отдельные сигналы.",))
        lines.append("Оценка не гарантирует безопасность кошелька.")
    lines.append("Источник: PublicAML")
    lines.append(f"Время проверки: {screening.checked_at:%d.%m.%Y %H:%M:%S} UTC")
    return "\n".join(lines)
