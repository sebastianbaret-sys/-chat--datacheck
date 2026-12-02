# Automated Global Stock Screener

A GitHub Actions-powered research screener for the United States, Europe and Asia. It publishes timestamped regional reports and a static HTML dashboard.

## Free-data mode (no upgrade required)

The screener now has a best-effort free fallback using Yahoo Finance through the `yfinance` Python package and a curated large-cap seed universe in `config/free_universe.json`. It can run without `FMP_API_KEY` or `POLYGON_API_KEY`.

Free-source caveats:
- Yahoo Finance is unofficial and may throttle, change fields, or omit quarterly statements, analyst EPS estimates, or extended-hours minute bars.
- The curated seed list is not a complete global listing universe. It checks these selected symbols only.
- List 1 companies are included only when market cap, quarterly revenue growth and reported EPS beat versus estimate can all be verified. Missing data is skipped, not guessed.
- After-hours changes are best-effort Yahoo observations when Polygon is not configured; they may be unavailable or delayed and are labeled as unofficial.
- For broader coverage and more reliable consensus/intraday data, paid provider endpoints may be needed. No code can bypass a provider's plan restrictions.

## Optional data-provider secrets

In **Settings → Secrets and variables → Actions**, you may configure:
- `FMP_API_KEY` — optional paid-source fundamentals and company universe. If FMP endpoints are restricted or return no qualifying rows, the screener retries the free Yahoo fallback.
- `POLYGON_API_KEY` — optional paid-source intraday/extended-hours aggregates. Without it, Yahoo extended-hours data is attempted.

Do not paste API keys into issues, chat, source files, or reports. If a key has been exposed, revoke it and create a new one.

## Schedule and run

The workflow uses UTC cron entries for regional market windows and checks local market time before running. Scheduled runs can be delayed; reports show actual timestamps. Use **Actions → Global Stock Screener → Run workflow** to trigger a manual run.

Local run (Python 3.11+):

```bash
pip install -r requirements.txt
python src/screener.py --mode all
```

Optional: `--region us|europe|asia`, `--mode premarket|afterhours|all`.

## Rules

List 1 aims to verify USD market cap >= $2B, latest reported quarterly revenue growth >=10% YoY, and actual EPS strictly above consensus for that quarter. EPS beat percentage is `(actual-consensus)/abs(consensus)*100`; consensus of zero is not scored. Companies are excluded when any criterion cannot be verified.

Lists 2/3 compare regular-session close to the latest same-day extended-hours observation. A real, verifiable bar is required; unavailable observations are not fabricated. +5% and -5% are inclusive thresholds. Other companies remain in List 1 marked `*` with check date. A symbol cannot appear in both move lists.

## Files and history

- `config/free_universe.json` — curated seed symbols for free-data fallback
- `data/universe/{region}.json` — latest verified qualifying universe
- `data/state/{region}.json` — change history for entering/leaving the universe
- `reports/YYYY-MM-DD/{region}-{mode}.json` and `.html` — archived snapshots
- `docs/index.html` — dashboard and report history

The workflow commits generated reports and dashboard updates to the default branch. The first run builds the verified universe.

## Coverage and limitations

Regional time zones and markets are configured in `config/regions.json`. The free fallback is a curated sample, not exhaustive worldwide coverage. Data can be revised, thin after-hours liquidity can distort moves, and GitHub cron is not guaranteed to execute at an exact minute. Reports record missing data and limitations. Research only; no buy/sell recommendations.

## Publish the HTML dashboard

In **Settings → Pages**, set **Build and deployment → Source** to **GitHub Actions**. The workflow publishes `docs/index.html` and archived reports after scheduled/manual runs.
