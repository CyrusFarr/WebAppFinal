from typing import Any
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView
from .models import WatchlistItem, Watchlist, Stock
from .services import (
    attach_asset_types,
    get_market_snapshot,
    search_stocks,
    get_stock_history,
    run_screen,
    run_screen,
    to_card,
)
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
)  # Redirects to login page if user is not logged in


class HomePageView(TemplateView):
  """Displays the home page with a market snapshot and watchlist information."""

  template_name = "home.html"

  @staticmethod
  def _chunk(items, size=4):
    return [items[i : i + size] for i in range(0, len(items), size)]

  def get_context_data(self, **kwargs):
    context = super().get_context_data(**kwargs)
    context["sections"] = [
        (
            "Top gainers",
            self._chunk([to_card(r) for r in run_screen("day_gainers", count=12)]),
        ),
        (
            "Top losers",
            self._chunk([to_card(r) for r in run_screen("day_losers", count=12)]),
        ),
        (
            "Most active",
            self._chunk([to_card(r) for r in run_screen("most_actives", count=12)]),
        ),
        (
            "Most shorted stocks",
            self._chunk(
                [to_card(r) for r in run_screen("most_shorted_stocks", count=12)]
            ),
        ),
        (
            "Largest market cap",
            self._chunk(
                [to_card(r) for r in run_screen("largest_market_cap", count=12)]
            ),
        ),
        (
            "Top mutual funds",
            self._chunk(
                [to_card(r) for r in run_screen("top_mutual_funds", count=12)]
            ),
        ),
        (
            "High yield bonds",
            self._chunk(
                [to_card(r) for r in run_screen("high_yield_bond", count=12)]
            ),
        ),
        (
            "Top US ETFs",
            self._chunk([to_card(r) for r in run_screen("top_etfs_us", count=12)]),
        ),
        (
            "Top performing ETFs",
            self._chunk(
                [to_card(r) for r in run_screen("top_performing_etfs", count=12)]
            ),
        ),
    ]

    if self.request.user.is_authenticated:
      context["watchlist_symbols"] = set(
          Watchlist.objects.filter(user=self.request.user).values_list(
              "stocks__ticker_code", flat=True
          )
      )
    else:
      context["watchlist_symbols"] = set()
    return context


class WatchlistView(LoginRequiredMixin, TemplateView):
    """Displays the user's watchlist with real-time stock data."""

    template_name = "watchlist.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        sort = self.request.GET.get("sort", "first_added")
        valid_sorts = {
            "first_added",
            "last_added",
            "alphabetical",
            "reverse_alphabetical",
            "price_low",
            "price_high",
            "change_low",
            "change_high",
        }
        if sort not in valid_sorts:
            sort = "first_added"
            
        watchlist, _ = Watchlist.objects.get_or_create(user=self.request.user)
        items = list(
            WatchlistItem.objects.filter(watchlist=watchlist).select_related("stock")
        )
        symbols = [item.stock.ticker_code for item in items]
        stocks = attach_asset_types(get_market_snapshot(symbols)) if symbols else []
        items_by_symbol = {item.stock.ticker_code: item for item in items}
        
        if sort in {"last_added", "first_added"}:
            stocks.sort(
                key=lambda stock: items_by_symbol[stock["ticker_code"]].added_at,
                reverse=sort == "last_added",
            )
        elif sort in {"alphabetical", "reverse_alphabetical"}:
            stocks.sort(
                key=lambda stock: (
                    stock["company"].casefold(),
                    stock["ticker_code"].casefold(),
                ),
                reverse=sort == "reverse_alphabetical",
            )
        else:
            field, direction = {
                "price_low": ("price_value", 1),
                "price_high": ("price_value", -1),
                "change_low": ("pct_change_value", 1),
                "change_high": ("pct_change_value", -1),
            }[sort]
            stocks.sort(
                key=lambda stock: (
                    stock.get(field) is None,
                    (stock.get(field) or 0) * direction,
                    stock["ticker_code"].casefold(),
                )
            )
        
        context["stocks"] = stocks
        context["sort"] = sort
        context["market_last_updated"] = (
            stocks[0].get("last_updated") if stocks else None
        )
        return context

class AddToWatchlistView(LoginRequiredMixin, View):
    """Add a stock to the user's watchlist."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        # Retrieves the stock symbol from the POST data, normalizes it, and adds it to the user's watchlist if valid.
        symbol = request.POST.get("symbol", "").strip().upper()
        if symbol and len(symbol) <= 15:
            stock, _ = Stock.objects.get_or_create(
                ticker_code=symbol,
                defaults={"asset_type": Stock.infer_asset_type(symbol)},
            )
            watchlist, _ = Watchlist.objects.get_or_create(user=request.user)
            WatchlistItem.objects.get_or_create(watchlist=watchlist, stock=stock)

        return self._redirect_back(request)

    def _redirect_back(self, request):
        # Redirects the user back to the page they came from, or to the watchlist if no valid "next" parameter is provided.
        next_url = request.POST.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}
        ):
            return redirect(next_url)
        return redirect("watchlist")


class RemoveFromWatchlistView(LoginRequiredMixin, View):
    """Remove a stock to the user's watchlist"""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        symbol = request.POST.get("symbol", "").strip().upper()
        if symbol:
            WatchlistItem.objects.filter(
                watchlist__user=request.user,
                stock__ticker_code=symbol,
            ).delete()

        next_url = request.POST.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}
        ):
            return redirect(next_url)
        return redirect("watchlist")


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)

        context["market_data"] = attach_asset_types(
            get_market_snapshot(["AAPL", "MSFT", "GOOG", "NVDA"])
        )

        # Get data from user searching for stock
        query = self.request.GET.get("q", "").strip()
        context["search_query"] = query
        context["search_results"] = search_stocks(query) if query else []
        context["chart_symbol"] = (
            self.request.GET.get("symbol", "AAPL").strip().upper() or "AAPL"
        )
        context["watchlist_symbols"] = set(
            WatchlistItem.objects.filter(watchlist__user=self.request.user).values_list(
                "stock__ticker_code", flat=True
            )
        )

        return context


# Expose market data as a JSON API
def market_api_view(request):
    data = get_market_snapshot()
    return JsonResponse({"results": data})


def stock_history(request, symbol):
    period = request.GET.get("period", "1mo")
    data = get_stock_history(symbol, period)
    return JsonResponse(data)
