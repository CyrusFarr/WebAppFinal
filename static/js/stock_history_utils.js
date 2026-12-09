(function (root) {
    function toPerformanceValues(prices) {
        const baseline = prices.find(
            (price) => Number.isFinite(price) && price !== 0
        );

        if (baseline === undefined) {
            return prices.map(() => null);
        }

        return prices.map((price) => (
            Number.isFinite(price)
                ? Math.round((price / baseline) * 100 * 10000) / 10000
                : null
        ));
    }

    function mergeSymbols(currentSymbols, additions, limit) {
        const symbols = [...new Set([
            ...currentSymbols,
            ...additions.split(","),
        ].map((symbol) => symbol.trim().toUpperCase()).filter(Boolean))];

        return {
            symbols: symbols.slice(0, limit),
            exceeded: symbols.length > limit,
        };
    }

    const stockHistoryUtils = { mergeSymbols, toPerformanceValues };
    root.StockHistoryUtils = stockHistoryUtils;

    if (typeof module !== "undefined" && module.exports) {
        module.exports = stockHistoryUtils;
    }
})(globalThis);