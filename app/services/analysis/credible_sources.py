"""The credible English-language sources for the company analysis (asked for on 23.11.2026): which sites the searches,
the pages read, the news list and the Gemini research may use.

Groups, by site (subdomains included, e.g. investor.nvidia.com → nvidia.com):
- primary:    the company itself (its site and investor relations, added per company), SEC filings, the press-release
              wires that publish the companies' own announcements, US government statistics;
- press:      established English-language financial and business newsrooms (editorial standards, corrections) and
              the consensus-data providers;
- specialist: the trade press of each sector profile (sectors.py, Playbook.domains);
- blocked:    never used: stock-promotion and auto-generated stock pages, broker and crypto-exchange blogs, ETF issuers'
              marketing, social networks, forums, video, AI answer engines, unedited newsletters;
- other:      everything else; used only when the credible sources give too few results, and marked as unverified.
All searches run in English (region us-en, Google News en-US); only the report is written in the page language.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

PRIMARY = (
    "sec.gov", "businesswire.com", "prnewswire.com", "globenewswire.com",
    "federalreserve.gov", "bls.gov", "bea.gov", "census.gov", "treasury.gov", "eia.gov", "energy.gov", "fda.gov",
)
PRESS = (
    # newswires and newspapers
    "reuters.com", "apnews.com", "bloomberg.com", "wsj.com", "ft.com", "nytimes.com", "washingtonpost.com",
    "economist.com", "asia.nikkei.com", "nikkei.com", "bbc.com", "bbc.co.uk", "theguardian.com",
    # financial and business news
    "cnbc.com", "barrons.com", "marketwatch.com", "investors.com", "fortune.com", "businessinsider.com", "axios.com",
    "semafor.com", "theinformation.com", "foxbusiness.com", "cnn.com",
    # research and consensus data; industry research firms and associations
    "morningstar.com", "spglobal.com", "lseg.com", "factset.com", "visiblealpha.com",
    "gartner.com", "idc.com", "omdia.com", "omdia.tech.informa.com", "counterpointresearch.com", "canalys.com",
    "techinsights.com", "semi.org",
)
BLOCKED = (
    # stock promotion, auto-generated or ghost-written stock pages
    "fool.com", "zacks.com", "marketbeat.com", "tipranks.com", "insidermonkey.com", "simplywall.st", "gurufocus.com",
    "ainvest.com", "investorplace.com", "247wallst.com", "tikr.com", "stockinvest.us", "macroaxis.com",
    "wallstreetzen.com", "stockcounterparts.com", "tradingkey.com", "finsee.ai", "driven.ai", "betafinch.com",
    "preseen.com", "fourweekmba.com", "savest-financial.com", "kalkine.com.au", "kalkinemedia.com", "biggo.com",
    "umbrex.com", "coincodex.com", "marketpulse.com", "tickeron.com", "invezz.com", "quantflowlab.com",
    "sesamedisk.com", "insiderfinance.io", "ad-hoc-news.de",
    # market-research press-release mills (made-up market sizes)
    "pmarketresearch.com", "marketgrowthreports.com", "marketresearchfuture.com", "fortunebusinessinsights.com",
    "precedenceresearch.com", "semiconductorinsight.com",
    # brokers, crypto exchanges, ETF issuers (marketing)
    "moomoo.com", "itiger.com", "pluang.com", "coindcx.com", "ig.com", "fnb.co.za", "leverageshares.com",
    "graniteshares.com", "rexshares.com", "etoro.com", "robinhood.com", "webull.com", "tmgm.com",
    "kucoin.com", "binance.com", "coinbase.com", "okx.com", "bybit.com", "bitget.com", "cryptobriefing.com",
    "blockchain.news",
    # social networks, forums, video, newsletters, AI answer engines
    "reddit.com", "stocktwits.com", "x.com", "twitter.com", "facebook.com", "instagram.com", "tiktok.com",
    "linkedin.com", "youtube.com", "quora.com", "medium.com", "substack.com", "perplexity.ai", "chatgpt.com",
)
# names as the feeds and Gemini write them → the site
NAMES = {
    "reuters": "reuters.com", "associated press": "apnews.com", "ap news": "apnews.com", "bloomberg": "bloomberg.com",
    "the wall street journal": "wsj.com", "wall street journal": "wsj.com", "wsj": "wsj.com",
    "financial times": "ft.com", "ft": "ft.com", "cnbc": "cnbc.com", "barron's": "barrons.com", "barrons": "barrons.com",
    "marketwatch": "marketwatch.com", "investor's business daily": "investors.com", "the economist": "economist.com",
    "nikkei asia": "asia.nikkei.com", "fortune": "fortune.com", "business insider": "businessinsider.com",
    "axios": "axios.com", "semafor": "semafor.com", "the information": "theinformation.com",
    "fox business": "foxbusiness.com", "morningstar": "morningstar.com", "s&p global": "spglobal.com",
    "lseg": "lseg.com", "refinitiv": "lseg.com", "factset": "factset.com", "visible alpha": "visiblealpha.com",
    "business wire": "businesswire.com", "pr newswire": "prnewswire.com", "globenewswire": "globenewswire.com",
    "sec": "sec.gov",
    "the motley fool": "fool.com", "motley fool": "fool.com", "zacks": "zacks.com",
    "zacks investment research": "zacks.com", "marketbeat": "marketbeat.com", "tipranks": "tipranks.com",
    "insider monkey": "insidermonkey.com", "simply wall st": "simplywall.st", "gurufocus": "gurufocus.com",
    "investorplace": "investorplace.com", "24/7 wall st.": "247wallst.com", "ainvest": "ainvest.com",
}
CREDIBLE = ("primary", "press", "specialist")
MIN_CREDIBLE = 3  # fewer credible results than this: some "other" ones are added, marked as unverified
MAX_OTHER = 2  # at most this many unverified results per search (23.11: niche searches let in a dozen)
_DOMAIN_RE = re.compile(r"\b((?:[a-z0-9-]+\.)+[a-z]{2,})\b")


def _matches(domain: str, sites: tuple[str, ...]) -> bool:
    return any(domain == site or domain.endswith("." + site) for site in sites)


def site_of(value: str | None) -> str:
    """The site of a URL, a domain or a source name ("Reuters", "reuters.com", "https://www.cnbc.com/…")."""
    text = (value or "").strip().lower()
    if not text:
        return ""
    if text.startswith(("http://", "https://")):
        text = urlsplit(text).hostname or ""
    if text in NAMES:
        return NAMES[text]
    match = _DOMAIN_RE.search(text)
    if match:
        return match.group(1).removeprefix("www.")
    return next((site for name, site in NAMES.items() if len(name) > 3 and name in text), "")


def classify(value: str | None, specialist: tuple[str, ...] = (), company_domain: str = "") -> str:
    """primary / press / specialist / blocked / other, for a URL, a domain or a source name."""
    site = site_of(value)
    if not site:
        return "other"
    if company_domain and _matches(site, (company_domain.lower().removeprefix("www."),)):
        return "primary"
    if _matches(site, BLOCKED):
        return "blocked"
    if _matches(site, PRIMARY):
        return "primary"
    if _matches(site, PRESS):
        return "press"
    if _matches(site, tuple(specialist)):
        return "specialist"
    return "other"


def is_credible(value: str | None, specialist: tuple[str, ...] = (), company_domain: str = "") -> bool:
    return classify(value, specialist, company_domain) in CREDIBLE


def screen(rows: list[dict[str, Any]], specialist: tuple[str, ...] = (), company_domain: str = "",
           min_credible: int = MIN_CREDIBLE, key: str = "domain", max_other: int = MAX_OTHER) -> list[dict[str, Any]]:
    """The blocked results are dropped; the credible ones come first (primary, press, specialist, in the engine's
    order within each); the other ones are kept only while there are fewer than `min_credible` credible results.
    Each row gets "credibility". At most `max_other` unverified rows are added."""
    order = {"primary": 0, "press": 1, "specialist": 2}
    graded = []
    for row in rows:
        grade = classify(row.get(key) or row.get("url"), specialist, company_domain)
        if grade != "blocked":
            graded.append({**row, "credibility": grade})
    credible = sorted((r for r in graded if r["credibility"] in order), key=lambda r: order[r["credibility"]])
    other = [r for r in graded if r["credibility"] not in order]
    return credible + (other[:max_other] if len(credible) < min_credible else [])


def prompt_list() -> str:
    """The credible press for the prompts, by name."""
    names = ("Reuters", "AP", "Bloomberg", "The Wall Street Journal", "Financial Times", "CNBC", "Barron's",
             "MarketWatch", "Investor's Business Daily", "The Economist", "Nikkei Asia", "Fortune", "Business Insider",
             "Axios", "The Information", "Morningstar", "S&P Global", "LSEG", "FactSet")
    return ", ".join(names)


def prompt_blocked() -> str:
    return ("stock-promotion and auto-generated stock pages (MarketBeat, TipRanks, Zacks, The Motley Fool, Insider "
            "Monkey, Simply Wall St, GuruFocus, InvestorPlace), broker or crypto-exchange blogs, ETF marketing, "
            "Reddit, X, YouTube, forums, Substack or Medium newsletters, and AI answer engines")
