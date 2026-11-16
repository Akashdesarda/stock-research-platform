import logging
import random
from typing import Literal

import httpx2
from agno.exceptions import RetryAgentRun
from agno.tools.toolkit import Toolkit
from ddgs import DDGS
from pydantic import BaseModel, Field
from stocksense.config import get_settings
from trafilatura import extract, fetch_url

logger = logging.getLogger("stocksense")
settings = get_settings()


class WebSearch(BaseModel):
    """Provider-agnostic search result used by every backend."""

    title: str
    url: str
    published_date: str | None = None
    snippet: str | None = Field(
        default=None,
        description="Provider snippet from search results content when available .",
    )
    score: float | None = Field(
        default=None,
        description="Provider relevance score when available (e.g. Tavily).",
    )


class WebExtraction(BaseModel):
    """Provider-agnostic extraction result used by every backend."""

    url: str | None = Field(
        default=None,
        description="Provider URL from extraction results when available.",
    )
    title: str | None = Field(
        default=None,
        description="Provider title from extraction results when available.",
    )
    content: str | None = Field(
        default=None,
        description="Provider content from extraction results when available.",
    )


def _as_hit(
    *,
    title: str | None,
    url: str | None,
    snippet: str | None = None,
    published_date: str | None = None,
    score: float | None = None,
) -> WebSearch | None:
    if not url:
        return None
    return WebSearch(
        title=(title or url).strip(),
        url=url.strip(),
        snippet=snippet.strip() if snippet else None,
        published_date=published_date.strip() if published_date else None,
        score=score,
    )


def _hits(
    rows: list[dict],
    *,
    snippet_key: str,
    published_key: str | None = None,
    with_score: bool = False,
    limit: int | None = None,
) -> list[WebSearch]:
    hits: list[WebSearch] = []
    for row in rows:
        hit = _as_hit(
            title=row.get("title"),
            url=row.get("url"),
            snippet=row.get(snippet_key),
            published_date=row.get(published_key) if published_key else None,
            score=row.get("score") if with_score else None,
        )
        if hit:
            hits.append(hit)
        if limit and len(hits) >= limit:
            break
    return hits


class WeightedWebSearchTool(Toolkit):
    """Toolkit for searching and extracting from a web page"""

    def __init__(
        self,
        max_results: int = 5,
        result_recency: Literal["d", "w", "m", "y"] = "y",
        **kwargs,
    ):
        self.max_results = max_results
        self.result_recency = result_recency
        self._region = "IN"
        self._language = "en"

        self._region = "IN"
        self._language = "en"

        self.tools = [self.search_web, self.extract_web]

        super().__init__(**kwargs)

    def search_web(self, query: str) -> str:
        """Search the web for the given query using a randomly weighted backend."""
        search_weights = {
            self._search_ddgs: 0.20,
            self._search_jina: 0.20,
            self._search_tinyfish: 0.20,
            self._search_tavily: 0.20,
            self._search_firecrawl: 0.20,
        }
        searchers = random.choices(
            list(search_weights.keys()),
            weights=list(search_weights.values()),
            k=5,
        )
        for searcher in searchers:
            if hits := searcher(query):
                return self._format_search_hits(hits)
        raise RetryAgentRun("Could not complete web search.")

    def extract_web(self, urls: str | list[str]):
        """Extract the content from the web page using a randomly weighted backend."""
        extract_weights = {
            self._extract_trafilatura: 0.20,
            self._extract_tinyfish: 0.20,
            self._extract_jina: 0.20,
            self._extract_firecrawl: 0.20,
            self._extract_tavily: 0.20,
        }
        extractors = random.choices(
            list(extract_weights.keys()),
            weights=list(extract_weights.values()),
            k=5,
        )
        for extractor in extractors:
            if results := extractor(urls):
                return self._format_extract_results(results)
        raise RetryAgentRun("Could not complete web extraction.")

    def _search_ddgs(self, query: str) -> list[WebSearch]:
        """Search the web for the given query using ddgs."""
        logger.debug("using ddgs for web search")
        with DDGS() as ddgs:
            raw = ddgs.text(
                query,
                region=f"{self._region}-{self._language}".lower(),
                max_results=self.max_results,
                timelimit=self.result_recency,
            )

        hits: list[WebSearch] = []
        for row in raw:
            if hit := _as_hit(
                title=row.get("title"),
                url=row.get("href") or row.get("url"),
                snippet=row.get("body") or row.get("snippet"),
                published_date=row.get("date") or row.get("published"),
            ):
                hits.append(hit)
        logger.debug("finish searching web using ddgs")
        return hits

    def _search_jina(self, query: str, purpose: str | None = None) -> list[WebSearch]:
        """Search the web for the given query using Jina."""
        logger.debug("using jina for web search")
        response = httpx2.post(
            url="https://s.jina.ai/",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {settings.ai.JINA_API_KEY}",
                "Content-Type": "application/json",
                "X-Respond-With": "no-content",
            },
            json={
                "q": query,
                "gl": self._region,
                "hl": self._language,
                "withLinksSummary": True,
                "instructions": purpose or "",
                "num": self.max_results,
                "count": self.max_results,
            },
        )
        response.raise_for_status()
        hits = _hits(
            response.json()["data"],
            snippet_key="description",
            published_key="date",
        )
        logger.debug("finish searching web using jina")
        return hits

    def _search_tinyfish(
        self, query: str, purpose: str | None = None
    ) -> list[WebSearch]:
        """Search the web for the given query using Tinyfish."""
        logger.debug("using tinyfish for web search")
        recency_minutes = {
            "d": 60 * 24,
            "w": 60 * 24 * 7,
            "m": 60 * 24 * 30,
            "y": 60 * 24 * 365,
        }
        response = httpx2.get(
            url="https://api.search.tinyfish.ai",
            headers={
                "X-API-Key": settings.ai.TINYFISH_API_KEY,
            },
            params={
                "query": query,
                "purpose": purpose or "",
                "recency_minutes": recency_minutes[self.result_recency],
                "location": self._region,
                "language": self._language,
                "exclude_domains": "facebook.com,instagram.com,twitter.com,youtube.com,reddit.com",
            },
        )
        response.raise_for_status()
        hits = _hits(
            response.json()["results"],
            snippet_key="snippet",
            published_key="date",
            limit=self.max_results,
        )
        logger.debug("finish searching web using tinyfish")
        return hits

    def _search_tavily(self, query: str, purpose: str | None = None) -> list[WebSearch]:
        """Search the web for the given query using Tavily."""
        logger.debug("using tavily for web search")
        response = httpx2.post(
            url="https://api.tavily.com/search",
            headers={
                "Authorization": f"Bearer {settings.ai.TAVILY_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "query": query,
                "search_depth": "basic",
                "max_results": self.max_results,
                "time_range": self.result_recency,
                "country": "india",
                "language": self._language,
                "filter_by_language": True,
                "include_published_date": True,
                "exclude_domains": [
                    "facebook.com",
                    "instagram.com",
                    "twitter.com",
                    "youtube.com",
                    "reddit.com",
                ],
            },
        )
        response.raise_for_status()
        hits = _hits(
            response.json()["results"],
            snippet_key="content",
            published_key="published_date",
            with_score=True,
        )
        logger.debug("finish searching web using tavily")
        return hits

    def _search_firecrawl(
        self, query: str, purpose: str | None = None
    ) -> list[WebSearch]:
        """Search the web for the given query using Firecrawl."""
        logger.debug("using firecrawl for web search")
        response = httpx2.post(
            url="https://api.firecrawl.dev/v2/search",
            headers={
                "Authorization": f"Bearer {settings.ai.FIRECRAWL_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "query": query,
                "limit": self.max_results,
                "country": self._region,
                # "language": self._language, # NOTE - currently not supported by firecrawl
                "tbs": f"qdr:{self.result_recency}",
                "excludeDomains": [
                    "facebook.com",
                    "instagram.com",
                    "twitter.com",
                    "youtube.com",
                    "reddit.com",
                ],
            },
        )
        response.raise_for_status()
        rows = response.json()["data"]["web"]
        hits: list[WebSearch] = []
        for row in rows:
            if hit := _as_hit(
                title=row.get("title"),
                url=row.get("url"),
                snippet=row.get("description") or row.get("markdown"),
                published_date=row.get("publishedTime") or row.get("date"),
            ):
                hits.append(hit)
        logger.debug("finish searching web using firecrawl")
        return hits

    def _extract_trafilatura(self, urls: str | list[str]) -> list[WebExtraction]:
        """Extract the content from the web page using trafilatura."""
        logger.debug("using trafilatura for web extraction")
        results: list[WebExtraction] = []
        if isinstance(urls, str):
            url = [urls]
        for url in urls:
            content = fetch_url(url)
            extracted = extract(
                content,
                favor_precision=True,
                include_comments=False,
                include_formatting=True,
                include_links=True,
            )
            results.append(
                WebExtraction(
                    url=url,
                    title=None,
                    content=extracted,
                )
            )

        logger.debug("finish extracting web using trafilatura")
        return results

    def _extract_tinyfish(self, urls: str | list[str]) -> list[WebExtraction]:
        """Extract the content from the web page using tinyfish."""
        logger.debug("using tinyfish for web extraction")
        if isinstance(urls, str):
            urls = [urls]
        recency_minutes = {
            "d": 60 * 24,
            "w": 60 * 24 * 7,
            "m": 60 * 24 * 30,
            "y": 60 * 24 * 365,
        }

        response = httpx2.post(
            url="https://api.fetch.tinyfish.ai",
            headers={
                "X-API-Key": settings.ai.TINYFISH_API_KEY,
            },
            json={
                "urls": urls,
                "format": "markdown",
                "include_selectors": [
                    "article",
                    ".main-content",
                    "#post-body",
                    "main",
                    ".post-content",
                    ".entry-content",
                    ".article-body",
                ],
                "exclude_selectors": [
                    "nav",
                    "footer",
                    ".sidebar",
                    "#ads",
                    ".comments",
                    ".newsletter-signup",
                ],
                "ttl": recency_minutes[self.result_recency],
            },
        )
        response.raise_for_status()
        results = response.json()
        return [
            WebExtraction(
                url=r.get("final_url") or r.get("url") or "",
                title=r.get("title") or "",
                content=r.get("text") or "",
            )
            for r in results
        ]

    def _extract_jina(self, urls: str | list[str]) -> list[WebExtraction]:
        """Extract the content from the web page using jina."""
        logger.debug("using jina for web extraction")
        results: list[WebExtraction] = []
        if isinstance(urls, str):
            urls = [urls]

        with httpx2.Client(
            base_url="https://r.jina.ai/",
            timeout=300,
            headers={
                "Authorization": f"Bearer {settings.ai.JINA_API_KEY}",
                "Content-Type": "application/json",
                "X-Engine": "browser",
                "X-Target-Selector": "article, .main-content, #post-body, main, .post-content, .entry-content, .article-body",
                "X-Remove-Selector": "nav, footer, .sidebar, #ads, .comments, .newsletter-signup",
                "X-Retain-Images": "none",
                "X-Return-Format": "markdown",
            },
        ) as client:
            for url in urls:
                response = client.get(url)
                response.raise_for_status()
                _ = response.json()["data"]
                results.append(
                    WebExtraction(
                        url=_["finalUrl"] or url,
                        title=_["title"] or "",
                        content=_["content"] or "",
                    )
                )
        logger.debug("finish extracting web using jina")
        return results

    def _extract_firecrawl(self, urls: str | list[str]) -> list[WebExtraction]:
        """Extract the content from the web page using firecrawl."""
        logger.debug("using firecrawl for web extraction")
        common_payload = {
            "formats": ["markdown"],
            "includeTags": [
                "article",
                ".main-content",
                "#post-body",
                "main",
                ".post-content",
                ".entry-content",
                ".article-body",
            ],
            "excludeTags": [
                "nav",
                "footer",
                ".sidebar",
                "#ads",
                ".comments",
                ".newsletter-signup",
            ],
        }

        with httpx2.Client(
            base_url="https://api.firecrawl.dev/v2",
            headers={
                "Authorization": f"Bearer {settings.ai.FIRECRAWL_API_KEY}",
                "Content-Type": "application/json",
            },
            timeout=6000,
        ) as client:
            if isinstance(urls, str):
                response = client.post("/scrape", json={**common_payload, "url": urls})
                response.raise_for_status()
                results = [response.json()["data"]]
            else:
                # NOTE - batch scrape initially returns the batch id which is then used to get the results
                status_response = client.post(
                    "/batch/scrape", json={**common_payload, "urls": urls}
                )
                response = client.get(
                    f"/batch/scrape/{status_response.json()['batch_id']}"
                )
                response.raise_for_status()
                results = response.json()["data"]

        logger.debug("finish extracting web using firecrawl")
        return [
            WebExtraction(
                url=r["metadata"].get("url") or r["metadata"].get("og:url") or "",
                title=r["metadata"].get("title") or r["metadata"].get("og:title") or "",
                content=r["markdown"] or "",
            )
            for r in results
        ]

    def _extract_tavily(self, urls: str | list[str]) -> list[WebExtraction]:
        """Extract the content from the web page using tavily."""
        logger.debug("using tavily for web extraction")

        response = httpx2.post(
            url="https://api.tavily.com/extract",
            headers={
                "Authorization": f"Bearer {settings.ai.TAVILY_API_KEY}",
                "Content-Type": "application/json",
            },
            json={"urls": urls, "format": "markdown"},
        )
        response.raise_for_status()

        logger.debug("finish extracting web using tavily")
        return [
            WebExtraction(
                url=r.get("url") or "",
                title=r.get("title") or "",
                content=r.get("raw_content") or "",
            )
            for r in response.json()["results"]
        ]

    def _format_search_hits(self, hits: list[WebSearch]) -> str:
        lines: list[str] = []
        lines.extend(
            hit.model_dump_json(exclude_none=True, ensure_ascii=True) for hit in hits
        )
        return "\n".join(lines)

    def _format_extract_results(self, results: list[WebExtraction]) -> str:
        lines: list[str] = []
        lines.extend(
            result.model_dump_json(exclude_none=True, ensure_ascii=True)
            for result in results
        )
        return "\n".join(lines)
