# Verification guide

Run checks from the repository root using the installed Python environment:

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

With Node.js 24, also run `node --check static/js/app.js`, `node --check static/js/allocation.js`, `node --check static/js/presets.js`, and `node --test tests/js/*.test.cjs`. The JavaScript tests need no npm dependencies. GitHub Actions performs these checks on Python 3.12 with deterministic fixtures and stubbed provider responses. A successful suite is evidence for the tested calculations and request behavior; it does not verify Yahoo availability or a deployed host.

## Financial checks

- Follow a small hand-calculated portfolio through returns, contributions and rebalancing; deposits must not inflate measured investment performance.
- Confirm that an invalid or missing required month-end price fails visibly rather than creating a shortened or filled series.
- Compare manual and historical risk-free benchmarks, including explicit zero, missing observations and undefined Sharpe.
- Keep asset ordering and joint block sampling consistent across deterministic seeded simulations.
- Verify that incomplete ETF holdings remain partial and current snapshots are not labeled historical constituents.

These cases are covered across the accounting, data, risk-free, simulation, exposure and financial-audit tests.

## Browser and deployment checks

After making a new release, open the actual target hostname, build and remove positions, switch portfolio tabs, and inspect the selected chart lines. Change an input and confirm old results clear. Save, reload and delete a test portfolio; a different browser workspace must not see it. Test a small analysis, the workload limit and a busy response. Confirm export headings, source labels and the current version.

For the v1.5 workflow, click a quick-run tile and confirm it calculates without a separate Run click. Check that edited/saved portfolios remain available in their own tabs and unavailable sources/presets never silently change modes. Add and remove a holding, then compare Equal weight with Normalize. Confirm all displayed weights sum to 100.00%, the initial chart is the distribution surface, and changing a block-length tile invalidates old results and reaches the next request. Verify the layout at desktop and narrow viewport widths.

### Bootstrap block sensitivity

1. Run a fixed portfolio with one-month blocks and export JSON. Select twelve-month blocks and click **Run analysis**, then export again. The input-return hash and all non-block configuration must agree; `config.block_months` and `projection.model.block_months` must match the intended length in each export.
2. Compare actual percentile arrays and histogram probability masses, not just screenshots. A constant-return fixture can legitimately give identical results; the automated sensitivity test uses varying deterministic histories. Longer blocks need not move risk or percentiles in one direction.
3. Return to the original block length with the same seed and data. The projection should reproduce exactly. Provider retrieval timestamps may change independently of return data.
4. Select a nondefault length and then a quick-run tile, including the same preset again. The selected length must remain in the form, executed model label and CSV metadata while the example's other settings load. Repeat with a saved custom length accepted by the engine.
5. Confirm pending settings clear stale results and require **Run analysis**. The completed chart and outcome labels must show the executed length. The chart independently fits ranges and colors, so it is not a fixed-scale visual comparison across runs.

On the deployed service, check HTTPS cookies, rejected unexpected hosts, `/health`, memory under a representative workload, and persistence across restart. Use [the deployment guide](DEPLOYMENT.md) for the infrastructure steps. Run these checks again when changing the hosting topology, cache budgets, server threading or source adapter.

## Local resource measurements for v1.4

A controlled Linux check ran each case in a fresh process with the Flask/analysis imports, bundled Plotly compression and result JSON serialization. Inputs used 15 years of synthetic observations, a ten-year future horizon, a manual 3% annual risk-free assumption, and one BLAS thread. Peak process memory was reported by Linux `ru_maxrss` and converted to MiB.

| Assets | Paths | Return cells | Observed peak process memory | Analysis duration in this check |
| ---: | ---: | ---: | ---: | ---: |
| 15 | 4,000 | 7,200,000 | 154.5 MiB | 0.188 s |
| 10 | 10,000 | 12,000,000 | 209.4 MiB | 0.347 s |
| 20 | 5,000 | 12,000,000 | 194.4 MiB | 0.229 s |
| 40 | 2,500 | 12,000,000 | 193.4 MiB | 0.201 s |

These observations support an initial 512 MB compute choice with the smaller public workload budget, but they are not a memory ceiling or a hosting benchmark. They exclude real Yahoo/FRED network latency and do not represent concurrent browser traffic, sustained process reuse, every provider response, or Render's CPU allocation. Confirm memory and response time on the actual deployment before increasing limits or enabling additional data sources.
