# Architecture

The browser edits portfolio configurations and renders returned results. Flask validates requests, associates saved portfolios with a signed browser workspace, and calls `AnalysisService`. The numerical engine has no dependency on Flask.

| Layer | Files and responsibility |
| --- | --- |
| Process configuration | `settings.py`, `serve.py`: environment validation and one Waitress process. |
| Web delivery | `app.py`: JSON API, CSRF, security headers, workload limits, templates and bundled Plotly. |
| Persistence | `storage.py`: owner-scoped portfolio records in SQLite. |
| Data | `engine/providers/`, `engine/data.py`, `engine/cache.py`: adapters, strict month-end alignment, bounded expiring cache. |
| Accounting | `engine/cashflows.py`: monthly returns, end-of-period contributions, then scheduled rebalancing. |
| Financial results | `engine/metrics.py`, `engine/risk_free.py`, `engine/exposure.py`, `engine/fixed_income.py`: statistics and transparent supporting assumptions. |
| Future scenarios | `engine/models/`, `engine/simulation.py`: joint historical blocks, shared accounting, percentile and distribution summaries. |
| Presentation | `templates/index.html`, `static/`: browser tabs, editing, search, exports and charts. |

Every required asset must have valid adjusted prices on the same requested month-end sessions. The engine does not fill missing prices, shorten the requested history silently, or infer missing ETF exposure. An analysis contains its canonical configuration, sources, warnings, aligned return input and hash, and benchmark metadata.

The browser receives source-specific quick presets from bootstrap and sends the selected complete configuration through the same analysis route as a custom portfolio. It preserves edited/saved tabs and runs at most one analysis per browser workspace at a time. `static/js/allocation.js` supplies pure editing helpers: adding and removing holdings, normalizing, and equal weighting. They apportion 10,000 integer basis points for exact displayed totals; the Python engine independently validates the submitted fractional weights. The browser does not calculate investment returns.

The default deployment is intentionally one process and one persistent disk. Browser workspaces are not accounts. Application request limits and concurrency gates are in-process safeguards; scaling to multiple processes requires shared controls and a storage review. The mathematical engine retains its own hard validation limit while the web application can impose a smaller hosting budget.

See [API](API.md), [methodology](../METHODOLOGY.md), and [deployment](DEPLOYMENT.md) for the contracts at each boundary.
