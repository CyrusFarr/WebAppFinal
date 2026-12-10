from unittest.mock import patch, call
from turtle import pd
import pandas as pd
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from django.test import RequestFactory
from django.urls import reverse
from django.core.cache import cache
from pages.models import Stock, Watchlist, WatchlistItem
from pages.services import search_stocks
from pages.services import get_stock_history
from pages.views import DashboardView
import hashlib


class HomePageTests(TestCase):
    def test_home_page(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "home.html")

    def test_home_page_content(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Welcome to PortfolioIQ")


class WatchlistChartNavigationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="chart-user", password="test-password"
        )
        self.client.force_login(self.user)

    def test_dashboard_uses_requested_symbol_for_initial_chart(self):
        with (
            patch("pages.views.get_market_snapshot", return_value=[]),
            patch("pages.views.attach_asset_types", return_value=[]),
            patch("pages.views.search_stocks", return_value=[]),
        ):
            response = self.client.get(reverse("dashboard"), {"symbol": "msft"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["chart_symbol"], "MSFT")
        self.assertContains(response, 'data-initial-symbol="MSFT"')

    def test_watchlist_renders_dashboard_chart_link_for_each_stock(self):
        stock = Stock.objects.create(ticker_code="MSFT", display_name="Microsoft")
        watchlist = Watchlist.objects.create(user=self.user)
        WatchlistItem.objects.create(watchlist=watchlist, stock=stock)
        snapshot = [{"ticker_code": "MSFT", "company": "Microsoft", "error": True}]

        with (
            patch("pages.views.get_market_snapshot", return_value=snapshot),
            patch("pages.views.attach_asset_types", side_effect=lambda rows: rows),
        ):
            response = self.client.get(reverse("watchlist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'href="/dashboard/?symbol=MSFT&amp;reset_chart=1"',
        )
        self.assertContains(response, 'href="/dashboard/?compare_symbol=MSFT"')


class DashboardSearchTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = get_user_model().objects.create_user(
            username="dashboard-test-user", password="test-password"
        )

    def get_dashboard_context(self, query):
        request = self.factory.get(reverse("dashboard"), {"q": query})
        request.user = self.user
        view = DashboardView()
        view.setup(request)
        return view.get_context_data()

    def test_search_results_render_add_to_watchlist_form(self):
        request = self.factory.get(reverse("dashboard"), {"q": "Apple"})
        request.user = self.user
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
                    "shortname": "Apple Inc",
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


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "stock-history-test-cache",
        }
    }
)
class StockHistoryTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_empty_symbol(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            result = get_stock_history("")
            self.assertEqual(
                result, {"symbol": "", "period": "1mo", "dates": [], "prices": []}
            )

            mock_ticker.assert_not_called()

    def test_successful_history(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [150.0, 152.0, 148.0],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            )

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(
                result,
                {
                    "symbol": "AAPL",
                    "period": "1mo",
                    "dates": ["2024-01-01", "2024-01-02", "2024-01-03"],
                    "prices": [150.0, 152.0, 148.0],
                },
            )

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(
                result,
                {
                    "symbol": "AAPL",
                    "period": "1mo",
                    "dates": ["2024-01-01", "2024-01-02", "2024-01-03"],
                    "prices": [150.0, 152.0, 148.0],
                },
            )

            mock_ticker.assert_called_once_with("AAPL")

            mock_ticker.return_value.history.assert_called_once_with(
                period="1mo", raise_errors=True
            )

    def test_symbol_normalization(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [150.0],
                },
                index=pd.to_datetime(["2024-01-01"]),
            )

            result = get_stock_history("  aapl  ", period="1mo")
            self.assertEqual(
                result,
                {
                    "symbol": "AAPL",
                    "period": "1mo",
                    "dates": ["2024-01-01"],
                    "prices": [150.0],
                },
            )

            mock_ticker.assert_called_once_with("AAPL")

    def test_empty_history(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame()

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(
                result, {"symbol": "AAPL", "period": "1mo", "dates": [], "prices": []}
            )

            mock_ticker.assert_called_once_with("AAPL")

    def test_missing_closing_prices(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [150.0, float("nan"), 148.0],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            )

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(result["dates"], ["2024-01-01", "2024-01-03"])

            self.assertEqual(result["prices"], [150.0, 148.0])

            self.assertEqual(len(result["dates"]), len(result["prices"]))

    def test_all_missing_closing_prices(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [float("nan"), float("nan")],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
            )

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(
                result, {"symbol": "AAPL", "period": "1mo", "dates": [], "prices": []}
            )

            cache_input = "AAPL:1mo"
            cache_key = (
                "stock_history:" + hashlib.sha256(cache_input.encode()).hexdigest()
            )
            self.assertIsNone(cache.get(cache_key))

    def test_invalid_period(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [],
                },
                index=pd.to_datetime([]),
            )

            result = get_stock_history("AAPL", period="invalid")
            self.assertEqual(
                result, {"symbol": "AAPL", "period": "1mo", "dates": [], "prices": []}
            )

            mock_ticker.return_value.history.assert_called_once_with(
                period="1mo", raise_errors=True
            )

            mock_ticker.assert_called_once_with("AAPL")

    def test_cache_storage(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [150.0, 152.0],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
            )

            result = get_stock_history("AAPL", period="1mo")

            cache_input = f"AAPL_1mo"
            cache_key = (
                "stock_history:" + hashlib.sha256(cache_input.encode()).hexdigest()
            )

            self.assertEqual(cache.get(cache_key), result)

    def test_ticker_creation_exception(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.side_effect = Exception("Network error")

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(
                result, {"symbol": "AAPL", "period": "1mo", "dates": [], "prices": []}
            )

            mock_ticker.assert_called_once_with("AAPL")

    def test_history_retrieval_exception(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.side_effect = Exception("Network error")

            result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(
                result, {"symbol": "AAPL", "period": "1mo", "dates": [], "prices": []}
            )

    def test_cache_hit(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:
            mock_ticker.return_value.history.return_value = pd.DataFrame(
                {
                    "Close": [150.0, 152.0],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
            )

            result1 = get_stock_history("AAPL", period="1mo")
            result2 = get_stock_history("AAPL", period="1mo")

            self.assertEqual(result1, result2)
            self.assertEqual(result1["prices"], result2["prices"])
            mock_ticker.assert_called_once_with("AAPL")
            mock_ticker.return_value.history.assert_called_once_with(
                period="1mo", raise_errors=True
            )

    def test_separate_cache_periods(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:

            monthly_history = pd.DataFrame(
                {
                    "Close": [150.0, 152.0],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
            )

            yearly_history = pd.DataFrame(
                {
                    "Close": [120.0, 135.0, 152.0],
                },
                index=pd.to_datetime(["2024-01-02", "2024-06-05", "2024-12-31"]),
            )
            mock_ticker.return_value.history.side_effect = [
                monthly_history,
                yearly_history,
            ]

            monthly_result1 = get_stock_history("AAPL", period="1mo")
            yearly_result1 = get_stock_history("AAPL", period="1y")

            monthly_result2 = get_stock_history("AAPL", period="1mo")
            yearly_result2 = get_stock_history("AAPL", period="1y")

            self.assertEqual(monthly_result1["prices"], [150.0, 152.0])
            self.assertEqual(yearly_result1["prices"], [120.0, 135.0, 152.0])
            self.assertEqual(monthly_result2["prices"], [150.0, 152.0])
            self.assertEqual(yearly_result2["prices"], [120.0, 135.0, 152.0])
            self.assertEqual(monthly_result1, monthly_result2)
            self.assertEqual(yearly_result1, yearly_result2)

            self.assertEqual(mock_ticker.call_count, 2)

            self.assertEqual(mock_ticker.return_value.history.call_count, 2)

            self.assertEqual(
                mock_ticker.return_value.history.call_args_list,
                [
                    call(period="1mo", raise_errors=True),
                    call(period="1y", raise_errors=True),
                ],
            )

    def test_failed_requests_not_cached(self):
        with patch("pages.services.yf.Ticker") as mock_ticker:

            successful_history = pd.DataFrame(
                {
                    "Close": [150.0, 152.0],
                },
                index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
            )

            mock_ticker.return_value.history.side_effect = [
                Exception("Network error"),
                successful_history,
            ]

            failed_result = get_stock_history("AAPL", period="1mo")

            self.assertEqual(
                failed_result,
                {"symbol": "AAPL", "period": "1mo", "dates": [], "prices": []},
            )

            cache_input = "AAPL_1mo"

            cache_key = (
                "stock_history:" + hashlib.sha256(cache_input.encode()).hexdigest()
            )

            self.assertIsNone(cache.get(cache_key))

            successful_result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(successful_result["prices"], [150.0, 152.0])
            self.assertEqual(cache.get(cache_key), successful_result)

            cached_result = get_stock_history("AAPL", period="1mo")
            self.assertEqual(cached_result, successful_result)

            self.assertEqual(mock_ticker.call_count, 2)
            self.assertEqual(mock_ticker.return_value.history.call_count, 2)


class StockHistoryViewTests(TestCase):
    def setUp(self):
        self.url = reverse("stock_history", kwargs={"symbol": "AAPL"})

    def test_successful_json_response(self):
        expected_data = {
            "symbol": "AAPL",
            "period": "1mo",
            "dates": ["2024-01-01", "2024-01-02", "2024-01-03"],
            "prices": [150.0, 152.0, 148.0],
        }
        with patch("pages.views.get_stock_history") as mock_history:
            mock_history.return_value = expected_data
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected_data)
            mock_history.assert_called_once_with("AAPL", "1mo")

    def test_explicit_period(self):
        expected_data = {
            "symbol": "AAPL",
            "period": "1y",
            "dates": ["2023-01-01", "2023-06-01", "2023-12-31"],
            "prices": [120.0, 135.0, 152.0],
        }
        with patch("pages.views.get_stock_history") as mock_history:
            mock_history.return_value = expected_data
            response = self.client.get(self.url, {"period": "1y"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected_data)
            mock_history.assert_called_once_with("AAPL", "1y")

    def test_empty_history_response(self):
        expected_data = {
            "symbol": "AAPL",
            "period": "1mo",
            "dates": [],
            "prices": [],
        }
        with patch("pages.views.get_stock_history") as mock_history:
            mock_history.return_value = expected_data
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected_data)
            mock_history.assert_called_once_with("AAPL", "1mo")

    def test_json_content_type(self):
        expected_data = {
            "symbol": "AAPL",
            "period": "1mo",
            "dates": ["2024-01-01", "2024-01-02", "2024-01-03"],
            "prices": [150.0, 152.0, 148.0],
        }
        with patch("pages.views.get_stock_history") as mock_history:
            mock_history.return_value = expected_data
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/json")
            self.assertEqual(response.json(), expected_data)
            mock_history.assert_called_once_with("AAPL", "1mo")
