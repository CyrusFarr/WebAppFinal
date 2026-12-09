const test = require("node:test");
const assert = require("node:assert/strict");
const { mergeSymbols, toPerformanceValues } = require("../static/js/stock_history_utils.js");

test("normalizes each series to 100 at its first available price", () => {
    assert.deepEqual(toPerformanceValues([100, 110, 90]), [100, 110, 90]);
});

test("keeps missing dates as gaps while normalizing", () => {
    assert.deepEqual(toPerformanceValues([null, 50, null, 55]), [null, 100, null, 110]);
});

test("returns gaps when no usable baseline exists", () => {
    assert.deepEqual(toPerformanceValues([null, 0, null]), [null, null, null]);
});

test("merges unique ticker symbols up to the configured limit", () => {
    assert.deepEqual(mergeSymbols(["AAPL", "MSFT"], "msft, nvda", 3), {
        symbols: ["AAPL", "MSFT", "NVDA"],
        exceeded: false,
    });
});

test("reports when comparisons exceed the configured limit", () => {
    assert.deepEqual(mergeSymbols(["AAPL"], "MSFT, NVDA", 2), {
        symbols: ["AAPL", "MSFT"],
        exceeded: true,
    });
});