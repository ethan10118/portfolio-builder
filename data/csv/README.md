# CSV input contract

CSV mode reads an operator-controlled directory. Put private files in `data/user/` locally, or set `CSV_DIRECTORY` to an absolute path. On a hosted service, use a persistent disk if the files must survive redeployment. The application has no browser CSV-upload endpoint.

For each supported ticker, supply `SYMBOL.csv` and one shared `assets.json`. Tickers are uppercase; stock/ETF prices must be in USD on a supported US exchange. Verify that your data agreement permits the intended use and display.

## Price files

Each CSV requires these columns:

```csv
date,adjusted_close
2025-01-31,100.00
2025-02-28,101.25
```

These two rows illustrate the format only; they are invented values and are not a usable five-year history. Dates use `YYYY-MM-DD`, must be unique, and represent exchange-local dates. Prices must be positive finite numbers already adjusted for splits and distributions. A raw close series with a renamed column does not meet the contract.

Provide every required completed NYSE month-end session, including the starting observation: 61 prices for five years, 121 for ten, or 181 for fifteen. Daily data is accepted and reduced to those exact sessions. Prices are not forward-filled and an earlier trading day is not substituted. If using a historical end month, configure that explicitly; missing newer data does not silently change the requested window.

## Metadata

This example describes an explicitly synthetic `SAMPLE.csv`; replace its fields with verified information for your own dataset:

```json
{
  "schema_version": 1,
  "assets": {
    "SAMPLE": {
      "symbol": "SAMPLE",
      "name": "Synthetic format example",
      "currency": "USD",
      "instrument_type": "EQUITY",
      "exchange": "NYSE",
      "source": "Invented documentation example; not market data",
      "retrieved_at": "2026-12-01T00:00:00+00:00",
      "adjustment": "total_return_adjusted",
      "synthetic": true
    }
  }
}
```

Required metadata keys are shown above; `synthetic` is optional for real data but must be a Boolean when provided. `instrument_type` is `EQUITY` or `ETF`. Accepted exchanges are `NYSE`, `NASDAQ`, `NYSE_AMERICAN`, `NYSE_ARCA`, and `CBOE_BZX`. `retrieved_at` must be an ISO timestamp with a timezone. Duplicate JSON keys, invalid numeric constants, missing required fields and unsupported instruments are rejected.

Optional exposure fields include `asset_class`, `sector`, `equity_fraction`, `sector_basis`, `sector_weights`, `holdings`, `as_of` and `warnings`. Keep unknown coverage unknown instead of manufacturing a full sector allocation. See `CSVProvider.profile` and the labeled demo metadata for structure; demo holdings are not real ETF disclosures.

Do not commit private datasets, vendor credentials or data whose distribution rights are unresolved. Enabling CSV mode confirms only file availability and validation, not external data quality or permissions.
