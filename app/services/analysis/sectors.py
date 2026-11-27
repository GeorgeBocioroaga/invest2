"""Sector profiles ("playbooks"): which questions the report must answer, which KPIs and risks matter, and what
the model should search for and where. The profile is chosen automatically (symbol → industry → keywords in the
business description → sector) or manually on the analysis page.

The AI profiles are the most detailed (chips, equipment, infrastructure, hyperscalers, software); the others cover
the large sectors. Texts are English (they go into the prompts); labels and theme names shown in the interface are
translated through the catalog (app/locales/ro/sectors.json).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.analysis.credible_sources import PRESS, PRIMARY

# General credible sources, valid for any sector: primary sources + the financial press (credible_sources.py; many
# are paywalled: the title and snippet still help)
FINANCIAL_DOMAINS = PRIMARY + PRESS

AI_WORDS = ("artificial intelligence", "generative", "machine learning", "accelerated computing", "data center",
            "datacenter", "gpu", "hyperscale", "large language", "inference", "ai infrastructure", "ai-")
_AI_TOKEN_RE = re.compile(r"\bAI\b")  # "AI" as a separate upper-case word, not "said" or "maintain"


@dataclass(frozen=True)
class Playbook:
    key: str
    label: str
    focus: tuple[tuple[str, str], ...]  # (short theme, what to find out) — the report's "sector" section
    kpis: tuple[str, ...]
    risks: tuple[str, ...]
    queries: tuple[str, ...]  # {name} = short company name, {symbol}, {year}
    domains: tuple[str, ...]
    data_fields: tuple[str, ...] = ()  # fields of the VERIFIED DATA block that matter most for the sector
    tickers: tuple[str, ...] = ()
    industries: tuple[str, ...] = ()  # Yahoo industry, lower case
    sectors: tuple[str, ...] = ()  # Yahoo sector, lower case
    needs_ai: bool = False  # the industry only matches if the description talks about AI / data centers
    ai: bool = False
    notes: tuple[str, ...] = field(default=())  # extra writing guidance

    @property
    def themes(self) -> list[str]:
        return [theme for theme, _ in self.focus]


PLAYBOOKS: tuple[Playbook, ...] = (
    Playbook(
        key="ai_chips", label="AI — chips (accelerators, networking, memory)", ai=True,
        tickers=("NVDA", "AMD", "AVGO", "MRVL", "MU", "TSM", "ARM", "INTC", "QCOM", "ALAB", "CRDO", "SNDK", "MPWR",
                 "LSCC", "SMTC"),
        industries=("semiconductors",), needs_ai=True,
        focus=(
            ("AI demand", "How much revenue comes from data center / AI, the quarterly pace (QoQ, YoY) and whether it "
                          "is accelerating or slowing."),
            ("Guidance and visibility", "Next-quarter guidance vs. the consensus in Section 1; backlog, orders and "
                                        "the visibility management describes."),
            ("Capacity and supply", "Production constraints (CoWoS / advanced packaging, HBM, TSMC wafers), supply "
                                    "commitments and inventory."),
            ("Customers and concentration", "Dependence on hyperscalers and single large customers; what their capex "
                                            "plans say about future demand."),
            ("Competition and products", "Position vs. rivals (GPU vs. custom ASIC / XPU), the product cycle and "
                                         "launch cadence."),
            ("Margins and regulation", "Gross margin and product mix; export restrictions (China) and tariffs."),
        ),
        kpis=("data center / AI revenue per quarter", "next-quarter revenue guidance", "guided gross margin",
              "hyperscaler capex"),
        risks=("hyperscaler capex slowdown", "customers moving to in-house chips (ASIC)",
               "export restrictions / China", "CoWoS / HBM constraints", "rising inventory or double ordering",
               "buybacks that only offset the shares given to employees (owner_earnings in the verified data)"),
        queries=("{name} data center revenue guidance", "{name} AI demand hyperscaler orders",
                 "{name} export restrictions China", "{name} HBM CoWoS supply capacity"),
        domains=FINANCIAL_DOMAINS + ("nextplatform.com", "semianalysis.com", "tomshardware.com", "theregister.com",
                                     "digitimes.com", "trendforce.com", "servethehome.com"),
        data_fields=("revenue_growth_yoy_pct", "gross_margin_gaap_pct", "ccc", "eps_estimate_revisions"),
    ),
    Playbook(
        key="ai_semicap", label="AI — semiconductor equipment", ai=True,
        tickers=("ASML", "AMAT", "LRCX", "KLAC", "TER", "ONTO", "CAMT", "ACMR", "NVMI", "ENTG", "AEIS"),
        industries=("semiconductor equipment & materials",),
        focus=(
            ("Equipment demand", "The WFE market and orders; which segments are growing (leading-edge logic, "
                                 "HBM / DRAM, advanced packaging)."),
            ("Guidance and backlog", "Next-quarter and full-year guidance, backlog and new orders (book-to-bill) vs. "
                                     "consensus."),
            ("China exposure", "Share of revenue from China, the effect of export restrictions and the risk of "
                               "Chinese demand normalizing."),
            ("Customers and capex", "Capex plans of TSMC, Samsung, SK hynix, Micron and Intel and their link to AI "
                                    "demand."),
            ("Technology and position", "Position in new nodes (EUV, gate-all-around, backside power, hybrid "
                                        "bonding) and market share."),
        ),
        kpis=("orders / backlog", "China revenue (%)", "full-year WFE outlook", "guided gross margin"),
        risks=("memory capex cyclicality", "export restrictions in China", "delays of new fabs",
               "concentration on a few customers"),
        queries=("{name} outlook wafer fab equipment {year}", "{name} China revenue export restrictions",
                 "{name} orders backlog guidance", "{name} HBM advanced packaging demand"),
        domains=FINANCIAL_DOMAINS + ("semiengineering.com", "digitimes.com", "trendforce.com", "eetimes.com",
                                     "semi.org"),
        data_fields=("revenue_growth_yoy_pct", "gross_margin_gaap_pct", "consensus_estimates"),
    ),
    Playbook(
        key="ai_infra", label="AI — data center infrastructure (servers, networking, power, neocloud)", ai=True,
        tickers=("ANET", "SMCI", "DELL", "HPE", "VRT", "CRWV", "NBIS", "CLS", "CIEN", "LITE", "COHR", "ETN", "GEV",
                 "CEG", "VST", "TLN", "EQIX", "DLR", "APLD", "IREN", "CORZ", "WULF", "PSTG", "NTAP", "JBL", "FLEX",
                 "MOD", "POWL", "OKLO", "SMR", "BE"),
        industries=("computer hardware", "communication equipment", "electrical equipment & parts",
                    "electronic components", "information technology services", "utilities - independent power producers",
                    "reit - specialty", "specialty industrial machinery", "scientific & technical instruments"),
        needs_ai=True,
        focus=(
            ("Data center demand", "How much revenue and how many orders come from AI / data centers and how this "
                                   "is changing quarter to quarter."),
            ("Backlog and contracts", "Backlog / RPO, new orders (book-to-bill), large announced contracts (with whom, "
                                      "for how long) and guidance."),
            ("Customers and concentration", "Dependence on a few hyperscalers or AI labs and their financial "
                                            "strength."),
            ("Capacity, power and supply chain", "Deliverable capacity (MW / GW, units), lead times and bottlenecks "
                                                 "(power, components, GPUs)."),
            ("Margins and financing", "Margin on AI products (AI servers have thin margins), the capex and debt "
                                      "growth requires, shareholder dilution."),
        ),
        kpis=("backlog / RPO", "AI / data center orders", "contracted capacity (MW)", "capex and debt"),
        risks=("concentration on a few customers", "high debt / refinancing (neocloud)", "delivery and grid "
               "connection delays", "margin compression", "contracts cancelled or renegotiated",
               "GPU useful life shorter than the depreciation schedule (capex_depreciation in the verified data)"),
        queries=("{name} AI data center orders backlog", "{name} contract hyperscaler {year}",
                 "{name} guidance capacity megawatts", "{name} debt financing capex"),
        domains=FINANCIAL_DOMAINS + ("datacenterdynamics.com", "datacenterknowledge.com", "nextplatform.com",
                                     "servethehome.com", "theinformation.com", "utilitydive.com"),
        data_fields=("debt_to_equity_pct", "net_debt_to_ebitda", "free_cashflow_ttm_usd", "shares_change_pct"),
    ),
    Playbook(
        key="ai_hyperscalers", label="AI — hyperscalers and cloud platforms", ai=True,
        tickers=("MSFT", "GOOGL", "GOOG", "AMZN", "META", "ORCL", "BABA", "BIDU"),
        focus=(
            ("Cloud growth", "Growth of the cloud segment (Azure / Google Cloud / AWS / OCI) and AI's contribution "
                             "to it."),
            ("AI capex", "Quarterly capex and the full-year capex guidance; how much goes to AI and what management "
                         "says about returns."),
            ("Backlog and capacity", "Cloud backlog / RPO, large contracts (e.g. AI labs) and whether demand exceeds "
                                     "capacity."),
            ("AI monetization", "Revenue or usage attributed to AI products (assistants, APIs, AI-improved ads) and "
                                "pricing."),
            ("Margins and cash flow", "The effect of depreciation and capex on operating margin and free cash flow."),
        ),
        kpis=("cloud growth (%)", "quarterly capex and full-year guidance", "cloud RPO / backlog",
              "free cash flow after capex"),
        risks=("capex without returns (over-investment)", "rising depreciation erodes margins",
               "server useful life stretched while capex peaks (capex_depreciation in the verified data)",
               "dependence on one large AI customer", "regulation / antitrust", "power constraints",
               "buybacks that only offset the shares given to employees (owner_earnings in the verified data)"),
        queries=("{name} cloud growth AI capex guidance", "{name} capital expenditures {year} AI",
                 "{name} backlog remaining performance obligations", "{name} AI revenue run rate"),
        domains=FINANCIAL_DOMAINS + ("theinformation.com", "datacenterdynamics.com", "geekwire.com", "theverge.com"),
        data_fields=("free_cashflow_ttm_usd", "operating_margin_ttm_pct", "revenue_growth_yoy_pct"),
    ),
    Playbook(
        key="ai_software", label="AI — software and data platforms", ai=True,
        tickers=("PLTR", "SNOW", "NOW", "CRM", "ADBE", "DDOG", "MDB", "AI", "PATH", "SOUN", "CRWD", "PANW", "ZS",
                 "NET", "INTU", "WDAY", "TEAM", "APP", "TEM", "IOT", "ESTC", "CFLT", "GTLB", "S"),
        industries=("software - infrastructure", "software - application"), needs_ai=True,
        focus=(
            ("Growth and guidance", "Revenue growth and full-year guidance vs. consensus; accelerating or slowing?"),
            ("AI monetization", "AI products (agents, copilots, platforms), adoption (customers, usage) and whether "
                                "they bring separate revenue or higher prices."),
            ("Demand and retention", "RPO / cRPO, billings, net revenue retention (NRR) and new large customers."),
            ("Profitability", "Operating margin, free cash flow, the rule of 40 and stock-based compensation (SBC)."),
            ("Competition and disruption", "The risk that general AI models or rivals replace the product; pricing "
                                           "pressure."),
        ),
        kpis=("RPO / cRPO", "net revenue retention (NRR)", "AI revenue or customers", "free cash flow and SBC"),
        risks=("generative AI cannibalizes the product", "slower IT budgets", "high SBC / dilution (owner_earnings in the verified data)",
               "a valuation that assumes sustained growth"),
        queries=("{name} AI revenue customers guidance", "{name} remaining performance obligations growth",
                 "{name} AI agents adoption pricing", "{name} net revenue retention"),
        domains=FINANCIAL_DOMAINS + ("theinformation.com", "techcrunch.com", "siliconangle.com", "venturebeat.com",
                                     "diginomica.com"),
        data_fields=("sbc_pct_revenue", "fcf_margin_pct", "revenue_growth_yoy_pct", "shares_change_pct"),
    ),
    Playbook(
        key="tech", label="Technology (hardware, semiconductors, internet)",
        sectors=("technology", "communication services"),
        focus=(
            ("Growth and guidance", "Growth by segment and guidance vs. consensus."),
            ("Products and cycle", "The product cycle, launches and market share."),
            ("Margins", "Margin trend and product mix."),
            ("Competition and regulation", "Competitive pressure, regulation and tariffs."),
        ),
        kpis=("revenue by segment", "guidance", "gross margin", "users / units sold"),
        risks=("cyclicality", "competition", "tariffs and regulation", "dependence on one product"),
        queries=("{name} earnings guidance outlook", "{name} segment revenue growth", "{name} competition market share"),
        domains=FINANCIAL_DOMAINS + ("theverge.com", "techcrunch.com", "tomshardware.com", "theregister.com"),
    ),
    Playbook(
        key="financials", label="Financials (banks, insurance, payments)", sectors=("financial services",),
        focus=(
            ("Interest income", "Net interest margin (NIM), deposit and loan growth."),
            ("Credit quality", "Non-performing loans, provisions, commercial real estate exposure."),
            ("Capital and returns", "CET1, buybacks and dividends, ROE / ROTE."),
            ("Fees and segments", "Fee income (investment banking, trading, payments)."),
        ),
        kpis=("NIM", "provisions / non-performing loans", "CET1", "ROTE"),
        risks=("falling rates compress NIM", "credit deterioration", "capital regulation", "deposit flight"),
        queries=("{name} net interest income guidance", "{name} credit quality provisions", "{name} capital CET1 buyback"),
        domains=FINANCIAL_DOMAINS + ("americanbanker.com", "federalreserve.gov"),
    ),
    Playbook(
        key="healthcare", label="Healthcare (pharma, biotech, devices)", sectors=("healthcare",),
        focus=(
            ("Pipeline", "Key clinical trials, recent results and the next readout dates."),
            ("Approvals and calendar", "PDUFA dates, FDA / EMA decisions and product launches."),
            ("Core products", "Growth of the core products and patent expirations (patent cliff)."),
            ("Pricing and regulation", "Pricing pressure (IRA, Medicare negotiations) and reimbursement."),
        ),
        kpis=("sales of core products", "readout / PDUFA dates", "guidance", "R&D spending"),
        risks=("a failed clinical trial", "patent expirations", "pricing pressure", "litigation"),
        queries=("{name} phase 3 trial results {year}", "{name} FDA approval PDUFA", "{name} guidance sales growth"),
        domains=FINANCIAL_DOMAINS + ("fiercebiotech.com", "fiercepharma.com", "statnews.com", "biopharmadive.com",
                                     "fda.gov"),
    ),
    Playbook(
        key="energy", label="Energy (oil, gas)", sectors=("energy",),
        focus=(
            ("Production", "Volumes produced and production guidance."),
            ("Prices and costs", "Realized prices, breakeven price and unit costs."),
            ("Capex and shareholder returns", "Capex, dividends and buybacks; capital discipline."),
            ("Reserves and projects", "Reserves, new projects and acquisitions."),
        ),
        kpis=("production (boe/d)", "realized price", "breakeven", "free cash flow"),
        risks=("falling oil / gas prices", "cost overruns", "environmental regulation"),
        queries=("{name} production guidance {year}", "{name} capex dividend buyback", "{name} realized prices breakeven"),
        domains=FINANCIAL_DOMAINS + ("oilprice.com", "eia.gov", "rigzone.com"),
    ),
    Playbook(
        key="consumer", label="Consumer (retail, goods, autos)", sectors=("consumer cyclical", "consumer defensive"),
        focus=(
            ("Comparable sales", "Same-store sales, traffic vs. average ticket."),
            ("Margins and costs", "Gross margin, labor and freight costs, promotions."),
            ("Inventory", "Inventory levels vs. sales."),
            ("Consumer and tariffs", "Consumer health, tariffs and guidance."),
        ),
        kpis=("comparable sales", "gross margin", "inventory", "guidance"),
        risks=("weaker consumer spending", "tariffs", "excess inventory", "price competition"),
        queries=("{name} comparable sales guidance", "{name} margins tariffs", "{name} consumer demand outlook"),
        domains=FINANCIAL_DOMAINS + ("retaildive.com", "fooddive.com"),
    ),
    Playbook(
        key="industrials", label="Industrials (equipment, aerospace, transport)", sectors=("industrials",),
        focus=(
            ("Orders and backlog", "Backlog, new orders (book-to-bill) and guidance."),
            ("End markets", "Which end markets are growing or shrinking (including data centers, defense, aviation)."),
            ("Margins", "Margins, pricing and material costs."),
            ("Supply chain", "Supply bottlenecks and tariffs."),
        ),
        kpis=("backlog", "book-to-bill", "operating margin", "guidance"),
        risks=("economic cycle", "tariffs and costs", "delivery delays", "customer concentration"),
        queries=("{name} backlog orders guidance", "{name} end markets outlook {year}", "{name} margins tariffs supply chain"),
        domains=FINANCIAL_DOMAINS + ("supplychaindive.com", "industryweek.com", "aviationweek.com"),
    ),
    Playbook(
        key="utilities_re", label="Utilities and real estate", sectors=("utilities", "real estate"),
        focus=(
            ("Regulated growth / rents", "Regulated rate base or rent growth and occupancy."),
            ("New demand", "New demand (including data centers) and investment projects."),
            ("Financing", "Cost of debt, refinancing and equity issuance."),
            ("Dividend", "Dividend sustainability (FFO / payout)."),
        ),
        kpis=("rate base / FFO", "occupancy", "average cost of debt", "payout"),
        risks=("higher interest rates", "rate regulation", "refinancing", "oversupply"),
        queries=("{name} guidance rate base data center demand", "{name} FFO occupancy outlook", "{name} debt refinancing"),
        domains=FINANCIAL_DOMAINS + ("utilitydive.com", "reit.com", "globest.com"),
    ),
)

DEFAULT_PLAYBOOK = Playbook(
    key="general", label="General",
    focus=(
        ("Growth and guidance", "Growth pace and guidance vs. consensus."),
        ("Margins", "Margin trend."),
        ("Competitive position", "Competitive advantages and competition."),
        ("Specific risks", "Risks specific to the business."),
    ),
    kpis=("revenue", "guidance", "margins"),
    risks=("competition", "economic cycle", "regulation"),
    queries=("{name} earnings guidance outlook", "{name} competition market share"),
    domains=FINANCIAL_DOMAINS,
)

_BY_KEY = {p.key: p for p in PLAYBOOKS + (DEFAULT_PLAYBOOK,)}


def get_playbook(key: str | None) -> Playbook | None:
    return _BY_KEY.get((key or "").strip().lower())


def playbook_choices() -> list[dict[str, str]]:
    return [{"key": p.key, "label": p.label} for p in PLAYBOOKS + (DEFAULT_PLAYBOOK,)]


def mentions_ai(text: str | None) -> bool:
    if not text:
        return False
    lower = text.lower()
    return any(word in lower for word in AI_WORDS) or bool(_AI_TOKEN_RE.search(text))


def detect_playbook(symbol: str, profile: dict[str, Any]) -> Playbook:
    """Symbol (AI lists) → industry (+ AI in the description, where it matters) → sector → general."""
    symbol = (symbol or "").upper()
    for playbook in PLAYBOOKS:
        if symbol in playbook.tickers:
            return playbook
    industry = (profile.get("industry") or "").strip().lower()
    sector = (profile.get("sector") or "").strip().lower()
    is_ai = mentions_ai(profile.get("summary"))
    for playbook in PLAYBOOKS:
        if industry and industry in playbook.industries and (is_ai or not playbook.needs_ai):
            return playbook
    for playbook in PLAYBOOKS:
        if sector and sector in playbook.sectors:
            return playbook
    return DEFAULT_PLAYBOOK


def resolve_playbook(symbol: str, profile: dict[str, Any], override: str | None = None) -> tuple[Playbook, bool]:
    """(profile, chosen_automatically). An unknown `override` or "auto" means automatic detection."""
    chosen = get_playbook(override) if override and override != "auto" else None
    return (chosen, False) if chosen else (detect_playbook(symbol, profile), True)


def seed_queries(playbook: Playbook, name: str, symbol: str, year: int) -> list[str]:
    return [q.format(name=name or symbol, symbol=symbol, year=year) for q in playbook.queries]


def sector_section(playbook: Playbook) -> str:
    """The "sector profile" section of the report prompt (the same for the local model and Gemini)."""
    themes = "\n".join(f"- {theme}: {question}" for theme, question in playbook.focus)
    lines = [
        f"### 1b. SECTOR PROFILE: {playbook.label}",
        'The report has a "sector" section with one item for EACH theme below, in this order (if the sources do '
        "not cover a theme, say it is not available in the sources and what should be checked):",
        themes,
        f"Sector KPIs to track: {', '.join(playbook.kpis)}.",
        f"Typical risks to check: {', '.join(playbook.risks)}.",
    ]
    if playbook.data_fields:
        lines.append(f"Section 1 fields that matter most here: {', '.join(playbook.data_fields)}.")
    lines.extend(playbook.notes)
    return "\n".join(lines)


def search_hints(playbook: Playbook, name: str, symbol: str, year: int) -> str:
    """Where and what to search (for Gemini with Google Search and for the local model with tools)."""
    queries = "; ".join(f'"{q}"' for q in seed_queries(playbook, name, symbol, year))
    specialist = [d for d in playbook.domains if d not in FINANCIAL_DOMAINS]
    hints = [f"Useful searches: {queries}."]
    if specialist:
        hints.append(f"Specialist sources for this sector: {', '.join(specialist)}.")
    return "\n".join(hints)
