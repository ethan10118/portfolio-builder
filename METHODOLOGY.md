# Financial methodology

Portfolio Builder explores a user-selected portfolio under disclosed
assumptions. Its results do not establish that an allocation will achieve the
median scenario or any other outcome.

## Data and eligible investments

The initial universe is USD-priced stocks and ETFs on supported US exchanges.
Portfolio weights are positive and total 100%; there is no borrowing, shorting,
currency conversion, or brokerage execution. Explicitly identified leveraged
or inverse funds are rejected, but name-based screening does not audit every
fund's strategy. Users must understand the products they select.

Three providers share the same interface: live Yahoo Finance, local CSV files,
and a fixed synthetic demo. Demo prices and exposure weights are invented
teaching fixtures. Real ticker labels do not make them actual market history.
The public deployment starts in synthetic mode; local development retains
the live adapter. Provider availability is a deployment setting, separate from
the validity of the financial calculations and the right to display source data.

Yahoo history requests `auto_adjust=True`. Return calculations use adjusted
close ratios, consistent with [Yahoo's split and dividend adjustment
description](https://help.yahoo.com/kb/SLN28256.html). These are a
**provider-based total-return proxy**: structural checks cannot prove that every
corporate action or reinvestment convention is correct. CSV users explicitly
declare `total_return_adjusted`. Distributions are never added a second time.

A 5-, 10-, or 15-year window requires 61, 121, or 181 prices respectively.
`engine/data.py` establishes actual NYSE month-end sessions, excludes the
unfinished calendar month, and requires each selected asset on every required
date. It rejects missing, duplicate, nonpositive, or invalid observations;
there is no interpolation, forward fill, or silent shortening. A user must
choose another window or asset. Positive prices imply simple returns above
−100%; exact total-loss and zero-wealth recovery cases are outside this version.

Price/profile cache entries expire after 24 hours and search entries after
15 minutes. Expired data never silently substitute for a failed request.
Original retrieval timestamps remain attached to cached observations.
The cache has entry and payload budgets and removes expired/old entries as
needed. FRED caching is disabled by default; see
[data-source terms and availability](docs/DATA_SOURCES.md).

## Holdings and contributions

For asset `i`, month `t` has simple return:

`r[i,t] = adjusted_price[i,t] / adjusted_price[i,t-1] - 1`.

Initial capital is allocated at target weights. Each subsequent month uses the
same ledger for history and simulation:

1. Grow each holding by its own asset return.
2. Add the scheduled end-of-month contribution at target weights.
3. Rebalance all holdings to target weights if a rebalance is due.

Monthly, quarterly, and annual events occur every 1, 3, or 12 **elapsed months
from inception**, not at named calendar-quarter boundaries. The entered amount
is the amount per event. “None” disables rebalancing; new deposits still follow
target weights. Fractional holdings are supported. Taxes, transaction costs,
withdrawals, and separately charged advisory fees are excluded. Fund expenses
already reflected in provider prices are not deducted again.

Deposited capital equals initial capital plus recurring deposits. Net gain is
wealth minus deposited capital; it is not a time-weighted percentage return.
Historical and future calculations are separate experiments: the future starts
again at the entered initial capital, not at the historical ending wealth.

## Historical statistics

Each portfolio monthly return is pre-deposit ending value divided by the
previous post-deposit value, minus one. Chain these returns into a growth index
`G`, beginning at 1. This removes the deposit itself from measured return.
However, deposits allocated at target weights can change subsequent portfolio
composition when rebalancing is infrequent; time-weighting does not erase that
economic effect.

| Statistic | Implemented definition |
| --- | --- |
| Cumulative return | `G[end] - 1` |
| CAGR | `G[end] ** (12 / number_of_months) - 1` |
| Annualized volatility | Sample standard deviation of monthly returns, multiplied by `sqrt(12)` |
| Maximum drawdown | Minimum of `G[t] / running_max(G)[t] - 1`, including initial `G=1` |
| Sharpe | Mean monthly excess return divided by its sample standard deviation, multiplied by `sqrt(12)` |

One benchmark is shared by the portfolio and every selected asset over the
same aligned months. With an explicit constant annual **effective** risk-free
assumption, its monthly equivalent is `(1 + annual_rate) ** (1/12) - 1`.
An explicitly entered zero is a valid manual assumption. It is not a measured
historical Treasury investment return.

For nonsynthetic data, automatic mode can use FRED's DGS3MO three-month
Treasury constant-maturity quote when that provider is enabled. For each
monthly price interval, the engine chooses the latest valid observation on or
before the previous price date, with a maximum age of seven calendar days.
It divides the annual percentage quote by 100 and multiplies by a simple
ACT/ACT calendar-year fraction: actual days in each calendar year divided by
365 or 366, summed across years. The interval includes its starting date and
excludes its ending date. The selected quote stays constant within the month.
This is a **yield-derived cash proxy**, not a realized Treasury-bill total
return or an executable roll strategy.

Automatic mode uses the latest available source vintage. The observation-date
cutoff prevents selecting a later observation, but does not establish what had
actually been published at a historical decision time. Missing or stale
benchmark coverage disables automatic Sharpe for the analysis; it is never
filled with zero or backfilled from the future. Synthetic histories require
an explicit manual assumption to illustrate Sharpe. When FRED is disabled,
the manual assumption remains available. Benchmark observations, conversion
conventions and a separate SHA-256 fingerprint are returned with the result.

Undefined ratios, including zero excess-return volatility, are reported as
unavailable. The differential-return definition follows
[William Sharpe's explanation](https://stanford.edu/~wfsharpe/art/sr/SR.htm).
Square-root annualization is conventional descriptive scaling and does not
correct serial correlation. Drawdown observes monthly closes; intramonth losses
can be larger. Correlations use the same aligned asset-return sample.

## Future distribution and chart boundary

The first model is a joint, non-circular moving-block bootstrap. It samples
contiguous historical rows with replacement and retains all asset columns
together. This preserves contemporaneous dependence and serial behavior within
a block; dependence across newly joined block boundaries is not preserved.
Defaults are three-month blocks and seed 42, with 4,000 paths for the 15-asset
live starter and 10,000 paths for the five-asset synthetic starter. These are
transparent settings, not statistically calibrated forecasts. At least 60 aligned monthly
returns are required. A fixed seed reproduces the result for unchanged inputs
and software; the result bundle records the input matrix and its SHA-256 hash.

The interface offers 1-, 3-, 6- and 12-month block lengths. One-month blocks
retain contemporaneous cross-asset observations but not historical dependence
across successive months. Longer blocks retain consecutive observations within
each block; they are not automatically better or calibrated to this portfolio.
Selecting a block length changes this modeling assumption, not the return or
contribution accounting. Saved custom lengths supported by the engine remain
preserved and disclosed in the editor. Quick runs retain the selected length;
completed chart and outcome labels use the executed model metadata. Changing a
tile alone invalidates the previous result and requires a new analysis.

Longer blocks need not widen the simulated distribution. Their effect depends
on the historical sequence, including the direction of serial dependence, and
on finite simulation sampling. Non-circular blocks also give observations near
the edges of the historical window fewer eligible placements than interior
observations, so the sampled return distribution can change with block length.

Future horizons are capped at ten years. The engine's hard workload cap is
24 million return cells, where cells = paths × future months × selected assets.
The public application defaults to a smaller 12-million-cell budget. Requests
over the installed budget are rejected; the requested simulation is not
silently shortened or computed on fewer assets. These are operational limits,
not statistical confidence guarantees. Fresh starter presets choose a supported
path count within the installed budget. Existing saved settings are preserved;
the user must select a compatible path count or portfolio before analysis.

The shared ledger turns generated returns into wealth. Percentiles are computed
at each date, including the initial point. A sequence of marginal medians need
not be one realizable path. Reported loss probability is the simulated fraction
ending below initial capital plus all deposits, in nominal dollars.

The engine retains its original summary of 60 common, equal-dollar bins and
also returns 160 common logarithmic value bins. Both span the full simulated
minimum to maximum, including the initial value. The interface uses the latter
to resolve proportional changes over long horizons. Logarithmic bins have
unequal dollar widths; their boundaries are explicit in the chart and hover
labels. For either summary, each date's counts are divided by the number of
paths and sum to one. Color represents probability **per bin**, not density
per dollar. No paths are discarded, winsorized, or visually smoothed.

Histogram edges, the visible vertical range, and the color maximum are fitted
separately for each result. Shapes and colors are therefore not a fixed-scale
comparison between runs. Use the dollar percentiles and exported results to
assess numerical differences between block lengths; similar silhouettes alone
do not establish that the same paths were sampled.

The initial value is known, so the chart starts the colored surface with the
first future month. Each colored column represents a month-end distribution
and occupies the interval leading up to that month-end; its hover label gives
the endpoint date and dollar boundaries. These columns are marginal
distributions, not probability distributions over the time interval or
individual simulated trajectories.

The initial vertical viewport includes all displayed historical lines, future
5th and 95th percentiles, the contribution path, and the anchor. This can place
rare simulated outcomes outside the visible window; it does not remove them
from any calculation. **All simulated outcomes** expands the viewport to
include the complete histogram range. **Reset view** restores the initial
viewport for the current result. The chart defaults to a logarithmic vertical
axis, with a linear-axis option; changing the axis does not change wealth,
bin probabilities, percentiles, or other results. The logarithmic axis is
supported because this version requires positive starting capital and prices,
nonnegative contributions, and no withdrawals.

The 5th and 95th percentiles are not worst and best possible outcomes, and the
full simulated range is not the full range of possible future market outcomes.
Historical selection, survivorship, changing markets, and missing tail events
limit interpretation.

Past asset lines are `100 × price[t] / price[anchor]`; the portfolio line uses
the same normalization of its time-weighted growth index. Their convergence at
100 is a plotting convention. Future values are displayed as
`100 × wealth / initial_capital`, including deposits. The boundary therefore
changes meaning from normalized historical investment return to future wealth.
The anchor is the last observed completed month, not necessarily today. Future
dates are monthly scenario labels, not predicted trading sessions. All dollars
are nominal; no inflation path is assumed.

## Exposure and interest rates

Known security exposure is direct weight plus each fund weight multiplied by
its disclosed holding weight. Exact listed-security symbols are combined;
share classes and cross-listings are not merged into issuers. Partial fund
holdings stay partial, and unknown remainder is never extrapolated. Current
snapshots do not reconstruct historical ETF constituents.

Sector aggregation requires a known denominator. Equity-only fund percentages
are multiplied by the fund's equity fraction; whole-fund percentages already
use the fund denominator. Fund sector totals and top holdings are not counted
twice. Unverified Yahoo sector denominators are omitted. Exposure coverage and
missing snapshot dates remain visible; retrieval date is not holdings date.

Rate scenarios require a user-entered effective or modified duration, source,
observation date, and nominal/real yield type. These entries are assumptions,
not automatically verified issuer data. Nominal Treasury/bond holdings use
nominal shifts; TIPS use real shifts. The first-order approximation is
`price_change_fraction = -duration × yield_change`, with basis points divided
by 10,000. Dollar effects use initial capital and target weights. The surface
combines shifts from −100 to +100 basis points for covered holdings only.
[FINRA explains the duration relationship](https://syndication.finra.org/content/duration-what-interest-rate-hike-could-do-your-bond-portfolio).

This is an immediate sensitivity approximation, excluding convexity, income,
inflation accrual, reinvestment, and credit-spread effects. Unmodeled assets are
not assumed immune. Stale duration dates receive a warning. Individual bond
ladders and promised maturity payouts are not modeled.

Optional [FRED observations](https://fred.stlouisfed.org/docs/api/fred/series_observations.html)
provide nominal/real yield comparisons, CPI context and the explicitly defined
Sharpe cash proxy above. The comparison offers 5-, 10- and 15-year windows;
nominal Treasury quotes and the ten-year real yield remain separately labeled.
These rates are not treated as bond investment-return histories. The provider
uses the latest available data vintage, not historical publication-time
information. The public configuration disables FRED until the operator
chooses to enable it after reviewing source terms and application notices.
See [data sources and permissions](docs/DATA_SOURCES.md).
