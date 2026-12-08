# Portfolio Builder

#### Video Demo: https://www.youtube.com/watch?v=S--F2JCmTyw

**Author:** Ethan Gyetvai  
**Course:** CS50x Final Project  
**Version:** 1.5.1

## Description

Portfolio Builder is an interactive investment analysis application that combines finance, statistics, and computer science. As a finance student at the University of Scranton, I wanted to explore how software could make portfolio construction, historical performance analysis, and investment risk easier to understand. Rather than presenting a single forecast of future wealth, the application lets users construct their own portfolios, examine historical behavior, and visualize a distribution of possible future outcomes under explicit assumptions.

The application is built with Python and Flask, using NumPy and pandas for numerical calculations, SQLite for local persistence and caching, and HTML, CSS, JavaScript, and Plotly for the interface. The calculation engine is separate from the web interface so that its financial logic can be tested and used independently.

## Features and workflow

A new local workspace opens in live Yahoo Finance mode with an illustrative allocation of 15 assets: 13 stocks and two Treasury bond ETFs. The public deployment configuration instead starts with a visibly labeled synthetic demonstration; market-data adapters can be configured separately after reviewing their access and display terms. Users can search available investments by company name or ticker, add or remove securities, and assign their own weights. Portfolios support up to 40 selected assets, subject to simulation resource limits. Users can specify starting capital, recurring contributions, contribution frequency, rebalancing frequency, a historical window of 5, 10, or 15 years, and a future horizon of 1 to 10 years.

Four **Quick runs** tiles load an example and immediately retrieve its required data and calculate results: Diversified (15 assets), Balanced (5 assets), Equity (4 stocks), and Two-fund. They keep the selected data source and bootstrap block length while loading the other example settings. Diversified is unavailable in the nine-asset synthetic demo; CSV presets need every constituent in the local manifest. Opening the page itself does not download market histories. Saved portfolios, edited drafts, and previous results are preserved in their own tabs when another example is opened.

Adding a security gives it `1 / (existing asset count + 1)` of the allocation and scales the existing weights proportionally. For example, adding a third holding to a 60% / 40% portfolio produces 40% / 26.67% / 33.33%. Removing a holding rescales valid remaining weights to 100%. **Equal weight** splits capital evenly; **Normalize** rescales positive weights while retaining their proportions. These editable starting weights use 0.01% increments and are not optimized allocations or recommendations. Incomplete manual weights remain explicit until corrected.

Clicking **Run analysis** calculates a custom configuration. Each portfolio has its own tab and configuration. Users can save portfolios to the application's SQLite database and export results in CSV or JSON format. Saves belong to a browser workspace identified by a cookie, not an account; clearing cookies or switching browsers does not recover that workspace. Changing the allocation or calculation settings clears previous results so that an outdated analysis is not mistaken for the current portfolio.

The dashboard displays annualized return (CAGR), cumulative return, annualized volatility, monthly maximum drawdown, and the Sharpe ratio. The holdings table includes individual security statistics on the same historical window. Additional visualizations show target allocations, known sector exposure, drawdowns, return correlations, and disclosed indirect holdings through ETFs. ETF constituents are distinguished from directly selected investments, and incomplete fund coverage remains explicitly identified.

The main chart connects normalized historical performance with simulated future wealth. It initially shows the probability-mass distribution surface on a logarithmic scale, with the existing central-range focus. Users can switch to percentile bands, choose linear scaling, select historical asset lines, and inspect the full simulated range. Historical indices meet at 100 at the common data anchor by construction. The future starts at the user's initial capital, not the historical portfolio's ending value.

## Financial methodology and design decisions

### Historical data and portfolio accounting

Historical returns are calculated from adjusted prices at common completed month-end trading sessions. Adjusted prices serve as a total-return proxy and avoid counting distributions twice. Missing required observations produce an explicit error rather than fabricated prices or silently shortened histories.

A shared accounting engine updates each holding by its monthly return, adds any scheduled contribution at target weights, and then rebalances if required. Using the same accounting rules for historical analysis and future simulations reduces inconsistencies between the two. Investment performance is measured separately from deposits using a time-weighted return index. Monthly observations make analysis manageable but may miss intramonth drawdowns.

### Joint block-bootstrap simulation

The future model uses a joint moving-block bootstrap. Instead of assuming that returns are normally distributed or sampling each security independently, it randomly selects contiguous blocks of historical monthly returns across all assets together. This preserves observed cross-asset dependence and some short-term temporal relationships within each block.

Visible tiles select 1-, 3-, 6- or 12-month blocks, with three months as the default. One-month sampling keeps assets together but does not retain month-to-month patterns. Longer blocks preserve consecutive observations within each sampled block; dependence across joined blocks is not preserved. These are scenario assumptions, not automatically calibrated choices. Previously saved custom block lengths accepted by the engine remain preserved and displayed. After selecting a length, use **Run analysis** to recalculate the current portfolio, or choose a quick run to load an example with that length. The chart and outcome labels report the length actually executed by the model; exports also record it.

Changing block length does not necessarily widen the distribution. The result depends on the historical sequence and simulation sampling. The chart fits its vertical range and color intensity separately for each run, so similar-looking surfaces can have different dollar percentiles. Compare the reported outcomes or export the full result when checking model sensitivity.

The model repeats this process for thousands of paths, applying the same contribution and rebalancing rules to each path. The default starter configuration generates 4,000 paths. The application summarizes the resulting wealth distribution using the 5th, 25th, 50th, 75th, and 95th percentiles and probability mass in value bins. A configurable random seed makes the simulation reproducible when its inputs and settings remain unchanged.

The choice of a bootstrap model reflects the objective of exploring historically informed scenarios without imposing a normal-return distribution. The model interface is modular so another return generator can be introduced without rewriting portfolio accounting. Its results remain conditional on historical observations, however, and cannot anticipate every future market regime. A percentile path is a sequence of statistics, not necessarily one realized investment path.

### Sharpe ratio and Treasury rates

For real-data analysis, the application can obtain the historical three-month Treasury constant-maturity yield (DGS3MO) from FRED. It selects a recent observation dated no later than the start of each monthly interval and converts that annual quote into a monthly cash-return proxy using simple actual/actual day-count accrual. Annualized Sharpe is the mean monthly excess return divided by its sample standard deviation, multiplied by the square root of 12.

Users can override the benchmark with an explicit effective annual risk-free rate. If the benchmark cannot be obtained or the ratio is undefined, Sharpe is omitted rather than calculated using an undisclosed zero-rate assumption. The Treasury comparison includes 3-month, 2-year, 5-year, 10-year, and 30-year nominal yields and a separately labeled 10-year real yield over 5-, 10-, or 15-year windows. Quoted yields are not realized bond total returns. Optional fixed-income scenarios use user-supplied duration to approximate immediate price sensitivity to nominal or real yield changes.

## Project structure

| File or directory | Responsibility |
| --- | --- |
| `app.py` | Flask application, API routes, request handling, and interface delivery. |
| `settings.py`, `serve.py` | Environment configuration, production checks and Waitress startup. |
| `defaults.py` | Illustrative starter portfolios and default configuration. |
| `storage.py` | SQLite portfolio persistence and browser-workspace association. |
| `engine/portfolio.py` | Validates securities, allocations, settings, and simulation limits. |
| `engine/data.py` | Establishes month-end dates, validates prices, and aligns asset returns. |
| `engine/providers/` | Yahoo, CSV, synthetic demo, and FRED data adapters. |
| `engine/cache.py` | Expiring market-data cache with retrieval provenance. |
| `engine/cashflows.py` | Shared holdings ledger, contributions, and rebalancing. |
| `engine/metrics.py` | Historical growth, volatility, drawdown, Sharpe, and correlations. |
| `engine/risk_free.py` | Historical Treasury benchmark alignment, yield conversion, and manual override. |
| `engine/models/` | Return-model interface and joint block-bootstrap implementation. |
| `engine/simulation.py` | Runs the return model and summarizes simulated wealth distributions. |
| `engine/exposure.py` | Direct holdings, disclosed ETF constituents, sector exposure, and coverage. |
| `engine/fixed_income.py` | Duration-based interest-rate sensitivity calculations. |
| `engine/service.py` | Coordinates validated data, accounting, statistics, scenarios, and result exports. |
| `templates/index.html` | Main application HTML and interface controls. |
| `static/css/styles.css` | Dark-theme layout, styling, and responsive presentation. |
| `static/js/app.js` | Portfolio tabs, search, form state, API interactions, and Plotly charts. |
| `static/js/allocation.js` | Pure, tested helpers for positive weights and exact displayed allocation totals. |
| `static/js/presets.js` | Preserves the selected bootstrap block length when loading a quick-run example. |
| `examples/` | Synthetic fixture generation and command-line analysis examples. |
| `data/` | Offline demonstration fixtures and CSV input documentation. |
| `tests/` | Automated tests for accounting, metrics, models, validation, providers, storage, and application routes. |
| `docs/`, `METHODOLOGY.md` | Architecture, API, audit guidance, and detailed financial assumptions. |
| `requirements.txt`, `pytest.ini` | Python dependencies and test configuration. |
| `render.yaml`, `.python-version`, `.github/workflows/ci.yml` | Hosting blueprint, Python runtime selection and automated checks. |

## Installation and usage

Install Python 3.12 and open the project root (the directory containing `app.py` and `requirements.txt`). No separate database server or Node.js installation is required.

### Windows (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe serve.py
```

### macOS or Linux

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python serve.py
```

Open http://127.0.0.1:5000 and choose a **Quick runs** tile, or edit the starter allocation and click **Run analysis**. Live requests may take time depending on provider availability and caching. Stop the server with Ctrl+C.

For offline use, choose the synthetic demo data source and a compatible tile such as **Balanced**. Demo prices and holdings are invented teaching fixtures, not actual market observations. Custom adjusted-price CSV inputs are also supported; see [the CSV input guide](data/csv/README.md).

An optional `FRED_API_KEY` can be configured in a private `.env` file using `.env.example` as a template. The provider can use FRED's public download endpoint without a key, but the applicable source terms still matter. Persistent FRED caching is disabled by default. See [Data sources and permissions](docs/DATA_SOURCES.md) before publishing provider-backed results.

## Hosting

Version 1.4 includes a production entry point and a single-instance Render blueprint with persistent SQLite storage, secure cookies, host validation, request/concurrency limits and a bounded cache. The public simulation budget is 12 million return cells (paths × future months × assets); the standalone engine's hard limit remains 24 million. These controls bound workload without changing the portfolio accounting or bootstrap method.

Follow [the deployment guide](docs/DEPLOYMENT.md) to review the paid service configuration, deploy from GitHub, verify persistence and connect `portfolio.ethangyetvai.com`. Automatic deployments are initially disabled. The domain's root can later serve a personal website linking to the app. A successful local test suite does not replace checking the actual hosting environment, provider permissions and runtime memory.

## Testing

Run the automated test suite from the project root using the virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux, use `.venv/bin/python -m pytest -q`. The tests cover deterministic calculations, data alignment, validation, benchmark handling, portfolio accounting, reproducibility, and web application behavior. A passing suite does not guarantee the correctness of all external market observations or future investment outcomes.

For frontend allocation and quick-run tests, install Node.js 24 and run `node --test tests/js/*.test.cjs`. These tests use Node's built-in test runner and need no npm packages. Node is needed for these checks, not for running the Flask application.

## Sources and limitations

- [Yahoo Finance](https://finance.yahoo.com/) through the [yfinance](https://ranaroussi.github.io/yfinance/) Python library, for adjusted prices and available security metadata.
- [Federal Reserve Economic Data (FRED)](https://fred.stlouisfed.org/) for historical Treasury yields, including [DGS3MO](https://fred.stlouisfed.org/series/DGS3MO).
- [METHODOLOGY.md](METHODOLOGY.md) for formulas, assumptions, and detailed limitations.

Portfolio Builder is an educational and research application, not a brokerage platform, investment recommendation, or guarantee of future results. The model is subject to historical-sample and survivorship bias. Taxes, transaction costs, withdrawals, and inflation-adjusted future wealth are outside the current scope. Market data and ETF disclosures can be incomplete. Public deployment defaults to synthetic data because enabling a provider does not establish permission to redistribute its observations. Credentials, personal CSV files, local databases, and the virtual environment should not be committed to version control.

## Development and AI assistance

I defined the project concept and requirements, directed feature selection and interface revisions, assembled and customized the application locally, worked through testing and troubleshooting, and recorded and edited the demonstration video. OpenAI's ChatGPT provided substantial assistance with architecture, generated substantial portions of the HTML, CSS, JavaScript, automated tests, and documentation, and assisted with debugging and subsequent version updates. This was not solely unaided implementation.

The v1.4 production preparation and v1.5 interface update were also AI-assisted, including server/configuration changes, allocation controls, tests, deployment configuration and documentation. The changes are intended to be reviewed through the repository's pull-request workflow.
