# nq-backtest-program

A Python framework for backtesting intraday strategies on Nasdaq-100 (NQ) futures, with a strong focus on data validation before any strategy is tested.

> **Status: work in progress.** The data loading and validation layer is in place. No strategy results are published yet, and none should be treated as evidence of profitability.

## Goals

- Load 5-minute NQ futures data reliably and reproducibly
- Make time handling explicit (no silent timezone or date-format assumptions)
- Validate data quality before running any backtest
- Keep strategy logic separate from data handling

## Current features

- CSV loader for semicolon-separated files without a header row
- Day/month/year date parsing
- Fixed-offset timestamp handling (UTC-6, no DST) converted to `America/New_York`
- Removal of exact duplicate rows
- Load check that writes a JSON report to `output/`

## Data

Market data is **not included** in this repository. The project was developed against a 5-minute NQ dataset from a third-party vendor. Redistribution terms of that data are unclear, so no data files are committed.

To use the project, place your own CSV in a local data folder. Expected format:

- Delimiter: `;`
- No header row, 7 columns
- Date format: `DD/MM/YYYY`
- Timestamps: fixed UTC-6 offset (adjust the loader if your source differs)

Known data caveats:

- Contracts roll based on volume and prices are **not back-adjusted**, so roll gaps remain in the series.
- The candle timestamp convention (start vs. end of bar) is not yet confirmed and should be verified before strategy testing.

## Installation

```bat
git clone [https://github.com/lennox-lab/nq-backtest-program.git](https://github.com/lennox-lab/nq-backtest-program.git)
cd nq-backtest-program
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

Run the load check on your local data file. See the scripts in the repository for the exact entry point and arguments.

## Roadmap

- [ ] Confirm candle timestamp convention
- [ ] Session coverage and gap analysis
- [ ] Handling of contract roll gaps
- [ ] VWAP-based strategy test
- [ ] Re-test of the opening range breakout (ORB) with corrected dates
- [ ] Transaction costs and slippage model

## Disclaimer

This project is for research and education only. It is not financial advice. Backtests do not guarantee future results, and futures trading carries a substantial risk of loss.