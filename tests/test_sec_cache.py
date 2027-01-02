"""SEC client (WP-02, defect F-11): one pooled HTTP client, retries on 429/5xx/timeouts, a disk cache under a temp
folder (company_tickers 7 days, submissions 6 hours, companyfacts 24 hours, parsed Form 4 forever) and one download
when two threads ask for the same submissions at once. No network: httpx.MockTransport."""

from __future__ import annotations

import json
import os
import threading
import time

import httpx
import pytest

from app.services import sec_cache, sec_client
from app.services.analysis import insiders
from app.services.sec_client import SecClient

CIK = 1730168
SUBMISSIONS = {"cik": str(CIK), "filings": {"recent": {"form": ["4"], "filingDate": ["2026-09-25"],
                                                      "accessionNumber": ["0001-26-000001"],
                                                      "primaryDocument": ["xslF345X06/form4.xml"]}}}


@pytest.fixture()
def cache(tmp_path):
    return sec_cache.SecDiskCache(tmp_path / "sec")


def _client(cache, handler, sleeps=None):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return SecClient("contact@example.com", cache=cache, http=http,
                     sleep=(sleeps.append if sleeps is not None else (lambda s: None)))


def test_submissions_are_read_from_disk_the_second_time(cache):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json=SUBMISSIONS)

    assert _client(cache, handler).submissions(CIK) == SUBMISSIONS
    assert _client(cache, handler).submissions(CIK) == SUBMISSIONS  # another client, same disk
    assert calls == [f"https://data.sec.gov/submissions/CIK{CIK:010d}.json"]
    assert (cache.root / "submissions" / f"CIK{CIK:010d}.json").exists()


def test_two_threads_asking_for_the_same_submissions_make_one_request(cache):
    calls = []

    def handler(request):
        calls.append(1)
        time.sleep(0.2)  # the second thread arrives while the first downloads
        return httpx.Response(200, json=SUBMISSIONS)

    client = _client(cache, handler)
    results = []
    threads = [threading.Thread(target=lambda: results.append(client.submissions(CIK))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert results == [SUBMISSIONS, SUBMISSIONS]
    assert len(calls) == 1


def test_stale_submissions_are_downloaded_again(cache):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=SUBMISSIONS)

    client = _client(cache, handler)
    client.submissions(CIK)
    path = cache.root / "submissions" / f"CIK{CIK:010d}.json"
    old = time.time() - 7 * 3600
    os.utime(path, (old, old))
    client.submissions(CIK)
    assert len(calls) == 2
    client.submissions(CIK, max_age_hours=24)  # a longer allowance accepts the copy just written
    assert len(calls) == 2


def test_company_tickers_and_facts_are_cached(cache, monkeypatch):
    monkeypatch.setattr(sec_client, "_ticker_map", None)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json={"0": {"ticker": "AVGO", "cik_str": CIK, "title": "Broadcom"}})
        return httpx.Response(200, json={"facts": {}})

    assert _client(cache, handler).cik_for("avgo") == CIK
    monkeypatch.setattr(sec_client, "_ticker_map", None)  # a restart: the memory map is gone, the disk copy is not
    assert _client(cache, handler).cik_for("AVGO") == CIK
    _client(cache, handler).company_facts(CIK)
    _client(cache, handler).company_facts(CIK)
    assert calls == ["/files/company_tickers.json", f"/api/xbrl/companyfacts/CIK{CIK:010d}.json"]


def test_retries_on_429_and_503_with_backoff(cache):
    answers = [httpx.Response(429), httpx.Response(503), httpx.Response(200, json=SUBMISSIONS)]
    sleeps: list[float] = []
    client = _client(cache, lambda request: answers.pop(0), sleeps)
    assert client.submissions(CIK) == SUBMISSIONS
    assert sleeps == [1, 3]


def test_retries_on_timeout_then_gives_up(cache):
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    sleeps: list[float] = []
    with pytest.raises(httpx.TimeoutException):
        _client(cache, handler, sleeps).company_facts(CIK)
    assert sleeps == [1, 3, 8] and len(calls) == 4


def test_not_found_is_not_retried(cache):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(httpx.HTTPStatusError):
        _client(cache, handler).company_facts(CIK)
    assert len(calls) == 1


def test_clients_share_one_pooled_connection_per_contact():
    a, b = SecClient("contact@example.com"), SecClient("contact@example.com")
    assert a.http is b.http
    assert SecClient("other@example.com").http is not a.http


def test_cache_can_be_disabled(tmp_path):
    off = sec_cache.SecDiskCache(tmp_path / "off", enabled=False)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=SUBMISSIONS)

    _client(off, handler).submissions(CIK)
    _client(off, handler).submissions(CIK)
    assert len(calls) == 2 and not (tmp_path / "off").exists()


def test_a_corrupt_cache_file_is_downloaded_again(cache):
    path = cache.root / "submissions" / f"CIK{CIK:010d}.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert _client(cache, lambda request: httpx.Response(200, json=SUBMISSIONS)).submissions(CIK) == SUBMISSIONS
    assert json.loads(path.read_text(encoding="utf-8")) == SUBMISSIONS


# ── Safe writes on Windows (WP-07B, defect D-04) ─────────────────────────────

def _temporary_files(cache) -> list[str]:
    return [p.name for p in cache.root.rglob(".tmp-*")]


def test_a_value_that_cannot_be_serialised_leaves_no_temporary_file(cache):
    cache.write("submissions", "K", {"ok": 1})
    circular: dict = {}
    circular["self"] = circular
    with pytest.raises(ValueError):
        cache.write("submissions", "K", circular)
    assert _temporary_files(cache) == []
    assert cache.read("submissions", "K") == {"ok": 1}  # the previous copy is untouched


@pytest.mark.parametrize("error", [PermissionError(13, "in use"), OSError(28, "No space left on device")])
def test_a_failed_replace_leaves_no_temporary_file(cache, monkeypatch, error):
    def replace(src, dst):
        raise error

    monkeypatch.setattr(sec_cache.os, "replace", replace)
    monkeypatch.setattr(sec_cache.time, "sleep", lambda s: None)
    cache.write("submissions", "K", {"ok": 1})  # logged, not raised: the analysis goes on
    assert _temporary_files(cache) == [] and cache.read("submissions", "K") is None


def test_a_replace_refused_for_a_moment_is_retried(cache, monkeypatch):
    """Windows refuses to replace a file another process (the CLI, an antivirus) holds open for a moment."""
    real_replace, attempts = os.replace, []

    def replace(src, dst):
        attempts.append(1)
        if len(attempts) < 3:
            raise PermissionError(13, "in use")
        real_replace(src, dst)

    monkeypatch.setattr(sec_cache.os, "replace", replace)
    monkeypatch.setattr(sec_cache.time, "sleep", lambda s: None)
    cache.write("submissions", "K", {"ok": 1})
    assert len(attempts) == 3 and cache.read("submissions", "K") == {"ok": 1} and _temporary_files(cache) == []


def test_concurrent_reads_and_writes_of_one_key(cache, caplog):
    """Threads on the same key: no PermissionError (it would be logged as a failed write / unreadable file), no lost
    write, no half-read JSON."""
    caplog.set_level("INFO", logger=sec_cache.logger.name)
    filler = list(range(2000))
    cache.write("submissions", "K", {"n": 0, "filler": filler})
    problems: list = []
    barrier = threading.Barrier(8)

    def work(index):
        try:
            barrier.wait()
            for n in range(60):
                if index % 2:
                    cache.write("submissions", "K", {"n": n, "filler": filler})
                else:
                    value = cache.read("submissions", "K")
                    if value is None or value["filler"] != filler:
                        problems.append(value)
        except Exception as exc:
            problems.append(exc)

    threads = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not any(t.is_alive() for t in threads), "deadlock"
    assert problems == [] and [r.message for r in caplog.records] == [] and _temporary_files(cache) == []


def test_a_stored_value_is_read_while_another_thread_downloads_the_key(cache):
    """The file lock is held only for the file: a reader never waits for someone else's download."""
    cache.write("submissions", "K", {"n": 1})
    downloading, release = threading.Event(), threading.Event()

    def fetch():
        downloading.set()
        release.wait(10)
        return {"n": 2}

    refresher = threading.Thread(target=lambda: cache.get_or_fetch("submissions", "K", fetch, max_age=-1), daemon=True)
    refresher.start()
    assert downloading.wait(10)
    seen: list = []
    reader = threading.Thread(target=lambda: seen.append(cache.read("submissions", "K")), daemon=True)
    reader.start()
    reader.join(5)
    assert seen == [{"n": 1}]
    release.set()
    refresher.join(10)
    assert cache.read("submissions", "K") == {"n": 2}


# ── Form 4: parsed once, then from disk (filed forms never change) ───────────

FORM4 = """<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerCik>0001730168</issuerCik><issuerTradingSymbol>AVGO</issuerTradingSymbol></issuer>
  <reportingOwner><reportingOwnerId><rptOwnerName>Doe Jane</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CFO</officerTitle></reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable><nonDerivativeTransaction>
    <transactionDate><value>2026-09-23</value></transactionDate>
    <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
    <transactionAmounts><transactionShares><value>100</value></transactionShares>
      <transactionPricePerShare><value>350</value></transactionPricePerShare>
      <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode></transactionAmounts>
    <postTransactionAmounts><sharesOwnedFollowingTransaction><value>900</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
  </nonDerivativeTransaction></nonDerivativeTable>
</ownershipDocument>"""


def test_form4_is_parsed_once_then_read_from_disk(tmp_path, monkeypatch):
    disk = sec_cache.SecDiskCache(tmp_path / "sec")
    monkeypatch.setattr(sec_cache, "default_cache", lambda: disk)
    fetched = []

    class Client:
        def get_text(self, url):
            fetched.append(url)
            return FORM4

    filing = {"accession": "0001-26-000001", "xml_url": "https://www.sec.gov/x/form4.xml"}
    insiders._doc_cache.clear()
    first = insiders._load_document(Client(), filing)
    insiders._doc_cache.clear()  # a restart: memory empty, the disk copy remains
    second = insiders._load_document(Client(), filing)
    assert first == second and first is not None
    assert fetched == ["https://www.sec.gov/x/form4.xml"]
    assert (disk.root / "form4" / "0001-26-000001.json").exists()


@pytest.mark.parametrize("stored", [{"owners": [], "transactions": []}, [1, 2]])
def test_a_form4_stored_before_the_issuer_was_read_is_downloaded_once_more(tmp_path, monkeypatch, stored):
    disk = sec_cache.SecDiskCache(tmp_path / "sec")
    monkeypatch.setattr(sec_cache, "default_cache", lambda: disk)
    disk.write("form4", "0001-26-000001", stored)
    fetched = []

    class Client:
        def get_text(self, url):
            fetched.append(url)
            return FORM4

    filing = {"accession": "0001-26-000001", "xml_url": "https://www.sec.gov/x/form4.xml"}
    for _ in range(3):
        insiders._doc_cache.clear()  # a restart each time
        assert insiders._load_document(Client(), filing)["issuer_cik"] == 1730168
    assert len(fetched) == 1 and disk.read("form4", "0001-26-000001")["issuer_symbol"] == "AVGO"


def test_a_form4_without_an_issuer_is_not_downloaded_again(tmp_path, monkeypatch):
    disk = sec_cache.SecDiskCache(tmp_path / "sec")
    monkeypatch.setattr(sec_cache, "default_cache", lambda: disk)
    stored = {"owners": [], "transactions": [], "holdings": [], "issuer_cik": None, "issuer_symbol": None}
    disk.write("form4", "0001-26-000001", stored)
    insiders._doc_cache.clear()
    assert insiders._load_document(None, {"accession": "0001-26-000001", "xml_url": "x"}) == stored


def test_an_old_form4_that_cannot_be_downloaded_counts_as_failed_and_stays_on_disk(tmp_path, monkeypatch):
    disk = sec_cache.SecDiskCache(tmp_path / "sec")
    monkeypatch.setattr(sec_cache, "default_cache", lambda: disk)
    disk.write("form4", "0001-26-000001", {"owners": []})

    class Down:
        def get_text(self, url):
            raise RuntimeError("503")

    insiders._doc_cache.clear()
    assert insiders._load_document(Down(), {"accession": "0001-26-000001", "xml_url": "x"}) is None
    assert disk.read("form4", "0001-26-000001") == {"owners": []}


# ── Freshness for the analysis (P1): the cache must not hide a filing made today ──

def test_company_facts_are_downloaded_again_after_a_newer_periodic_filing(cache):
    from datetime import datetime, timedelta, timezone

    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"facts": {"n": len(calls)}})

    client = _client(cache, handler)
    client.company_facts(CIK)
    accepted_after = datetime.now(tz=timezone.utc) + timedelta(minutes=5)  # a 10-Q accepted after the copy
    assert client.company_facts(CIK, not_before=accepted_after) == {"facts": {"n": 2}}
    accepted_before = datetime.now(tz=timezone.utc) - timedelta(days=30)
    assert client.company_facts(CIK, not_before=accepted_before) == {"facts": {"n": 2}}
    assert len(calls) == 2


def test_latest_periodic_acceptance():
    from app.services.analysis.sec_edgar import latest_periodic_acceptance

    submissions = {"filings": {"recent": {
        "form": ["8-K", "10-Q", "4", "10-K"],
        "acceptanceDateTime": ["2026-11-20T16:05:00.000Z", "2026-11-19T20:01:02.000Z", "2026-11-21T10:00:00.000Z",
                               "2026-02-01T12:00:00.000Z"]}}}
    assert latest_periodic_acceptance(submissions).isoformat() == "2026-11-19T20:01:02+00:00"
    assert latest_periodic_acceptance({}) is None


def test_the_analysis_asks_for_fresh_submissions(monkeypatch):
    from app.services.analysis import sec_edgar

    seen = {}

    class Client:
        def __init__(self, email):
            pass

        def cik_for(self, symbol):
            return CIK

        def submissions(self, cik, max_age_hours=None):
            seen["max_age_hours"] = max_age_hours
            return SUBMISSIONS

        def company_facts(self, cik, not_before=None):
            seen["not_before"] = not_before
            return {"facts": {}}

    monkeypatch.setattr(sec_edgar, "SecClient", Client)
    sec_edgar.fetch_sec_data("AVGO", "contact@example.com", 10)
    assert seen["max_age_hours"] == sec_edgar.ANALYSIS_SUBMISSIONS_MAX_AGE_HOURS <= 0.25
    assert "not_before" in seen
