# Browser API

This is a same-origin browser API, not a credentialed public data service. Start with `GET /api/bootstrap`, retain the session cookie, and send its `csrf_token` as `X-CSRF-Token` on every modifying request. JSON bodies use `Content-Type: application/json`; the request-body limit is 64 KiB.

| Method and path | Request | Result |
| --- | --- | --- |
| `GET /health` | None | Version and basic database readiness; no external provider call. |
| `GET /api/bootstrap` | None | Workspace portfolios, CSRF token, available modes, examples, `examples_by_mode`, defaults and current limits. |
| `GET /api/search` | `q` of 1–80 characters; `mode` | Available ticker/name matches from the selected enabled provider. |
| `POST /api/analyze` | Complete portfolio configuration | Historical statistics, scenarios, exposures, sources, assumptions and input snapshot. |
| `POST /api/portfolios` | `{name, config, id?}` | Saved portfolio record; omitting `id` creates a new record. |
| `DELETE /api/portfolios/<id>` | None | Deletes a portfolio belonging to this browser workspace. |
| `GET /api/macro` | None | Optional FRED context or an explicit unavailable response. |
| `GET /api/rates/history` | `years=5`, `10`, or `15`; optional `end` | Optional Treasury comparison with dates, units and source details. |
| `POST /api/export` | Complete portfolio configuration | Recomputed historical CSV attachment. |

Use the configuration object returned by bootstrap as the starting contract. Positions contain `symbol` and fractional `weight`; weights must total one. Configuration includes capital, contributions, frequencies, lookback, horizon, paths, block length, seed, optional manual risk-free rate, data mode and optional duration inputs. See `PortfolioConfig.from_dict` and `validate_duration_inputs` for exact validation. Unknown or unavailable values are not silently supplied by the browser.

`examples_by_mode` maps enabled source IDs to quick-run choices. Entries contain stable `id`, `title`, `description`, `name`, and complete `config`. The IDs are `diversified`, `balanced`, `equity`, and `two-fund`; a missing entry means that preset is unavailable for that source. Demo omits `diversified`, and CSV includes only presets whose constituents appear in its local manifest. Preset configs use the current host's simulation budget. Bootstrap loads metadata only; `POST /api/analyze` obtains the required observations. The original `examples` field remains an alias for the initial mode's choices.

Result `schema_version` remains `1.0` in release 1.5.1. A JSON `null` represents an unavailable/undefined statistic; it is not zero. Read `warnings`, `synthetic`, `provenance`, `as_of` and `history.risk_free` alongside values. An input hash fingerprints aligned returns, not every external fact; benchmark provenance has its own identity.

For the block bootstrap, `config.block_months` records the validated request and `projection.model.block_months` records the executed sampler setting. The browser labels completed results using the latter. To compare block choices, hold the input snapshot, portfolio and other settings fixed; changing the block length can change the projection but must not change historical calculations. Repeating the same inputs and seed reproduces the projection for unchanged software.

Typical errors are `400` for invalid input, `403` for CSRF failure, `404` for a portfolio outside the current workspace, `413` for an oversized request, `422` for unusable data, `429` for a busy service or request limit, and `503` for a disabled optional service or failed readiness check. Respect `Retry-After` when supplied. Errors do not authorize retrying a rejected data source through another endpoint.

No route accepts an arbitrary remote URL, database path, or browser-uploaded CSV. Operator data-directory configuration is separate from public input. Portfolio access is scoped to the signed session, with no cross-browser login/recovery feature.
