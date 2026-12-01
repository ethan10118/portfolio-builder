# Data sources and permissions

The public deployment configuration starts with the bundled synthetic demonstration. Real market-data integrations remain available for separately configured use. A working API call, a paid hosting plan, or an open-source client library does not establish permission to redistribute the underlying data.

## Synthetic demonstration

Files under `data/demo/` are generated teaching fixtures with explicit synthetic metadata. Their ticker labels do not turn them into real company histories or current fund holdings. Use this mode to demonstrate the interface and numerical workflow. Regenerating the fixtures changes their sample, not the model's financial validity.

## Yahoo through yfinance

The adapter requests adjusted prices and optional profiles. It may receive incomplete metadata, rate-limit errors, or unavailable histories; the application does not replace failed market observations with synthetic prices.

The [yfinance maintainers' notice](https://github.com/ranaroussi/yfinance/blob/main/README.md) distinguishes the library's code license from rights to downloaded data and describes Yahoo's API as intended for personal use. Review [Yahoo's applicable terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) and any data-provider agreements before offering this adapter on a public website. The repository does not include a Yahoo redistribution license. `LIVE_DATA_ENABLED=1` enables the adapter; it does not certify rights or availability.

## FRED Treasury and macro data

FRED is optional and is disabled in the public blueprint. When enabled, the application uses an API key if configured, otherwise the documented provider implementation uses the public download endpoint. These transports have different access mechanics; neither bypasses the applicable terms.

FRED's [current full terms](https://fred.stlouisfed.org/legal/) include restrictions concerning API-content caching and redistribution, series-specific rights, attribution, and notices for applications used by others. Accordingly, persistent FRED caching is disabled by default. Review the current terms and the source/notes for every enabled series before changing that setting or publishing a FRED-backed service.

Where the FRED API is enabled, retain the required non-endorsement notice:

> This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.

Also provide the current terms link and any required application terms/privacy information. Preserve source labels, units, observation dates, and retrieval timestamps. A public-domain series label does not override the service's access terms. Treasury yields are quoted annual rates, not bond total returns; the application's historical Sharpe benchmark uses the separately documented yield-derived cash proxy.

## Operator-supplied CSV

Use CSV mode for a dataset you have the right to use and display. The file format and metadata contract are in [the CSV guide](../data/csv/README.md). State the actual source, retrieval time, adjustments, and any synthetic status. Setting `adjustment` in metadata asserts that the source was verified; the application cannot independently establish dividend/split adjustment accuracy or licensing from the label.

These deployment defaults make the unresolved provider choices explicit. They are not a legal opinion or a claim that every possible installation complies with all provider agreements.
