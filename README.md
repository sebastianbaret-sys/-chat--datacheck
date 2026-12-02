# Automated Global Stock Screener

A GitHub Actions-powered research screener for the United States, Europe and Asia. It refreshes verified fundamentals, tracks actual extended-hours prices, keeps timestamped regional reports, and publishes a static HTML dashboard.

## Configure data providers

In **Settings → Secrets and variables → Actions**, add:
- `FMP_API_KEY` — Financial Modeling Prep API key (company universe, quarterly financials and EPS consensus/earnings data).
- `POLYGON_API_KEY` — Polygon/Massive Stocks API key with historical minute aggregates and extended-hours coverage.

Provider plans and endpoint access differ. The app records endpoint/data limitations and does not fabricate missing estimates or prices. It excludes a company when any List 1 criterion cannot be verified.

## Schedule and run

The workflow uses UTC cron entries for each regional market window (including both UTC offsets across DST), then verifies the configured local time before running: fundamentals refresh two hours before open and after-hours capture at US 20:00 New York, Europe 18:30 Brussels, and Asia 16:00 Tokyo. Scheduled runs do not call financial APIs outside those windows. GitHub scheduled actions may be delayed; reports show actual timestamps. Use **Actions → Global Stock Screener → Run workflow** to trigger a manual run.

Local run (Python 3.11+):

```bash
pip install -r requirements.txt
export FMP_API_KEY='...'
export POLYGON_API_KEY='...'
python src/screener.py --mode all
```

Optional: `--region us|europe|asia`, `--mode premarket|afterhours|all`.

## Rules

List 1 requires USD market cap >= $2B, latest reported quarterly revenue growth >=10% YoY, and actual EPS strictly above consensus for that same quarter. EPS beat percentage is `(actual-consensus)/abs(consensus)*100`; consensus of zero is not scored. Companies are deduplicated by provider company identity where possible.

Lists 2/3 compare regular-session close to the latest same-day extended-hours minute aggregate. A real extended-hours observation is required; delayed/indicative quotes are not treated as trades. +5% and -5% are inclusive thresholds. Other companies remain in List 1 marked `*` with check date. A symbol cannot appear in both lists.

## Files and history

- `data/universe/{region}.json` — latest verified qualifying universe
- `data/state/{region}.json` — change history for entering/leaving the universe
- `reports/YYYY-MM-DD/{region}-{mode}.json` and `.html` — archived snapshots
- `docs/index.html` — dashboard and report history

The workflow commits generated reports and dashboard updates to the default branch. The system starts with no presumed qualifying companies; first run builds the verified universe.

## Coverage and limitations

Regional exchange/country lists are configured in `config/regions.json`; provider support and API plans constrain exhaustive coverage. This is not a claim that every listing worldwide is covered. Provider data may be revised, thin after-hours liquidity can distort moves, and GitHub cron is not guaranteed to execute at an exact minute. Every report states timestamps and missing/closed-market conditions. Research tool only; no buy/sell recommendations.

## Publish the HTML dashboard

In **Settings → Pages**, set **Build and deployment → Source** to **GitHub Actions**. The workflow publishes `docs/index.html` and the archived reports after scheduled/manual runs. If GitHub Pages is unavailable for this private repository on your plan, use the dashboard file directly from the repository.
