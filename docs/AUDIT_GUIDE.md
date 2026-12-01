# Verification guide

Run checks from the repository root using the installed Python environment:

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

If Node.js is installed, also run `node --check static/js/app.js`. GitHub Actions performs these checks on Python 3.12 with deterministic fixtures and stubbed provider responses. A successful suite is evidence for the tested calculations and request behavior; it does not verify Yahoo availability or a deployed host.

## Financial checks

- Follow a small hand-calculated portfolio through returns, contributions and rebalancing; deposits must not inflate measured investment performance.
- Confirm that an invalid or missing required month-end price fails visibly rather than creating a shortened or filled series.
- Compare manual and historical risk-free benchmarks, including explicit zero, missing observations and undefined Sharpe.
- Keep asset ordering and joint block sampling consistent across deterministic seeded simulations.
- Verify that incomplete ETF holdings remain partial and current snapshots are not labeled historical constituents.

These cases are covered across the accounting, data, risk-free, simulation, exposure and financial-audit tests.

## Browser and deployment checks

After making a new release, open the actual target hostname, build and remove positions, switch portfolio tabs, and inspect the selected chart lines. Change an input and confirm old results clear. Save, reload and delete a test portfolio; a different browser workspace must not see it. Test a small analysis, the workload limit and a busy response. Confirm export headings, source labels and the current version.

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
