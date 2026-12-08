/* Quick-run settings only. Return sampling remains in Python. */
"use strict";

((root, factory) => {
  const presets = factory();
  if (typeof module === "object" && module.exports) module.exports = presets;
  else root.PortfolioPresets = presets;
})(globalThis, () => {
  const validBlockLength = (months) => Number.isInteger(months) && months >= 1 && months <= 24;

  function withSelectedBlock(config, months) {
    const selected = JSON.parse(JSON.stringify(config));
    // Keep valid saved custom lengths as well as the four visible choices.
    // Missing or invalid draft values leave the preset's default in place.
    if (validBlockLength(months)) selected.block_months = months;
    return selected;
  }

  return { validBlockLength, withSelectedBlock };
});
