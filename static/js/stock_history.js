const initialSymbol = document.getElementById("stock-history-container")
    .dataset.initialSymbol || "AAPL";
const MAX_CHART_SYMBOLS = 5;
const CHART_SYMBOLS_STORAGE_KEY = "portfolioiq.stockHistory.symbols";
const navigationParams = new URLSearchParams(window.location.search);
const resetChartOnLoad = navigationParams.get("reset_chart") === "1";
const comparisonSymbol = navigationParams.get("compare_symbol");

function getStoredSymbols() {
    try {
        const storedSymbols = JSON.parse(localStorage.getItem(CHART_SYMBOLS_STORAGE_KEY));
        if (!Array.isArray(storedSymbols)) {
            return null;
        }

        const symbols = [...new Set(
            storedSymbols
                .filter((symbol) => typeof symbol === "string")
                .map((symbol) => symbol.trim().toUpperCase())
                .filter(Boolean)
        )].slice(0, MAX_CHART_SYMBOLS);
        return symbols.length ? symbols : null;
    } catch (error) {
        return null;
    }
}

let currentSymbols = resetChartOnLoad
    ? [initialSymbol.toUpperCase()]
    : getStoredSymbols() || [initialSymbol.toUpperCase()];
let startupStatusMessage = "";
if (comparisonSymbol) {
    const comparison = StockHistoryUtils.mergeSymbols(
        currentSymbols,
        comparisonSymbol,
        MAX_CHART_SYMBOLS
    );
    currentSymbols = comparison.symbols;
    if (comparison.exceeded) {
        startupStatusMessage = `Compare up to ${MAX_CHART_SYMBOLS} tickers total.`;
    }
}
let primarySymbol = currentSymbols[0];
let currentPeriod = "1mo";
let currentMode = "price";
let currentSeries = [];
let latestRequestId = 0;
const datasetColors = [
    "#36A2EB",
    "#FF6384",
    "#FFCE56",
    "#4BC0C0",
    "#9966FF",
    "#FF9F40",
];
const periodButtons = document.querySelectorAll(
    "#stockHistoryPeriods button[data-period]"
);
const modeButtons = document.querySelectorAll(
    "#stockHistoryModes button[data-mode]"
);

async function fetchStockHistory(symbol, period = "1mo") {
    const url = `/api/stock/${encodeURIComponent(symbol)}/?period=${encodeURIComponent(period)}`;
    const response = await fetch(url);

    if (!response.ok) {
        throw new Error(`HTTP error: ${response.status}`);
    }

    return response.json();
}

const ctx = document.getElementById("stockHistoryChart");
Chart.defaults.color = "#FFFFFF";
const stockChart = new Chart(ctx, {
    type: "line",
    data: {
        labels: [],
        datasets: [],
    },
    options: {
        responsive: true,
        interaction: {
            mode: "index",
            intersect: false,
            axis: "x",
        },
        plugins: {
            legend: {
                display: true,
                position: "top",
            },
            tooltip: {
                mode: "index",
                intersect: false,
                callbacks: {
                    title(items) {
                        return items.length ? `Date: ${items[0].label}` : "";
                    },
                    label(context) {
                        const value = context.parsed.y;
                        if (value === null || value === undefined) {
                            return `${context.dataset.label}: no data`;
                        }

                        if (currentMode === "performance") {
                            const change = value - 100;
                            const sign = change > 0 ? "+" : "";
                            return `${context.dataset.label}: ${value.toFixed(2)} (${sign}${change.toFixed(2)}% from start)`;
                        }

                        const formattedPrice = new Intl.NumberFormat("en-US", {
                            style: "currency",
                            currency: "USD",
                        }).format(value);
                        return `${context.dataset.label}: ${formattedPrice}`;
                    },
                },
            },
        },
        scales: {
            x: {
                title: {
                    display: true,
                    text: "Date",
                },
            },
            y: {
                title: {
                    display: true,
                    text: "Price (USD)",
                },
            },
        },
    },
});

async function loadStockChart(symbols, period = currentPeriod, statusMessage = "") {
    const requestId = ++latestRequestId;
    currentSymbols = [...new Set(
        (Array.isArray(symbols) ? symbols : [symbols])
            .map((symbol) => symbol.trim().toUpperCase())
            .filter(Boolean)
    )].slice(0, MAX_CHART_SYMBOLS);

    if (currentSymbols.length === 0) {
        currentSymbols = [primarySymbol];
    }

    primarySymbol = currentSymbols[0];
    try {
        localStorage.setItem(
            CHART_SYMBOLS_STORAGE_KEY,
            JSON.stringify(currentSymbols)
        );
    } catch (error) {
        console.warn("Unable to persist stock chart symbols:", error);
    }

    document.getElementById("stockHistoryAddToChart").disabled =
        currentSymbols.length >= MAX_CHART_SYMBOLS;

    currentPeriod = period;
    updateActivePeriodButton();

    const status = document.getElementById("stockHistoryStatus");
    status.textContent = "Loading historical prices...";

    try {
        const results = await Promise.allSettled(
            currentSymbols.map((symbol) => fetchStockHistory(symbol, period))
        );

        if (requestId !== latestRequestId) {
            return;
        }

        currentSeries = results.flatMap((result, index) => {
            if (result.status !== "fulfilled" || !result.value.prices.length) {
                return [];
            }

            return [{
                symbol: currentSymbols[index],
                dates: result.value.dates,
                prices: result.value.prices,
            }];
        });

        renderStockChart();

        const unavailableSymbols = results.flatMap((result, index) => (
            result.status === "fulfilled" && result.value.prices.length
                ? []
                : [currentSymbols[index]]
        ));
        status.textContent = statusMessage || (currentSeries.length === 0
            ? "No historical data available for these tickers."
            : unavailableSymbols.length
                ? `No data available for: ${unavailableSymbols.join(", ")}`
            : "");
    } catch (error) {
        if (requestId !== latestRequestId) {
            return;
        }

        console.error("Error loading stock history:", error);
        status.textContent = "Unable to load historical stock prices. Please try again.";
        stockChart.data.labels = [];
        stockChart.data.datasets = [];
        currentSeries = [];
        stockChart.update();
    }
}

function renderStockChart() {
    const labels = [...new Set(currentSeries.flatMap((item) => item.dates))].sort();
    stockChart.data.labels = labels;
    stockChart.data.datasets = currentSeries.map((item, index) => {
        const pricesByDate = new Map(
            item.dates.map((date, priceIndex) => [date, item.prices[priceIndex]])
        );
        const alignedPrices = labels.map((date) => pricesByDate.get(date) ?? null);
        const color = datasetColors[index % datasetColors.length];

        return {
            label: `${item.symbol} ${currentMode === "performance" ? "Performance" : "Price"}`,
            data: currentMode === "performance"
                ? StockHistoryUtils.toPerformanceValues(alignedPrices)
                : alignedPrices,
            borderColor: color,
            backgroundColor: color,
            pointRadius: 0,
            pointHoverRadius: 6,
            hitRadius: 12,
            tension: 0.15,
            fill: false,
        };
    });
    stockChart.options.scales.y.title.text = currentMode === "performance"
        ? "Relative Performance (first value = 100)"
        : "Price (USD)";
    stockChart.update();
}

function updateActivePeriodButton() {
    periodButtons.forEach((button) => {
        const isActive = button.dataset.period === currentPeriod;
        button.classList.toggle("btn-light", isActive);
        button.classList.toggle("btn-outline-light", !isActive);
        button.setAttribute("aria-pressed", String(isActive));
    });
}

function updateActiveModeButton() {
    modeButtons.forEach((button) => {
        const isActive = button.dataset.mode === currentMode;
        button.classList.toggle("btn-light", isActive);
        button.classList.toggle("btn-outline-light", !isActive);
        button.setAttribute("aria-pressed", String(isActive));
    });
}

periodButtons.forEach((button) => {
    button.addEventListener("click", () => {
        loadStockChart(currentSymbols, button.dataset.period);
    });
});

modeButtons.forEach((button) => {
    button.addEventListener("click", () => {
        currentMode = button.dataset.mode;
        updateActiveModeButton();
        renderStockChart();
    });
});

document.querySelectorAll(".view-chart-btn").forEach((button) => {
    button.addEventListener("click", () => {
        primarySymbol = button.dataset.symbol.toUpperCase();
        document.getElementById("stockHistoryCompareSymbols").value = "";
        loadStockChart(primarySymbol);
        document.getElementById("stock-history-container").scrollIntoView({
            behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
                ? "instant"
                : "smooth",
        });
    });
});

document.getElementById("stockHistoryCompareForm").addEventListener("submit", (event) => {
    event.preventDefault();

    const input = document.getElementById("stockHistoryCompareSymbols");
    const next = StockHistoryUtils.mergeSymbols(
        currentSymbols,
        input.value,
        MAX_CHART_SYMBOLS
    );

    if (next.exceeded) {
        document.getElementById("stockHistoryStatus").textContent =
            `Compare up to ${MAX_CHART_SYMBOLS} tickers total.`;
        return;
    }

    input.value = "";
    loadStockChart(next.symbols);
});

document.getElementById("stockHistoryClearComparisons").addEventListener("click", () => {
    document.getElementById("stockHistoryCompareSymbols").value = "";
    loadStockChart([primarySymbol]);
});

if (resetChartOnLoad || comparisonSymbol) {
    navigationParams.delete("reset_chart");
    navigationParams.delete("compare_symbol");
    const remainingQuery = navigationParams.toString();
    window.history.replaceState(
        {},
        "",
        `${window.location.pathname}${remainingQuery ? `?${remainingQuery}` : ""}${window.location.hash}`
    );
}

loadStockChart(currentSymbols, currentPeriod, startupStatusMessage);