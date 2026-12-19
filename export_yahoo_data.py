from pathlib import Path

import pandas as pd
import yfinance as yf

from config import SYMBOL, INTERVAL, TIMEZONE

RAW_DATA_FOLDER = Path("data/raw")
OUTPUT_FILE = RAW_DATA_FOLDER / "NQ_5m_yahoo_latest.csv"


def export_yahoo_data():
    RAW_DATA_FOLDER.mkdir(parents=True, exist_ok=True)

    print(f"Lade {SYMBOL} Daten von Yahoo Finance ...")

    data = yf.download(
        SYMBOL,
        period="60d",
        interval=INTERVAL,
        progress=False,
        auto_adjust=False
    )

    if data.empty:
        raise ValueError("Keine Daten von Yahoo Finance erhalten.")

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    data = data.tz_convert(TIMEZONE)

    data = data[
        [
            "Open",
            "High",
            "Low",
            "Close",
            "Volume"
        ]
    ].copy()

    data = data.reset_index()

    data = data.rename(
        columns={
            data.columns[0]: "datetime",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume"
        }
    )

    data["datetime"] = data["datetime"].astype(str)

    data.to_csv(
        OUTPUT_FILE,
        index=False
    )

    print(f"{len(data)} Kerzen gespeichert.")
    print(f"Datei: {OUTPUT_FILE}")


if __name__ == "__main__":
    export_yahoo_data()