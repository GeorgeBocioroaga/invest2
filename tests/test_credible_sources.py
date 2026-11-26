"""The credible English-language sources: classification, search screening, news ranking, Gemini filtering."""

from datetime import datetime, timezone

from app.services.analysis import credible_sources as credible
from app.services.analysis import research
from app.services.analysis.news import MIN_NEWS, rank_news
from app.services.rss_news import parse_google_news, parse_yahoo


def test_classify_sites_names_and_urls():
    assert credible.classify("https://www.reuters.com/technology/x") == "press"
    assert credible.classify("Reuters") == "press" and credible.classify("The Wall Street Journal") == "press"
    assert credible.classify("www.sec.gov") == "primary" and credible.classify("businesswire.com") == "primary"
    assert credible.classify("investor.nvidia.com", company_domain="nvidia.com") == "primary"
    assert credible.classify("https://www.fool.com/investing/x") == "blocked"
    assert credible.classify("The Motley Fool") == "blocked" and credible.classify("marketbeat.com") == "blocked"
    assert credible.classify("old.reddit.com") == "blocked" and credible.classify("coindcx.com") == "blocked"
    assert credible.classify("semiengineering.com", specialist=("semiengineering.com",)) == "specialist"
    assert credible.classify("finance.yahoo.com") == "other" and credible.classify("") == "other"
    assert credible.classify("kucoin.com") == "blocked" and credible.classify("pmarketresearch.com") == "blocked"
    assert credible.classify("www.gartner.com") == "press" and credible.classify("omdia.tech.informa.com") == "press"


def test_screen_drops_blocked_and_keeps_other_only_when_credible_are_few():
    rows = [{"domain": "fool.com"}, {"domain": "someblog.net"}, {"domain": "cnbc.com"}, {"domain": "sec.gov"}]
    screened = credible.screen(rows)
    assert [r["domain"] for r in screened] == ["sec.gov", "cnbc.com", "someblog.net"]  # 2 credible < 3: other kept
    rows += [{"domain": "reuters.com"}]
    assert [r["domain"] for r in credible.screen(rows)] == ["sec.gov", "cnbc.com", "reuters.com"]
    assert all(r["credibility"] != "blocked" for r in credible.screen(rows))
    many_other = [{"domain": f"blog{i}.net"} for i in range(5)] + [{"domain": "cnbc.com"}]
    assert [r["domain"] for r in credible.screen(many_other)] == ["cnbc.com", "blog0.net", "blog1.net"]


def test_feeds_carry_the_publisher_site():
    google = parse_google_news("""<rss><channel><item><title>Chip stocks rise - Reuters</title>
        <link>https://news.google.com/a</link><source url="https://www.reuters.com">Reuters</source></item>
        </channel></rss>""")
    assert google[0]["domain"] == "reuters.com"
    yahoo = parse_yahoo("""<rss><channel>
        <item><title>Better buy?</title><link>https://www.fool.com/x</link></item>
        <item><title>What's ahead</title><link>https://finance.yahoo.com/markets/y</link></item></channel></rss>""")
    assert [(i["source"], i["domain"]) for i in yahoo] == [("fool.com", "fool.com"),
                                                          ("Yahoo Finance", "finance.yahoo.com")]


def test_news_drops_promotion_and_fills_with_other_only_when_needed():
    day = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    items = [
        {"title": "Is AMAT a buy now", "source": "The Motley Fool", "domain": "fool.com", "published": day},
        {"title": "Applied Materials beats estimates", "source": "Reuters", "domain": "reuters.com", "published": day},
        {"title": "AMAT gains from installed base", "source": "Yahoo Finance", "domain": "finance.yahoo.com",
         "published": day},
    ]
    ranked = rank_news(items)
    assert [i["source"] for i in ranked] == ["Reuters", "Yahoo Finance"]  # few credible: other fills in
    assert [i["tier"] for i in ranked] == [1, 3]
    titles = ["Applied Materials raises guidance", "Chip equipment demand slows in China", "Export rules hit toolmakers",
              "CEO talks about artificial intelligence orders", "Wafer fab spending outlook improves",
              "Analysts lift price targets", "Memory makers boost capex plans", "Foundry backlog strengthens"]
    many = [{"title": t, "source": "CNBC", "domain": "cnbc.com", "published": day} for t in titles[:MIN_NEWS]]
    ranked = rank_news(many + items)
    assert len(ranked) == MIN_NEWS + 1 and all(i["tier"] == 1 for i in ranked)  # enough credible: no other


def test_gemini_prompt_and_blocked_values():
    rule = research.sources_rule()
    assert "Reuters" in rule and "MarketBeat" in rule and "English" in rule
    data = {"estimates": [{"quarter": "Q1", "revenue": 1, "source": "tipranks.com"},
                          {"quarter": "Q2", "revenue": 2, "source": "cnbc.com"}],
            "profile": [{"text": "x", "source": "Zacks"}, {"text": "y", "source": "Morningstar"}]}
    clean = research.drop_blocked(data)
    assert [e["quarter"] for e in clean["estimates"]] == ["Q2"] and [p["text"] for p in clean["profile"]] == ["y"]


def test_local_research_screens_results_and_refuses_blocked_pages():
    from app.services.analysis import web_research
    from app.services.analysis.sectors import detect_playbook

    playbook = detect_playbook("AMAT", {"industry": "Semiconductor Equipment & Materials", "sector": "Technology"})
    log = []
    search = lambda query, n, preferred: [  # noqa: E731
        {"title": "Buy AMAT", "url": "https://www.fool.com/a", "snippet": "", "domain": "fool.com"},
        {"title": "AMAT results", "url": "https://www.reuters.com/b", "snippet": "", "domain": "reuters.com"},
        {"title": "AMAT blog", "url": "https://blog.example.net/c", "snippet": "", "domain": "blog.example.net"},
    ]
    tools = web_research._Tools(web_research.SourceBook(), playbook, log, search=search,
                                reader=lambda url, n: {"title": "t", "url": url, "text": "AMAT"})
    out = tools.run("search_web", {"query": "AMAT earnings"})
    assert "fool.com" not in out and "reuters.com" in out
    items = list(tools.book.items.values())
    assert [i["domain"] for i in items] == ["reuters.com", "blog.example.net"]
    assert [i["trusted"] for i in items] == [True, False]
    refused = tools.run("read_page", {"source": "https://www.marketbeat.com/stocks/AMAT"})
    assert "not a credible source" in refused and log[-1]["error"] == "not a credible source"
