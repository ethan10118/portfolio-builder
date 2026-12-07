/* Editable allocation defaults only. Return calculations remain in Python. */
"use strict";

((root, factory) => {
  const allocation = factory();
  if (typeof module === "object" && module.exports) module.exports = allocation;
  else root.PortfolioAllocation = allocation;
})(globalThis, () => {
  const TOTAL_POINTS = 10000;
  const MAX_ASSETS = 40;
  const positive = (weight) => typeof weight === "number" && Number.isFinite(weight) && weight > 0;

  function cleanSymbol(symbol) {
    if (typeof symbol !== "string" || !symbol.trim()) throw new Error("Each holding needs a symbol.");
    return symbol.trim().toUpperCase();
  }

  function validate(positions) {
    if (!Array.isArray(positions)) throw new Error("Holdings must be an array.");
    if (positions.length > MAX_ASSETS) throw new Error(`A portfolio can contain at most ${MAX_ASSETS} assets.`);
    const symbols = new Set();
    positions.forEach((position) => {
      const symbol = cleanSymbol(position?.symbol);
      if (symbols.has(symbol)) throw new Error(`${symbol} is already in this portfolio.`);
      symbols.add(symbol);
    });
    return symbols;
  }

  function requirePositiveWeights(positions) {
    if (positions.some((position) => !positive(position.weight))) {
      throw new Error("Enter a positive, finite weight for each holding, or choose Equal weight.");
    }
  }

  function proportions(weights) {
    // Scaling first avoids overflow when a draft contains very large numbers.
    const largest = Math.max(...weights);
    const scaled = weights.map((weight) => weight / largest);
    const total = scaled.reduce((sum, weight) => sum + weight, 0);
    return scaled.map((weight) => weight / total);
  }

  function allocate(positions, weights) {
    if (!positions.length) return [];
    const exact = proportions(weights).map((weight) => weight * TOTAL_POINTS);
    const points = exact.map((weight) => Math.max(1, Math.floor(weight)));
    let total = points.reduce((sum, weight) => sum + weight, 0);

    // Work in basis points so every displayed allocation adds to 100.00%.
    // Give rounding points to the largest shortfalls, resolving ties by row
    // order. If tiny holdings' one-point minimum takes us over 100%, remove
    // points from the largest overshoots without making any holding zero.
    while (total !== TOTAL_POINTS) {
      const direction = total < TOTAL_POINTS ? 1 : -1;
      let selected = -1;
      let largestGap = -Infinity;
      for (let index = 0; index < points.length; index++) {
        if (direction < 0 && points[index] === 1) continue;
        const gap = direction * (exact[index] - points[index]);
        if (gap > largestGap) {
          largestGap = gap;
          selected = index;
        }
      }
      points[selected] += direction;
      total += direction;
    }
    return positions.map((position, index) => ({ ...position, weight: points[index] / TOTAL_POINTS }));
  }

  function normalize(positions) {
    validate(positions);
    requirePositiveWeights(positions);
    return allocate(positions, positions.map((position) => position.weight));
  }

  function equalize(positions) {
    validate(positions);
    return allocate(positions, positions.map(() => 1));
  }

  function add(positions, symbol) {
    const symbols = validate(positions);
    symbol = cleanSymbol(symbol);
    if (symbols.has(symbol)) throw new Error(`${symbol} is already in this portfolio.`);
    if (positions.length >= MAX_ASSETS) throw new Error(`A portfolio can contain at most ${MAX_ASSETS} assets.`);
    requirePositiveWeights(positions);
    if (!positions.length) return [{ symbol, weight: 1 }];

    // Give the new holding one equal-sized slot and scale the existing
    // allocation proportionally. These defaults are editable, not advice.
    const count = positions.length;
    const current = proportions(positions.map((position) => position.weight));
    const weights = [...current.map((weight) => weight * count / (count + 1)), 1 / (count + 1)];
    return allocate([...positions, { symbol }], weights);
  }

  function remove(positions, symbol) {
    validate(positions);
    symbol = cleanSymbol(symbol);
    const remaining = positions.filter((position) => cleanSymbol(position.symbol) !== symbol);
    // Removing a row must still work while other draft fields are incomplete.
    if (remaining.length === positions.length || remaining.some((position) => !positive(position.weight))) {
      return remaining.map((position) => ({ ...position }));
    }
    return normalize(remaining);
  }

  return Object.freeze({ normalize, equalize, add, remove });
});
