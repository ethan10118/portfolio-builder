"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const allocation = require("../../static/js/allocation.js");

const positions = (weights) => weights.map((weight, index) => ({ symbol: `ASSET${index + 1}`, weight }));
const weightsOf = (holdings) => holdings.map((holding) => holding.weight);

function assertFullyAllocated(holdings) {
  const points = holdings.map((holding) => Math.round(holding.weight * 10000));
  assert.equal(points.reduce((sum, weight) => sum + weight, 0), 10000);
  for (let index = 0; index < holdings.length; index++) {
    assert.ok(Number.isFinite(holdings[index].weight));
    assert.ok(holdings[index].weight >= 0.0001);
    assert.ok(Math.abs(holdings[index].weight * 10000 - points[index]) < 1e-9);
  }
  assert.ok(Math.abs(holdings.reduce((sum, holding) => sum + holding.weight, 0) - 1) < 1e-12);
}

test("new holding receives a positive slot while existing proportions are retained", () => {
  const current = [{ symbol: "AAPL", weight: 0.6 }, { symbol: "MSFT", weight: 0.4 }];
  const result = allocation.add(current, "JPM");
  assert.deepEqual(result, [
    { symbol: "AAPL", weight: 0.4 },
    { symbol: "MSFT", weight: 0.2667 },
    { symbol: "JPM", weight: 0.3333 },
  ]);
  assertFullyAllocated(result);
});

test("first holding receives 100% and added symbols are canonicalized", () => {
  assert.deepEqual(allocation.add([], " aapl "), [{ symbol: "AAPL", weight: 1 }]);
});

test("adding to an incomplete positive total scales the old proportions", () => {
  assert.deepEqual(weightsOf(allocation.add(positions([0.3, 0.2]), "NEW")), [0.4, 0.2667, 0.3333]);
  assert.deepEqual(weightsOf(allocation.add(positions([3, 2]), "NEW")), [0.4, 0.2667, 0.3333]);
});

test("repeated additions through forty assets stay positive and total exactly 100%", () => {
  let current = [];
  for (let index = 1; index <= 40; index++) {
    current = allocation.add(current, `ASSET${index}`);
    assert.equal(current.length, index);
    assertFullyAllocated(current);
  }
  assert.throws(() => allocation.add(current, "EXTRA"), /at most 40 assets/);
});

test("normalize rounds deterministically without losing a rounding point", () => {
  const result = allocation.normalize(positions([1, 1, 1]));
  assert.deepEqual(weightsOf(result), [0.3334, 0.3333, 0.3333]);
  assertFullyAllocated(result);
  assert.deepEqual(allocation.normalize(result), result);
});

test("normalization retains positive proportions and fixes under- or over-allocation", () => {
  assert.deepEqual(weightsOf(allocation.normalize(positions([12, 7, 1]))), [0.6, 0.35, 0.05]);
  assert.deepEqual(weightsOf(allocation.normalize(positions([0.12, 0.07, 0.01]))), [0.6, 0.35, 0.05]);
});

test("tiny positive holdings retain the one-basis-point minimum", () => {
  const result = allocation.normalize(positions([0.99999, 0.000009, 0.000001]));
  assert.deepEqual(weightsOf(result), [0.9998, 0.0001, 0.0001]);
  assertFullyAllocated(result);
  assertFullyAllocated(allocation.normalize(positions([Number.MIN_VALUE, Number.MAX_VALUE, Number.MAX_VALUE])));
});

test("equal weight deliberately repairs blank, zero, and invalid draft fields", () => {
  const result = allocation.equalize(positions([null, 0, -1, NaN]));
  assert.deepEqual(weightsOf(result), [0.25, 0.25, 0.25, 0.25]);
  assertFullyAllocated(result);
  assert.deepEqual(weightsOf(allocation.equalize(positions([1, 2, 3]))), [0.3334, 0.3333, 0.3333]);
});

test("normalize and add reject invalid draft weights rather than silently changing their meaning", () => {
  for (const invalid of [0, -0.2, null, undefined, NaN, Infinity, -Infinity, "0.2"]) {
    const current = positions([0.8, invalid]);
    assert.throws(() => allocation.normalize(current), /positive, finite weight/);
    assert.throws(() => allocation.add(current, "NEW"), /positive, finite weight/);
  }
});

test("remove scales the remaining positive holdings and clears the last holding", () => {
  const current = [{ symbol: "AAPL", weight: 0.4 }, { symbol: "MSFT", weight: 0.3 }, { symbol: "JPM", weight: 0.3 }];
  const result = allocation.remove(current, "jpm");
  assert.deepEqual(weightsOf(result), [0.5714, 0.4286]);
  assertFullyAllocated(result);
  assert.deepEqual(allocation.remove(result, "AAPL"), [{ symbol: "MSFT", weight: 1 }]);
  assert.deepEqual(allocation.remove([{ symbol: "MSFT", weight: 1 }], "MSFT"), []);
});

test("remove remains usable with incomplete weights and removing an unknown symbol is a no-op", () => {
  const current = [{ symbol: "AAPL", weight: null }, { symbol: "MSFT", weight: 0.2 }, { symbol: "JPM", weight: 0.1 }];
  assert.deepEqual(allocation.remove(current, "JPM"), current.slice(0, 2));
  assert.deepEqual(allocation.remove(current, "AAPL"), [
    { symbol: "MSFT", weight: 0.6667 }, { symbol: "JPM", weight: 0.3333 },
  ]);
  assert.deepEqual(allocation.remove(positions([0.3, 0.2]), "UNKNOWN"), positions([0.3, 0.2]));
});

test("operations return new arrays and records without changing the original", () => {
  const current = Object.freeze([
    Object.freeze({ symbol: "AAPL", weight: 0.6, label: "Apple" }),
    Object.freeze({ symbol: "MSFT", weight: 0.4 }),
  ]);
  const before = JSON.stringify(current);
  for (const result of [allocation.normalize(current), allocation.equalize(current), allocation.add(current, "JPM"), allocation.remove(current, "MSFT"), allocation.remove(current, "UNKNOWN")]) {
    assert.notEqual(result, current);
    assert.notEqual(result[0], current[0]);
    assert.equal(result[0].label, "Apple");
  }
  assert.equal(JSON.stringify(current), before);
});

test("duplicate and empty symbols are rejected without changing the original", () => {
  const current = [{ symbol: "AAPL", weight: 1 }];
  assert.throws(() => allocation.add(current, " aapl "), /AAPL is already/);
  assert.throws(() => allocation.normalize([{ symbol: "AAPL", weight: 0.5 }, { symbol: "aapl", weight: 0.5 }]), /AAPL is already/);
  for (const symbol of ["", " ", null, 3]) assert.throws(() => allocation.add(current, symbol), /needs a symbol/);
  assert.deepEqual(current, [{ symbol: "AAPL", weight: 1 }]);
});

test("empty allocations are handled and invalid arrays are rejected", () => {
  assert.deepEqual(allocation.normalize([]), []);
  assert.deepEqual(allocation.equalize([]), []);
  assert.deepEqual(allocation.remove([], "AAPL"), []);
  assert.throws(() => allocation.normalize(null), /must be an array/);
  assert.throws(() => allocation.equalize(positions(Array(41).fill(1))), /at most 40 assets/);
});

test("browser script exposes the same API without CommonJS", () => {
  const browser = {};
  runInNewContext(readFileSync(require.resolve("../../static/js/allocation.js"), "utf8"), browser);
  assert.deepEqual(Object.keys(browser.PortfolioAllocation).sort(), ["add", "equalize", "normalize", "remove"]);
  assert.equal(browser.PortfolioAllocation.add([], "AAPL")[0].weight, 1);
});
