"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const presets = require("../../static/js/presets.js");

const example = {
  name: "Balanced example",
  data_mode: "live",
  positions: [
    { symbol: "VTI", weight: 0.35 },
    { symbol: "VXUS", weight: 0.15 },
    { symbol: "JPM", weight: 0.10 },
    { symbol: "IEF", weight: 0.15 },
    { symbol: "TIP", weight: 0.25 },
  ],
  initial_capital: 10000,
  contribution_amount: 250,
  contribution_frequency: "monthly",
  rebalance: "monthly",
  lookback_years: 10,
  horizon_years: 10,
  paths: 4000,
  block_months: 3,
  seed: 42,
  duration_inputs: [],
};

for (const months of [1, 3, 6, 12, 2, 24]) {
  test(`quick run keeps selected ${months}-month blocks and loads the complete example`, () => {
    const before = JSON.stringify(example);
    const selected = presets.withSelectedBlock(example, months);
    assert.deepEqual(selected, { ...example, block_months: months });
    assert.equal(JSON.stringify(example), before);
    assert.notStrictEqual(selected, example);
    assert.notStrictEqual(selected.positions, example.positions);
    assert.notStrictEqual(selected.positions[0], example.positions[0]);
  });
}

test("missing or invalid block choices retain the example's default", () => {
  for (const value of [undefined, null, 0, -1, 25, 3.5, "12", NaN, Infinity]) {
    assert.equal(presets.validBlockLength(value), false);
    assert.equal(presets.withSelectedBlock(example, value).block_months, 3);
  }
  // Do not hard-code three if another valid example supplies a different default.
  assert.equal(presets.withSelectedBlock({ ...example, block_months: 6 }, undefined).block_months, 6);
});

test("editing a quick run never changes the shared example's holdings or other settings", () => {
  const before = JSON.stringify(example);
  const selected = presets.withSelectedBlock(example, 12);
  selected.positions[0].weight = 0.50;
  selected.positions.push({ symbol: "MSFT", weight: 0.10 });
  selected.duration_inputs.push({ symbol: "IEF", duration: 7 });
  selected.initial_capital = 20000;
  assert.equal(JSON.stringify(example), before);
});

test("the browser export preserves selected blocks without a module loader", () => {
  const context = {};
  runInNewContext(readFileSync(require.resolve("../../static/js/presets.js"), "utf8"), context);
  assert.equal(context.PortfolioPresets.withSelectedBlock(example, 12).block_months, 12);
});
