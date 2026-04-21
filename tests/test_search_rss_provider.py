# -*- coding: utf-8 -*-
"""
Unit tests for RSS news fallback provider and dimension-level provider failover.
"""

import sys
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Mock newspaper before search_service import (optional dependency)
if "newspaper" not in sys.modules:
    mock_np = MagicMock()
    mock_np.Article = MagicMock()
    mock_np.Config = MagicMock()
    sys.modules["newspaper"] = mock_np

from src.search_service import RSSNewsSearchProvider, SearchResponse, SearchResult, SearchService


def _response(results) -> SearchResponse:
    return SearchResponse(
        query="test",
        results=results,
        provider="Mock",
        success=True,
    )


def _result(title: str, published_date: str | None) -> SearchResult:
    return SearchResult(
        title=title,
        snippet="snippet",
        url=f"https://example.com/{title}",
        source="example.com",
        published_date=published_date,
    )


class RSSNewsSearchProviderTestCase(unittest.TestCase):
    def test_provider_parses_rss_items(self) -> None:
        fresh_rfc = "Tue, 21 Apr 2026 08:00:00 GMT"
        xml_text = f"""
        <rss version="2.0">
          <channel>
            <item>
              <title>Apple earnings beat</title>
              <link>https://example.com/apple</link>
              <description><![CDATA[<p>Revenue and profit both exceeded expectations.</p>]]></description>
              <pubDate>{fresh_rfc}</pubDate>
              <source>Example Wire</source>
            </item>
          </channel>
        </rss>
        """

        mock_response = MagicMock()
        mock_response.text = xml_text
        mock_response.raise_for_status.return_value = None

        with patch("src.search_service.requests.get", return_value=mock_response):
            provider = RSSNewsSearchProvider(enabled=True, timeout_seconds=5)
            response = provider.search("Apple stock latest news", max_results=3, days=3)

        self.assertTrue(response.success)
        self.assertEqual(response.provider, "RSSNews")
        self.assertEqual(len(response.results), 1)
        self.assertEqual(response.results[0].title, "Apple earnings beat")
        self.assertEqual(response.results[0].url, "https://example.com/apple")
        self.assertEqual(response.results[0].source, "Example Wire")
        self.assertIn("Revenue and profit", response.results[0].snippet)
        expected_date = datetime.fromisoformat("2026-04-21T08:00:00+00:00").astimezone().date().isoformat()
        parsed_date = SearchService._normalize_news_publish_date(response.results[0].published_date)
        self.assertEqual(parsed_date.isoformat(), expected_date)


class SearchComprehensiveIntelFailoverTestCase(unittest.TestCase):
    def test_dimension_tries_next_provider_when_first_provider_fails(self) -> None:
        fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        service = SearchService(
            bocha_keys=["dummy_key"],
            searxng_public_instances_enabled=False,
            rss_news_enabled=False,
            news_max_age_days=3,
            news_strategy_profile="short",
        )

        failing_provider = SimpleNamespace(
            is_available=True,
            name="P1",
            search=MagicMock(
                return_value=SearchResponse(
                    query="test",
                    results=[],
                    provider="P1",
                    success=False,
                    error_message="boom",
                )
            ),
        )
        succeeding_provider = SimpleNamespace(
            is_available=True,
            name="P2",
            search=MagicMock(return_value=_response([_result("fresh_news", fresh)])),
        )
        service._providers = [failing_provider, succeeding_provider]

        with patch("src.search_service.time.sleep"):
            intel = service.search_comprehensive_intel(
                stock_code="AAPL",
                stock_name="Apple",
                max_searches=1,
            )

        self.assertIn("latest_news", intel)
        self.assertEqual([item.title for item in intel["latest_news"].results], ["fresh_news"])
        failing_provider.search.assert_called_once()
        succeeding_provider.search.assert_called_once()


if __name__ == "__main__":
    unittest.main()
