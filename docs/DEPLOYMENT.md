# Deployment guide

Version 1.4 prepares this Flask application for a small, single-instance public demonstration. It does not create a hosting account, purchase a plan, change DNS, or authorize redistribution of market data.

## Run locally first

Install Python 3.12, open the repository folder in VS Code, and run these commands in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe serve.py
```

Open http://127.0.0.1:5000. Stop the server with Ctrl+C. `serve.py` uses Waitress on Windows and Linux; `app.py` remains a local development entry point. Node.js is needed only for the optional JavaScript syntax check, not to run the application.

## Configuration

Set production values in the host's environment settings. Do not upload a local `.env`, session key, virtual environment, or personal database to GitHub.

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `production` enables production configuration checks and limits. Local default: `development`. |
| `INSTANCE_PATH` | Absolute private runtime directory. On Render use `/var/data/portfolio-builder`, under the persistent disk. |
| `SECRET_KEY` | Stable, randomly generated secret of at least 32 characters. The blueprint generates it. Changing it invalidates existing browser sessions. |
| `TRUSTED_HOSTS` | Comma-separated hostnames, without schemes or paths. The app also accepts the exact Render hostname supplied through `RENDER_EXTERNAL_HOSTNAME`. |
| `PORT` | Waitress port; use the value Render supplies. Production fallback is `10000`; local fallback is `5000`. |
| `HOST` | Listener address. Production defaults to `0.0.0.0`; local use defaults to `127.0.0.1`. |
| `TRUSTED_PROXY` | Optional trusted upstream IP. `*` is reserved for an isolated trusted-ingress environment such as this Render configuration. |
| `TRUSTED_PROXY_COUNT` | Verified number of trusted proxy hops when proxy trust is enabled; default `1`. Do not increase it by guesswork. |
| `LIVE_DATA_ENABLED` | Yahoo adapter availability. Default `1` locally and `0` in production. Enabling access does not establish data rights. |
| `FRED_ENABLED` | Optional Treasury/macro retrieval. Default `1` locally and `0` in production. |
| `FRED_API_KEY` | Optional private FRED API credential; never exposed to the browser. |
| `FRED_CACHE_ENABLED` | Default `0`. Do not enable persistent FRED caching without resolving the applicable provider terms. |
| `CSV_DIRECTORY` | Operator-managed directory containing an authorized CSV dataset and `assets.json`; there is no public upload endpoint. |
| `MAX_SIMULATION_CELLS` | Public default `12000000`: paths × future months × selected assets. This is a workload limit, not a guarantee of process memory usage. |
| `RATE_LIMIT_ENABLED` | Defaults to `1` in production and `0` locally. Keep it enabled for the public service. |

The production cookie uses HTTPS, HttpOnly, and SameSite=Lax. The app validates hosts and applies its own CSRF and request limits. Waitress processes only the explicitly trusted forwarded headers. Do not add another proxy-fixing layer without reviewing the full proxy chain.

## Create the Render service when ready

1. Review the v1.4 pull request, ensure its automated checks pass, and merge it.
2. Sign in to Render and connect the private `ethan10118/portfolio-builder` repository. Create a Blueprint from the repository's `render.yaml` on `main`.
3. Review the proposed paid compute and disk costs before confirming creation. The configuration requests one `0.5c-512mb` web instance and a 1 GB persistent disk. Monitor actual memory and latency after deployment; a larger compute plan may be necessary for your traffic or enabled providers.
4. Keep the initial public provider settings at their documented defaults. The bundled synthetic dataset is visibly labeled. Read [Data sources and permissions](DATA_SOURCES.md) before enabling market-data adapters.
5. Render installs `requirements.txt` and runs `python serve.py`. The app initializes SQLite at runtime, when the disk is mounted. Do not initialize this database in a build or pre-deploy command.
6. Check the build and runtime logs. Open the assigned `https://...onrender.com` address, verify `/health` returns status `ok`, run a synthetic portfolio, save it, reload, and verify it survives a service restart.

Automatic deployments are initially off. Deploy reviewed changes manually; after a successful launch, `autoDeployTrigger: checksPass` is an available option. The configuration intentionally uses one process with four Waitress threads. Request counters and analysis gates are process-local, and the persistent disk belongs to one instance. Do not add workers or replicas without replacing those controls and revisiting storage.

Production uses continuously replenishing token buckets with the following per-minute rates and initial burst capacities. Each request also consumes the general API budget. Client identity is the WSGI remote address after explicitly trusted proxy handling; users sharing an address share that budget.

| Category | Per client | Across the process |
| --- | ---: | ---: |
| All API requests | 120 | 600 |
| Analyze/export | 6 | 30 |
| Asset search | 40 | 180 |
| Treasury/macro reads | 10 | 40 |
| Save/delete | 30 | 120 |

One analysis and two optional provider-read requests may be active at a time. These application controls complement the host's ingress protection; they are not a guarantee against every kind of abusive traffic. See [local resource measurements](AUDIT_GUIDE.md#local-resource-measurements-for-v14) for the measured synthetic cases and their limits.

Render disks preserve only files beneath their mount point. They also prevent zero-downtime deployment: expect a short interruption during restarts or releases. See [Render's disk documentation](https://render.com/docs/disks).

## Connect portfolio.ethangyetvai.com

First verify the application on its assigned Render address.

1. Add `portfolio.ethangyetvai.com` under the Render service's custom-domain settings.
2. In Cloudflare DNS, add a **CNAME** with name `portfolio` and target equal to the actual assigned `...onrender.com` hostname. Use **DNS only** during verification.
3. Resolve any conflicting records for that subdomain only. Leave the root domain, mail records, and other applications alone.
4. Return to Render, verify the domain, and wait for its TLS certificate to become valid.
5. Open `https://portfolio.ethangyetvai.com`, run an analysis, and save/reload a test portfolio. The browser workspace is specific to this hostname; saves from `onrender.com` will not automatically follow it.

The root `ethangyetvai.com` can later host a personal website linking to this application. DNS-only avoids adding another proxy layer; review proxy handling if you enable Cloudflare proxying later. Render's [Cloudflare guide](https://render.com/docs/configure-cloudflare-dns) describes verification and optional proxying.

## Operations and recovery

Keep the secret stable, monitor memory and disk use, and test a saved portfolio after deployments. Saved workspaces use a browser cookie rather than a user account; clearing cookies or changing browsers does not recover an old workspace. Users should export important configurations/results.

Back up SQLite with SQLite's online backup API or with the service stopped. Copying only a live `.sqlite3` file can miss transactions in its WAL. Protect and store backups separately from the service; verify a restore into a temporary directory before relying on it. Render disk snapshots are useful infrastructure recovery, not a substitute for a tested database backup process. Rolling back code does not undo database changes, so inspect migration notes before any rollback.

GitHub Actions tests run without live market-data requests or deployment credentials. Passing them validates covered behavior, not a cloud deployment, provider availability, or data permissions. After launch, check the actual hostname, HTTPS cookies, persistence, a busy-response case, and an exported result.

## Official references

- [Render web services and port binding](https://render.com/docs/web-services)
- [Render Blueprint specification](https://render.com/docs/blueprint-spec)
- [Render Python version selection](https://render.com/docs/python-version)
- [Render custom domains](https://render.com/docs/custom-domains)
- [Waitress configuration](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html)
- [Flask security considerations](https://flask.palletsprojects.com/en/stable/web-security/)
