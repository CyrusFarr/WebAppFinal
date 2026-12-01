from django.test import TestCase, SimpleTestCase, override_settings
from django.test import RequestFactory
from django.urls import reverse
from django.core.cache import cache
from unittest.mock import patch
from pages.services import search_stocks
from pages.views import DashboardView
import hashlib
from types import SimpleNamespace


class HomePageTests(TestCase):
    def test_home_page(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "home.html")

    def test_home_page_content(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Welcome to PortfolioIQ")


class DashboardSearchTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def get_dashboard_context(self, query):
        request = self.factory.get(reverse("dashboard"), {"q": query})
        request.user = SimpleNamespace(is_authenticated=True)
        view = DashboardView()
        view.setup(request)
        return view.get_context_data()

    def test_search_results_render_add_to_watchlist_form(self):
        request = self.factory.get(reverse("dashboard"), {"q": "Apple"})
        request.user = SimpleNamespace(is_authenticated=True)
        results = [{"ticker_code": "AAPL", "company": "Apple Inc"}]

        with (
            patch("pages.views.get_market_snapshot", return_value=[]),
            patch("pages.views.attach_asset_types", return_value=[]),
            patch("pages.views.search_stocks", return_value=results),
        ):
            response = DashboardView.as_view()(request)
            response.render()

        html = response.content.decode()
        self.assertIn("Apple Inc", html)
        self.assertIn('action="/watchlist/add/"', html)
        self.assertIn('name="symbol" value="AAPL"', html)
        self.assertIn('name="csrfmiddlewaretoken"', html)

    def test_search_query_is_trimmed_and_passed_to_service(self):
        results = [{"ticker_code": "AAPL", "company": "Apple Inc"}]
        with (
            patch("pages.views.get_market_snapshot", return_value=[]),
            patch("pages.views.attach_asset_types", return_value=[]),
            patch("pages.views.search_stocks", return_value=results) as mock_search,
        ):
            context = self.get_dashboard_context("  Apple  ")

        mock_search.assert_called_once_with("Apple")
        self.assertEqual(context["search_query"], "Apple")
        self.assertEqual(context["search_results"], results)

    def test_blank_search_does_not_call_service(self):
        with (
            patch("pages.views.get_market_snapshot", return_value=[]),
            patch("pages.views.attach_asset_types", return_value=[]),
            patch("pages.views.search_stocks") as mock_search,
        ):
            context = self.get_dashboard_context("   ")

        mock_search.assert_not_called()
        self.assertEqual(context["search_query"], "")
        self.assertEqual(context["search_results"], [])


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "stock-search-test-cache",
        }
    }
)
class StockSearchTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_empty_query(self):
        with patch("pages.services.yf.Search") as mock_search:
            result = search_stocks("")

            self.assertEqual(result, [])
            mock_search.assert_not_called()

    def test_whitespace_query(self):
        with patch("pages.services.yf.Search") as mock_search:
            result = search_stocks("   ")

            self.assertEqual(result, [])
            mock_search.assert_not_called()

    def test_successful_search(self):
        with patch("pages.services.yf.Search") as mock_Search:
            mock_Search.return_value.quotes = [
                {
                    "symbol": "AAPL",
                    "shortname": "Apple Inc",
                    "quoteType": "EQUITY",
                    "exchDisp": "NASDAQ",
                }
            ]
            result = search_stocks("Apple")

            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["ticker_code"], "AAPL")
            self.assertEqual(result[0]["company"], "Apple Inc")
            self.assertEqual(result[0]["quote_type"], "EQUITY")
            self.assertEqual(result[0]["exchange"], "NASDAQ")

            mock_Search.assert_called_once_with("Apple", max_results=10)

    def test_missing_ticker_symbol(self):
        with patch("pages.services.yf.Search") as mock_search:
            mock_search.return_value.quotes = [
                {"shortname": "Invalid Company"},
                {
                    "symbol": "AAPL",
                    "shortname": "Apple Inc",
                },
            ]

            result = search_stocks("Apple")

            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["ticker_code"], "AAPL")

    def test_cache_storage(self):
        with patch("pages.services.yf.Search") as mock_search:
            mock_search.return_value.quotes = [
                {
                    "symbol": "AAPL",
                    "shortnmae": "Apple Inc",
                }
            ]

            result = search_stocks("Apple")

            query_hash = hashlib.sha256("apple".encode()).hexdigest()
            cache_key = f"stock_search_{query_hash}"

            self.assertEqual(cache.get(cache_key), result)
            self.assertEqual(len(result), 1)

    def test_case_insensitive_cache_hit(self):
        with patch("pages.services.yf.Search") as mock_search:
            mock_search.return_value.quotes = [
                {
                    "symbol": "AAPL",
                    "shortname": "Apple Inc",
                }
            ]

            first_result = search_stocks("Apple")
            second_result = search_stocks("APPLE")

            self.assertEqual(first_result, second_result)
            mock_search.assert_called_once_with("Apple", max_results=10)

    def test_api_exception(self):
        with patch("pages.services.yf.Search") as mock_search:
            mock_search.side_effect = Exception("Network error")

            result = search_stocks("Apple")

            self.assertEqual(result, [])
            mock_search.assert_called_once_with("Apple", max_results=10)

    def test_exception_not_cached(self):
        with patch("pages.services.yf.Search") as mock_search:
            mock_search.side_effect = Exception("Network error")

            search_stocks("Apple")

            query_hash = hashlib.sha256("apple".encode()).hexdigest()
            cache_key = f"stock_search_{query_hash}"

            self.assertIsNone(cache.get(cache_key))
