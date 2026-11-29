import json

import pytest
from agno.exceptions import RetryAgentRun
from app.skills.tools.web import (
    ExtractionBatch,
    WebExtraction,
    WebSearch,
    WeightedWebSearchTool,
)


def test_search_output_preserves_evidence_and_omits_provider_score(monkeypatch):
    hits = [
        WebSearch(
            title="Quarterly results",
            url="https://example.com/results",
            published_date="1 day ago",
            snippet="Revenue was \u20b9100 crore.\nGrowth was 10%.",
            score=0.9,
        ),
        WebSearch(title="Annual report", url="https://example.com/report"),
    ]
    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda *a, **k: [lambda q: hits]
    )

    output = WeightedWebSearchTool().search_web("quarterly results")

    assert isinstance(output, str)
    assert "\u20b9" in output
    assert json.loads(output) == {
        "query": "quarterly results",
        "results": [
            {
                "rank": 1,
                "title": hits[0].title,
                "url": hits[0].url,
                "published_date": "1 day ago",
                "snippet": hits[0].snippet,
            },
            {"rank": 2, "title": hits[1].title, "url": hits[1].url},
        ],
    }


def test_search_output_bounds_snippets_without_mutating_hits():
    hit = WebSearch(title="Report", url="https://example.com", snippet="abcdefghijk")
    tool = WeightedWebSearchTool(max_results=1, max_snippet_chars=10)

    output = json.loads(tool._format_search_hits([hit, hit], query="report"))

    assert len(output["results"]) == 1
    assert output["results"][0]["snippet"] == "abcdefghij"
    assert output["results"][0]["snippet_truncated"] is True
    assert hit.snippet == "abcdefghijk"


def test_exact_snippet_limit_is_not_marked_truncated():
    tool = WeightedWebSearchTool(max_snippet_chars=3)
    hit = WebSearch(title="Report", url="https://example.com", snippet="abc")

    result = json.loads(tool._format_search_hits([hit], query="report"))["results"][0]

    assert result["snippet"] == "abc"
    assert "snippet_truncated" not in result


def test_typed_search_preserves_full_snippet_and_score(monkeypatch):
    hit = WebSearch(
        title="Report", url="https://example.com", snippet="abcdef", score=0.9
    )
    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda *a, **k: [lambda q: [hit, hit]]
    )

    output = WeightedWebSearchTool(
        search_return_as_str=False, max_results=1, max_snippet_chars=3
    ).search_web("report")

    assert output == [hit]
    assert output[0] is hit
    assert output[0].snippet == "abcdef"
    assert output[0].score == 0.9


def test_empty_search_still_raises_retry(monkeypatch):
    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda *a, **k: [lambda q: []]
    )

    with pytest.raises(RetryAgentRun, match="Could not complete web search"):
        WeightedWebSearchTool().search_web("report")


@pytest.mark.parametrize("kwargs", [{"max_results": 0}, {"max_snippet_chars": 0}])
def test_invalid_output_limits(kwargs):
    with pytest.raises(ValueError, match="must be at least 1"):
        WeightedWebSearchTool(**kwargs)


def test_extraction_json_preserves_metadata_and_bounds_content():
    batch = ExtractionBatch(
        results=[
            WebExtraction(
                url="https://example.com/a", title="Results", content="\u20b912345"
            ),
            WebExtraction(url="https://example.com/b", content="abcdef"),
            WebExtraction(url="https://example.com/c", content="abcdef"),
        ]
    )
    tool = WeightedWebSearchTool(max_content_chars=4, max_total_content_chars=6)

    output = tool._format_extract_results(batch)
    results = json.loads(output)["results"]

    assert "\u20b9" in output
    assert results[0]["title"] == "Results"
    assert [r["content"] for r in results] == ["\u20b9123", "ab", ""]
    assert all(r["truncated"] for r in results)
    assert "title" not in results[1]
    assert batch.results[0].content == "\u20b912345"


def test_extraction_falls_back_per_url_and_returns_full_typed_content(monkeypatch):
    calls = []

    def empty(self, url):
        calls.append(("empty", url))
        return [WebExtraction(content="  ")]

    def failing(self, url):
        calls.append(("failing", url))
        raise RuntimeError("provider unavailable")

    def success(self, url):
        calls.append(("success", url))
        if url.endswith("/bad"):
            return []
        return [WebExtraction(url="https://example.com/final", content="abcdef")]

    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda population, **k: [population[0]]
    )
    monkeypatch.setattr(WeightedWebSearchTool, "_extract_trafilatura", empty)
    monkeypatch.setattr(WeightedWebSearchTool, "_extract_tinyfish", failing)
    for name in ("_extract_jina", "_extract_firecrawl", "_extract_tavily"):
        monkeypatch.setattr(
            WeightedWebSearchTool, name, lambda self, url: success(self, url)
        )

    batch = WeightedWebSearchTool(
        extract_return_as_str=False, max_content_chars=2
    ).extract_web([
        " https://example.com/good ",
        "https://example.com/bad",
        "https://example.com/good",
    ])

    assert isinstance(batch, ExtractionBatch)
    assert len(batch.results) == 1
    assert batch.results[0].content == "abcdef"
    assert batch.results[0].requested_url == "https://example.com/good"
    assert batch.results[0].url == "https://example.com/final"
    assert batch.results[0].retrieved_at.utcoffset().total_seconds() == 0
    assert [e.requested_url for e in batch.errors] == ["https://example.com/bad"]
    assert len(calls) == 8


def test_single_url_extraction_json(monkeypatch):
    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda population, **k: [population[0]]
    )
    monkeypatch.setattr(
        WeightedWebSearchTool,
        "_extract_trafilatura",
        lambda self, url: [WebExtraction(content="abc")],
    )

    output = json.loads(WeightedWebSearchTool().extract_web("https://example.com"))

    assert output["errors"] == []
    assert output["results"][0]["url"] == "https://example.com"
    assert output["results"][0]["truncated"] is False


def test_all_extraction_providers_exhausted_once(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda population, **k: [population[0]]
    )
    for name in (
        "_extract_trafilatura",
        "_extract_tinyfish",
        "_extract_jina",
        "_extract_firecrawl",
        "_extract_tavily",
    ):

        def empty(self, url, provider=name):
            calls.append(provider)
            return []

        monkeypatch.setattr(WeightedWebSearchTool, name, empty)

    output = json.loads(WeightedWebSearchTool().extract_web("https://example.com"))

    assert len(calls) == len(set(calls)) == 5
    assert output["results"] == []
    assert output["errors"][0]["requested_url"] == "https://example.com"


@pytest.mark.parametrize("urls", [[], "  ", [" "]])
def test_empty_extraction_input(urls):
    with pytest.raises(ValueError, match="nonempty URL"):
        WeightedWebSearchTool().extract_web(urls)


@pytest.mark.parametrize(
    "domain",
    ["facebook.com", "instagram.com", "twitter.com", "youtube.com", "reddit.com"],
)
def test_extraction_rejects_excluded_domain(domain):
    with pytest.raises(
        RetryAgentRun,
        match=f"provided {domain} social media domain/url is not supported",
    ):
        WeightedWebSearchTool().extract_web(f"https://{domain}/some-page")


def test_extraction_rejects_excluded_domain_in_list(monkeypatch):
    monkeypatch.setattr(
        "app.skills.tools.web.random.choices", lambda population, **k: [population[0]]
    )
    monkeypatch.setattr(
        WeightedWebSearchTool,
        "_extract_trafilatura",
        lambda self, url: [WebExtraction(content="abc")],
    )

    with pytest.raises(
        RetryAgentRun,
        match="provided twitter.com social media domain/url is not supported",
    ):
        WeightedWebSearchTool().extract_web([
            "https://example.com/good",
            "https://twitter.com/bad",
        ])


@pytest.mark.parametrize(
    "kwargs", [{"max_content_chars": 0}, {"max_total_content_chars": 0}]
)
def test_invalid_extraction_limits(kwargs):
    with pytest.raises(ValueError, match="at least 1"):
        WeightedWebSearchTool(**kwargs)


def test_trafilatura_single_url_and_metadata(monkeypatch):
    calls = []

    def fetch(url):
        calls.append(url)
        return "<html>example</html>"

    monkeypatch.setattr("app.skills.tools.web.fetch_url", fetch)
    monkeypatch.setattr(
        "app.skills.tools.web.extract",
        lambda *a, **k: json.dumps({
            "title": "Results",
            "text": "Revenue increased",
            "date": "2026-11-10",
        }),
    )

    results = WeightedWebSearchTool()._extract_trafilatura("https://example.com")

    assert calls == ["https://example.com"]
    assert results[0].title == "Results"
    assert results[0].published_date == "2026-11-10"
    assert results[0].content_format == "text"


def test_jina_requests_reader_service(monkeypatch):
    import httpx2

    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(
            200,
            json={
                "data": {
                    "url": "https://example.com/final",
                    "title": "Report",
                    "content": "# Report",
                }
            },
        )

    client_class = httpx2.Client
    monkeypatch.setattr(
        "app.skills.tools.web.httpx2.Client",
        lambda **kwargs: client_class(
            **kwargs, transport=httpx2.MockTransport(respond)
        ),
    )

    result = WeightedWebSearchTool()._extract_jina("https://example.com/report")[0]

    assert str(requests[0].url) == "https://r.jina.ai/https://example.com/report"
    assert requests[0].headers["accept"] == "application/json"
    assert result.url == "https://example.com/final"
    assert result.content == "# Report"


@pytest.mark.integration
def test_live_search_web_returns_ranked_results():
    """One real search_web call against live providers (costs API quota)."""
    output = WeightedWebSearchTool(max_results=3).search_web("NSE Nifty 50")
    data = json.loads(output)

    assert data["query"] == "NSE Nifty 50"
    assert 1 <= len(data["results"]) <= 3
    assert [r["rank"] for r in data["results"]] == list(range(1, len(data["results"]) + 1))
    assert all(r.get("title") and r.get("url") for r in data["results"])


@pytest.mark.integration
def test_live_extract_web_returns_page_content():
    """One real extract_web call against a stable public page (may cost API quota)."""
    output = WeightedWebSearchTool(max_content_chars=2000).extract_web(
        "https://example.com"
    )
    data = json.loads(output)

    assert data["errors"] == []
    assert len(data["results"]) == 1
    result = data["results"][0]
    assert result.get("url")
    assert result.get("content")
    assert len(result["content"]) > 10
