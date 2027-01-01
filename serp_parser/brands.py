"""Known casino brands: used to normalize LLM output and to map affiliate redirect targets to a brand.

The list is deliberately small and editable. Brands the LLM finds that are not in it are kept
as written, provided they actually occur in the page text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .urls import registered_domain


@dataclass(frozen=True)
class Brand:
    name: str
    aliases: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()


BRANDS: tuple[Brand, ...] = (
    Brand("Jackpot City", ("jackpotcity", "jackpot city casino"), ("jackpotcity.com", "jackpotcitycasino.com")),
    Brand("Spin Casino", ("spincasino", "spin palace"), ("spincasino.com", "spinpalace.com")),
    Brand("Betway", ("betway casino",), ("betway.com", "betway.ca")),
    Brand("LeoVegas", ("leo vegas",), ("leovegas.com", "leovegas.ca")),
    Brand("888casino", ("888 casino",), ("888casino.com", "888.ca")),
    Brand("PlayOJO", ("play ojo", "ojo casino"), ("playojo.com", "playojo.ca")),
    Brand("Casumo", (), ("casumo.com", "casumo.ca")),
    Brand("Royal Vegas", ("royal vegas casino",), ("royalvegascasino.com",)),
    Brand("Ruby Fortune", ("ruby fortune casino",), ("rubyfortune.com",)),
    Brand("Lucky Nugget", ("lucky nugget casino",), ("luckynuggetcasino.com",)),
    Brand("Zodiac Casino", (), ("zodiaccasino.com",)),
    Brand("Bodog", ("bodog casino",), ("bodog.eu",)),
    Brand("bet365", ("bet 365",), ("bet365.com", "bet365.ca")),
    Brand("PokerStars Casino", ("pokerstars",), ("pokerstars.com", "pokerstars.ca")),
    Brand("BetMGM", ("bet mgm",), ("betmgm.com", "betmgm.ca")),
    Brand("DraftKings", ("draft kings",), ("draftkings.com",)),
    Brand("FanDuel", ("fan duel",), ("fanduel.com",)),
    Brand("Caesars Palace Online", ("caesars casino", "caesars palace online casino"), ("caesars.com", "caesarspalaceonline.com")),
    Brand("BetRivers", ("bet rivers",), ("betrivers.com",)),
    Brand("BetVictor", ("bet victor",), ("betvictor.com",)),
    Brand("theScore Bet", ("thescore bet", "score bet"), ("thescore.bet",)),
    Brand("PlayOLG", ("play olg", "olg"), ("playolg.ca", "olg.ca")),
    Brand("Proline+", ("proline",), ("proline.ca",)),
    Brand("NorthStar Bets", ("northstar bets", "northstarbets"), ("northstarbets.ca",)),
    Brand("Bally Bet", (), ("ballybet.com",)),
    Brand("BitStarz", ("bitstarz casino",), ("bitstarz.com",)),
    Brand("PlayAmo", ("playamo casino",), ("playamo.com",)),
    Brand("Casino Days", (), ("casinodays.com",)),
    Brand("Rizk", ("rizk casino",), ("rizk.com",)),
    Brand("Videoslots", (), ("videoslots.com",)),
    Brand("Mr Green", ("mrgreen",), ("mrgreen.com",)),
    Brand("Unibet", (), ("unibet.ca", "unibet.com")),
    Brand("PartyCasino", ("party casino",), ("partycasino.com",)),
    Brand("7Bit Casino", ("7bit", "7 bit casino"), ("7bitcasino.com",)),
    Brand("TonyBet", ("tony bet",), ("tonybet.com", "tonybet.ca")),
    Brand("Wildz", ("wildz casino",), ("wildz.com",)),
    Brand("Wheelz", ("wheelz casino",), ("wheelz.com",)),
    Brand("Lottoland", (), ("lottoland.com",)),
    Brand("Royal Panda", (), ("royalpanda.com",)),
    Brand("King Billy", ("king billy casino",), ("kingbillycasino.com", "kingbilly.com")),
    Brand("Jackpot.bet", ("jackpotbet",), ("jackpot.bet",)),
    Brand("Mega Dice", ("megadice",), ("megadice.com",)),
    Brand("Lucky Ones", ("luckyones",), ("luckyones.com",)),
    Brand("Neospin", (), ("neospin.com",)),
    Brand("Instant Casino", (), ("instantcasino.com",)),
    Brand("Goldspin", (), ("goldspin.com",)),
    Brand("Spinaway", ("spin away",), ("spinaway.com",)),
    Brand("Gransino", (), ("gransino.com",)),
)

_BY_DOMAIN = {d: b.name for b in BRANDS for d in b.domains}
_BY_ALIAS = {a.lower(): b.name for b in BRANDS for a in (b.name, *b.aliases)}


def canonical_name(name: str) -> str:
    """Map an LLM-written brand name to its canonical spelling, if we know the brand."""
    key = re.sub(r"\s+", " ", name.strip()).lower()
    if key in _BY_ALIAS:
        return _BY_ALIAS[key]
    stripped = re.sub(r"\s+(online\s+)?casino$", "", key)
    return _BY_ALIAS.get(stripped, name.strip())


def brand_for_domain(url_or_domain: str) -> str | None:
    domain = registered_domain(url_or_domain if "://" in url_or_domain else f"https://{url_or_domain}")
    return _BY_DOMAIN.get(domain)


def occurs_in(name: str, text_lower: str) -> bool:
    """True if the brand (or a known alias) is literally present in the page text."""
    candidates = {name.lower()}
    canonical = canonical_name(name)
    candidates |= {a for a, n in _BY_ALIAS.items() if n == canonical}
    for c in candidates:
        if len(c) < 3:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(c) + r"(?![a-z0-9])", text_lower):
            return True
    return False


def find_known_brands(text: str) -> list[str]:
    text_lower = text.lower()
    return sorted({b.name for b in BRANDS if occurs_in(b.name, text_lower)})


def _key(name: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return re.sub(r"(online)?casino$", "", key) or key


def dedupe(names) -> set[str]:
    """'Lucky Riches' / 'Luckyriches' / 'Lucky Riches Casino' -> one entry (the longest spelling wins)."""
    best: dict[str, str] = {}
    for n in names:
        k = _key(n)
        if len(k) < 3:
            continue
        if k not in best or len(n) > len(best[k]):
            best[k] = n
    return set(best.values())
