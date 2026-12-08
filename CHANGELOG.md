# Changelog

## 1.5.1

- Fixed quick runs silently restoring three-month bootstrap blocks after another length was selected. Quick runs now keep the selected block length and data source while loading the other example settings.
- Displayed the executed block length beside the distribution and ending outcomes, added it to readable CSV metadata, and clarified when the selected setting requires a new analysis.
- Explained that chart ranges and color scales refit per run; a similar silhouette does not mean the numerical distribution is unchanged.
- Added regression coverage for same-input block changes and reproducibility, including joint contiguous sampling with partial final blocks. The bootstrap sampler, financial calculations and chart scaling are unchanged.

## 1.5.0

Portfolio editing and quick-run workflow:

- Replaced the preset dropdown with four quick-run tiles: Diversified, Balanced, Equity and Two-fund. A click loads the complete preset and runs the existing analysis, fetching required data through the selected provider and cache.
- Preserved saved portfolios, edited drafts and earlier results in their own tabs. Quick runs do not switch data sources; unavailable presets are disabled. The synthetic demo supports three of the four presets, while CSV choices require every constituent in the configured manifest.
- Reordered the sidebar around holdings, capital/contributions, time settings and Run. Adding a holding gives it a positive allocation and scales existing weights proportionally; removing a holding rescales valid remaining weights. Added Equal weight alongside Normalize, with exact 100.00% displayed totals.
- Made the distribution surface the initial chart view and exposed 1-, 3-, 6- and 12-month bootstrap tiles, keeping the three-month default. Existing saved custom block lengths remain visible and preserved.
- Added allocation-editing and preset-availability tests, and included the JavaScript tests in CI. The historical accounting, risk metrics, data alignment, bootstrap engine and production limits are unchanged.

## 1.4.0

Production preparation for a single-instance portfolio demonstration:

- Added an explicit Waitress launch entry point, production configuration checks, persistent runtime-directory support and stronger HTTP defaults.
- Added bounded request/concurrency controls and a smaller public simulation budget while retaining the engine's calculation rules.
- Bounded cache growth and documented optional source access. Yahoo and FRED are disabled by default in the public deployment configuration; the local workflow remains available.
- Load independent Yahoo price/profile requests with at most three concurrent calls, and coalesce matching cache misses. Fetch the compressed chart library on demand so the editor opens first.
- Bound total saved-portfolio storage while keeping existing records editable and deletable at capacity. Saved settings remain associated with the same browser workspace.
- Added a Render blueprint, Python 3.12 runtime selection and automated Python/JavaScript checks.
- Reconciled version labels and restored deployment, API, architecture, audit and CSV documentation.

This release prepares files for review and deployment. It does not itself publish the website or grant market-data redistribution rights. The existing accounting, benchmark and block-bootstrap methods remain documented in `METHODOLOGY.md`.
