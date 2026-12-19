import argparse
from openpyxl.styles import Font, PatternFill
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

from config import (
    SYMBOL,
    INTERVAL,
    TIMEZONE,
    DEFAULT_PERIOD,
    DEFAULT_ATR_MULTIPLIER,
    DEFAULT_MAX_RANGE_ATR,
    DEFAULT_SIMULATIONS,
    STARTING_CAPITAL
)
from data_loader import load_local_data
from strategies import orb_first_candle

STRATEGIES = {
    "orb_first_candle": orb_first_candle.run_backtest
}

ALL_BACKTESTS_FILE = Path("results/all_backtests_summary.csv")
ALL_BACKTESTS_EXCEL = Path("output/all_backtests.xlsx")


def load_data(period):
    local_data = load_local_data()

    if not local_data.empty:
        print("Verwende lokale CSV-Daten aus data/raw.")
        return local_data

    print("Keine lokalen CSV-Daten gefunden.")
    print(f"Lade Daten von Yahoo Finance: {SYMBOL} ({period}, {INTERVAL}) ...")

    data = yf.download(
        SYMBOL,
        period=period,
        interval=INTERVAL,
        progress=False,
        auto_adjust=False
    )

    if data.empty:
        raise ValueError("Keine Marktdaten erhalten.")

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    data = data.tz_convert(TIMEZONE)

    print(f"{len(data)} Kerzen von Yahoo geladen.")
    return data


def split_data(data, train_split):
    if not 0 < train_split < 1:
        raise ValueError("train_split muss zwischen 0 und 1 liegen.")
    data = data.sort_index()
    from config import SESSION_START, SESSION_END
    session = data.between_time(SESSION_START, SESSION_END, inclusive="left")
    days = sorted(set(session.index.date))
    split_index = int(len(days) * train_split)
    if not 1 <= split_index < len(days):
        raise ValueError("Zu wenige Tage für diese Aufteilung.")
    boundary = days[split_index]
    train = data[data.index.date < boundary].copy()
    test = data[data.index.date >= boundary].copy()
    print(f"Training: {days[0]} bis {days[split_index-1]}")
    print(f"Test: {boundary} bis {days[-1]}")
    print("Trennung nach ganzen Tagen mit Session-Daten.")
    return train, test


def analyze_trades(trades, strategy_name, run_id, settings, sample_type):
    if trades.empty:
        trades = pd.DataFrame(columns=["date", "direction", "pnl"])
    real_trades = trades[trades["direction"].isin(["LONG", "SHORT"])]

    if real_trades.empty:
        return None, real_trades

    wins = real_trades[real_trades["pnl"] > 0]
    losses = real_trades[real_trades["pnl"] <= 0]

    summary = {
        "run_id": run_id,
        "strategy": strategy_name,
        "sample_type": sample_type,
        "period": "LOCAL_OR_DOWNLOADED_DATA",
        "engine_version": "session_fix_v2",
        "sample_data_start": settings[sample_type + "_start"],
        "sample_data_end": settings[sample_type + "_end"],
        "train_split": settings["train_split"],
        "atr_multiplier": settings["atr"],
        "max_range_atr": settings["max_range"],
        "data_start": str(real_trades["date"].iloc[0]),
        "data_end": str(real_trades["date"].iloc[-1]),
        "trading_days": len(trades),
        "executed_trades": len(real_trades),
        "skipped_days": len(trades) - len(real_trades),
        "wins": len(wins),
        "losses": len(losses),
        "winrate_percent": round(len(wins) / len(real_trades) * 100, 2),
        "total_pnl_points": round(real_trades["pnl"].sum(), 2),
        "average_pnl_points": round(real_trades["pnl"].mean(), 2),
        "best_trade_points": round(real_trades["pnl"].max(), 2),
        "worst_trade_points": round(real_trades["pnl"].min(), 2)
    }

    return summary, real_trades


def run_block_bootstrap_monte_carlo(real_trades, simulations, block_size):
    if real_trades.empty:
        return {
            "simulations": simulations,
            "historical_trades": 0,
            "block_size": block_size,
            "profitable_scenarios": 0,
            "losing_scenarios": simulations,
            "profitable_percent": 0.0,
            "average_scenario_pnl": 0.0,
            "median_scenario_pnl": 0.0,
            "percentile_5": 0.0,
            "percentile_25": 0.0,
            "percentile_75": 0.0,
            "percentile_95": 0.0,
            "best_scenario_pnl": 0.0,
            "worst_scenario_pnl": 0.0
        }, np.array([])

    pnl_values = real_trades["pnl"].to_numpy()
    number_of_trades = len(pnl_values)

    if block_size <= 0:
        raise ValueError("block_size muss mindestens 1 sein.")

    if block_size > number_of_trades:
        block_size = number_of_trades

    number_of_blocks = int(np.ceil(number_of_trades / block_size))

    rng = np.random.default_rng(42)

    block_starts = rng.integers(
        0,
        number_of_trades - block_size + 1,
        size=(simulations, number_of_blocks)
    )

    scenario_results = np.zeros(simulations)

    for i in range(simulations):
        sampled_pnl = []

        for start in block_starts[i]:
            end = start + block_size
            sampled_pnl.extend(pnl_values[start:end])

        sampled_pnl = sampled_pnl[:number_of_trades]
        scenario_results[i] = np.sum(sampled_pnl)

    profitable = int(np.sum(scenario_results > 0))

    result = {
        "simulations": simulations,
        "historical_trades": number_of_trades,
        "block_size": block_size,
        "profitable_scenarios": profitable,
        "losing_scenarios": simulations - profitable,
        "profitable_percent": round(profitable / simulations * 100, 2),
        "average_scenario_pnl": round(float(scenario_results.mean()), 2),
        "median_scenario_pnl": round(float(np.median(scenario_results)), 2),
        "percentile_5": round(float(np.percentile(scenario_results, 5)), 2),
        "percentile_25": round(float(np.percentile(scenario_results, 25)), 2),
        "percentile_75": round(float(np.percentile(scenario_results, 75)), 2),
        "percentile_95": round(float(np.percentile(scenario_results, 95)), 2),
        "best_scenario_pnl": round(float(scenario_results.max()), 2),
        "worst_scenario_pnl": round(float(scenario_results.min()), 2)
    }

    return result, scenario_results


def save_run_to_all_backtests(summaries, real_trades, run_id):
    ALL_BACKTESTS_FILE.parent.mkdir(exist_ok=True)
    ALL_BACKTESTS_EXCEL.parent.mkdir(exist_ok=True)

    new_summaries = pd.DataFrame(summaries)

    if ALL_BACKTESTS_FILE.exists():
        all_summaries = pd.read_csv(ALL_BACKTESTS_FILE)
        all_summaries = pd.concat(
            [all_summaries, new_summaries],
            ignore_index=True
        )
    else:
        all_summaries = new_summaries

    all_summaries.to_csv(ALL_BACKTESTS_FILE, index=False)

    exists = ALL_BACKTESTS_EXCEL.exists()
    options = {"mode": "a", "if_sheet_exists": "replace"} if exists else {"mode": "w"}
    with pd.ExcelWriter(ALL_BACKTESTS_EXCEL, engine="openpyxl", **options) as writer:
        all_summaries.to_excel(writer, sheet_name="Vergleich", index=False)
        export = real_trades.copy()
        for column in export.columns:
            if column.endswith("time"):
                export[column] = export[column].astype(str)
        sheet_name = "T_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        export.to_excel(writer, sheet_name=sheet_name, index=False)
        for name in ["Vergleich", sheet_name]:
            worksheet = writer.sheets[name]
            worksheet.freeze_panes = "A2"
            for cell in worksheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill(fill_type="solid", fgColor="1F4E78")
            for cells in worksheet.columns:
                width = max(len(str(cell.value)) if cell.value is not None else 0 for cell in cells)
                worksheet.column_dimensions[cells[0].column_letter].width = min(width+3, 40)


def create_charts(real_trades, scenario_results, charts_folder, run_id):
    charts_folder.mkdir(exist_ok=True)

    plt.style.use("dark_background")

    if real_trades.empty:
        return

    equity = STARTING_CAPITAL + real_trades["pnl"].cumsum()

    plt.figure(figsize=(10, 5))
    plt.plot(real_trades["date"], equity, color="#4caf50", linewidth=2)
    plt.axhline(STARTING_CAPITAL, color="#888", linestyle="--")
    plt.title(f"Out-of-Sample Equity Curve - {run_id}")
    plt.ylabel("Startwert + kumulierter PnL in Punkten (kein Kontowert)")
    plt.xticks(rotation=45)
    plt.tight_layout()
    plt.savefig(charts_folder / f"{run_id}_equity_curve.png", dpi=150)
    plt.close()

    plt.figure(figsize=(10, 5))

    colors = [
        "#4caf50" if value > 0 else "#f44336"
        for value in real_trades["pnl"]
    ]

    plt.bar(range(len(real_trades)), real_trades["pnl"], color=colors)
    plt.axhline(0, color="#888", linestyle="--")
    plt.title(f"Out-of-Sample Trade Results - {run_id}")
    plt.ylabel("Punkte")
    plt.xlabel("Trade Nummer")
    plt.tight_layout()
    plt.savefig(charts_folder / f"{run_id}_trade_results.png", dpi=150)
    plt.close()

    if len(scenario_results) == 0:
        return

    plt.figure(figsize=(10, 5))
    plt.hist(scenario_results, bins=80, color="#2f81f7")
    plt.axvline(0, color="#f44336", linestyle="--")
    plt.title(f"Out-of-Sample Block Bootstrap Monte Carlo - {run_id}")
    plt.xlabel("Ergebnis in Punkten")
    plt.ylabel("Anzahl Szenarien")
    plt.tight_layout()
    plt.savefig(charts_folder / f"{run_id}_monte_carlo.png", dpi=150)
    plt.close()


def create_html_report(
    strategy_name,
    run_id,
    train_summary,
    test_summary,
    monte_carlo,
    test_trades,
    charts_folder,
    output_path
):
    trades_html = (
        test_trades.to_html(index=False)
        if not test_trades.empty
        else "<p>Keine Out-of-Sample-Trades.</p>"
    )

    train_html = (
        pd.DataFrame([train_summary]).to_string(index=False)
        if train_summary
        else "Keine In-Sample-Trades."
    )

    test_html = (
        pd.DataFrame([test_summary]).to_string(index=False)
        if test_summary
        else "Keine Out-of-Sample-Trades."
    )

    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Backtest Report - {run_id}</title>
        <style>
            body {{
                font-family: Arial, sans-serif;
                background: #111;
                color: #eee;
                padding: 30px;
            }}

            .box {{
                background: #1c1c1c;
                border: 1px solid #333;
                border-radius: 10px;
                padding: 20px;
                margin-bottom: 20px;
            }}

            table {{
                border-collapse: collapse;
                width: 100%;
                font-size: 13px;
            }}

            th, td {{
                border: 1px solid #444;
                padding: 6px;
                text-align: left;
            }}

            th {{
                background: #2a2a2a;
            }}

            img {{
                max-width: 100%;
                border-radius: 8px;
                margin-top: 10px;
            }}
        </style>
    </head>
    <body>
        <div class="box">
            <h1>Backtest Report: {run_id}</h1>
            <h2>In-Sample Ergebnis</h2>
            <pre>{train_html}</pre>
        </div>

        <div class="box">
            <h2>Out-of-Sample Ergebnis</h2>
            <pre>{test_html}</pre>
        </div>

        <div class="box">
            <h2>Out-of-Sample Equity Curve</h2>
            <img src="charts/{run_id}_equity_curve.png">
        </div>

        <div class="box">
            <h2>Out-of-Sample Trade Results</h2>
            <img src="charts/{run_id}_trade_results.png">
        </div>

        <div class="box">
            <h2>Out-of-Sample Block Bootstrap Monte Carlo</h2>
            <pre>{pd.DataFrame([monte_carlo]).to_string(index=False)}</pre>
            <img src="charts/{run_id}_monte_carlo.png">
        </div>

        <div class="box">
            <h2>Out-of-Sample Trades</h2>
            {trades_html}
        </div>
    </body>
    </html>
    """

    with open(output_path, "w", encoding="utf-8") as file:
        file.write(html)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--strategy",
        default="orb_first_candle",
        choices=STRATEGIES.keys()
    )

    parser.add_argument(
        "--period",
        default=DEFAULT_PERIOD
    )

    parser.add_argument(
        "--train-split",
        type=float,
        default=0.7
    )

    parser.add_argument(
        "--atr",
        type=float,
        default=DEFAULT_ATR_MULTIPLIER
    )

    parser.add_argument(
        "--max-range",
        type=float,
        default=DEFAULT_MAX_RANGE_ATR
    )

    parser.add_argument(
        "--simulations",
        type=int,
        default=DEFAULT_SIMULATIONS
    )

    parser.add_argument(
        "--block-size",
        type=int,
        default=5
    )

    args = parser.parse_args()

    strategy_name = args.strategy
    strategy_function = STRATEGIES[strategy_name]

    run_id = (
        f"v2_{strategy_name}_atr{args.atr}_range{args.max_range}_"
        f"split{args.train_split}_block{args.block_size}_"
        f"{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )

    results_path = Path("results")
    output_path = Path("output")
    charts_folder = output_path / "charts"

    results_path.mkdir(exist_ok=True)
    output_path.mkdir(exist_ok=True)

    data = load_data(args.period)

    print("Teile Daten in In-Sample und Out-of-Sample ...")
    train_data, test_data = split_data(
        data,
        args.train_split
    )

    settings = {
        "period": args.period,
        "train_split": args.train_split,
        "atr": args.atr,
        "max_range": args.max_range,
        "simulations": args.simulations,
        "block_size": args.block_size
    }

    for label, frame in [("IN_SAMPLE", train_data), ("OUT_OF_SAMPLE", test_data)]:
        settings[label + "_start"] = str(frame.index.min())
        settings[label + "_end"] = str(frame.index.max())

    print("Starte In-Sample Backtest ...")
    train_trades = strategy_function(
        train_data,
        atr_multiplier=args.atr,
        max_range_atr=args.max_range
    )

    print("Starte Out-of-Sample Backtest ...")
    test_trades = strategy_function(
        data,
        atr_multiplier=args.atr,
        max_range_atr=args.max_range,
        trade_start=test_data.index[0].date()
    )

    train_summary, train_real_trades = analyze_trades(
        train_trades,
        strategy_name,
        run_id,
        settings,
        "IN_SAMPLE"
    )

    test_summary, test_real_trades = analyze_trades(
        test_trades,
        strategy_name,
        run_id,
        settings,
        "OUT_OF_SAMPLE"
    )

    if train_trades.empty and test_trades.empty:
        print("Keine Trades entstanden.")
        return

    all_trades = pd.concat(
        [train_trades, test_trades],
        ignore_index=True
    )

    all_trades.to_csv(
        results_path / f"{run_id}_trades.csv",
        index=False
    )

    print("Starte Block-Bootstrap-Monte-Carlo auf Out-of-Sample-Trades ...")
    monte_carlo, scenario_results = run_block_bootstrap_monte_carlo(
        test_real_trades,
        simulations=args.simulations,
        block_size=args.block_size
    )

    summaries = []

    if train_summary:
        summaries.append(train_summary)

    if test_summary:
        test_summary["monte_carlo_simulations"] = args.simulations
        test_summary["monte_carlo_block_size"] = args.block_size
        test_summary["monte_carlo_profitable_percent"] = monte_carlo["profitable_percent"]
        summaries.append(test_summary)

    summaries_df = pd.DataFrame(summaries)
    summaries_df.to_csv(
        results_path / f"{run_id}_summary.csv",
        index=False
    )

    print("Backtest abgeschlossen.")
    print(summaries_df.to_string(index=False))
    print(pd.DataFrame([monte_carlo]).to_string(index=False))

    print("Speichere Ergebnis in gemeinsamer Excel-Datei ...")
    save_run_to_all_backtests(
        summaries,
        test_real_trades,
        run_id
    )

    print("Erstelle Diagramme ...")
    create_charts(
        test_real_trades,
        scenario_results,
        charts_folder,
        run_id
    )

    print("Erstelle HTML-Report ...")
    report_path = output_path / f"{run_id}_report.html"

    create_html_report(
        strategy_name,
        run_id,
        train_summary,
        test_summary,
        monte_carlo,
        test_real_trades,
        charts_folder,
        report_path
    )

    print(f"Gemeinsame Excel-Datei: {ALL_BACKTESTS_EXCEL}")
    print(f"HTML-Report: {report_path}")


if __name__ == "__main__":
    main()