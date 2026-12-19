"""
VWAP-Strategie - erster kontrollierter Testlauf.

Diese Datei ist getrennt vom vorhandenen ORB-Backtest.
Sie veraendert keine bestehenden Dateien und fuehrt keine Orders aus.

Wichtig:
Die Zeitstempel-Konvention ist noch nicht vom Anbieter bestaetigt.
Deshalb wird sie hier ausdruecklich als Einstellung verwendet.
"""

from pathlib import Path
from datetime import datetime

import pandas as pd

from data_loader import load_local_data


BASE_FOLDER = Path(__file__).resolve().parent
OUTPUT_FOLDER = BASE_FOLDER / "output" / "vwap_test"

TIMEZONE = "America/New_York"

SESSION_START = "09:30"
SESSION_END = "16:00"

LABEL_CONVENTION = "opening"

ENTRY_BUFFER_POINTS = 2.0
STOP_DISTANCE_POINTS = 20.0
TARGET_DISTANCE_POINTS = 20.0

MAX_TRADES_PER_DAY = 1
MIN_VOLUME = 100


def prepare_session_data(data):
    if data.empty:
        raise ValueError("Keine Daten geladen.")

    if not isinstance(data.index, pd.DatetimeIndex):
        raise ValueError("DatetimeIndex erforderlich.")

    if data.index.tz is None:
        raise ValueError("Zeitindex ohne Zeitzone.")

    data = data.copy()
    data.index = data.index.tz_convert(TIMEZONE)

    if LABEL_CONVENTION == "opening":
        data["intervall_start"] = data.index
    elif LABEL_CONVENTION == "closing":
        data["intervall_start"] = (
            data.index - pd.Timedelta(minutes=5)
        )
    else:
        raise ValueError(
            "LABEL_CONVENTION muss 'opening' oder 'closing' sein."
        )

    data["session_date"] = data["intervall_start"].dt.date
    data["session_time"] = data["intervall_start"].dt.strftime("%H:%M")

    in_session = (
        (data["session_time"] >= SESSION_START)
        & (data["session_time"] < SESSION_END)
    )

    session_data = data.loc[in_session].copy()

    if session_data.empty:
        raise ValueError("Keine RTH-Daten gefunden.")

    return session_data


def calculate_vwap(session_data):
    typical_price = (
        session_data["High"]
        + session_data["Low"]
        + session_data["Close"]
    ) / 3

    session_data["typical_price"] = typical_price

    session_data["price_volume"] = (
        session_data["typical_price"]
        * session_data["Volume"]
    )

    session_data["cumulative_price_volume"] = (
        session_data["price_volume"]
        .groupby(session_data["session_date"])
        .cumsum()
    )

    session_data["cumulative_volume"] = (
        session_data["Volume"]
        .groupby(session_data["session_date"])
        .cumsum()
    )

    session_data["vwap"] = (
        session_data["cumulative_price_volume"]
        / session_data["cumulative_volume"]
    )

    return session_data


def run_vwap_test(session_data):
    trades = []

    for session_date, day_data in session_data.groupby(
        "session_date",
        sort=True,
    ):
        day_data = day_data.sort_index()

        if day_data["Volume"].sum() <= 0:
            continue

        vwap = day_data["vwap"]

        for current_time, current_row in day_data.iterrows():
            current_vwap = current_row["vwap"]

            if pd.isna(current_vwap):
                continue

            if current_row["Close"] > current_vwap + ENTRY_BUFFER_POINTS:
                direction = "LONG"
                entry_price = current_row["Close"]
                stop_price = entry_price - STOP_DISTANCE_POINTS
                target_price = entry_price + TARGET_DISTANCE_POINTS

            elif current_row["Close"] < current_vwap - ENTRY_BUFFER_POINTS:
                direction = "SHORT"
                entry_price = current_row["Close"]
                stop_price = entry_price + STOP_DISTANCE_POINTS
                target_price = entry_price - TARGET_DISTANCE_POINTS

            else:
                continue

            future_data = day_data.loc[
                day_data.index > current_time
            ]

            exit_price = None
            exit_time = None
            exit_reason = "KEIN_EXIT_IN_SESSION"

            for future_time, future_row in future_data.iterrows():
                if direction == "LONG":
                    if future_row["Low"] <= stop_price:
                        exit_price = stop_price
                        exit_time = future_time
                        exit_reason = "STOP"
                        break

                    if future_row["High"] >= target_price:
                        exit_price = target_price
                        exit_time = future_time
                        exit_reason = "TARGET"
                        break

                if direction == "SHORT":
                    if future_row["High"] >= stop_price:
                        exit_price = stop_price
                        exit_time = future_time
                        exit_reason = "STOP"
                        break

                    if future_row["Low"] <= target_price:
                        exit_price = target_price
                        exit_time = future_time
                        exit_reason = "TARGET"
                        break

            if exit_price is None:
                exit_price = day_data["Close"].iloc[-1]
                exit_time = day_data.index[-1]
                exit_reason = "SESSION_ENDE"

            if direction == "LONG":
                pnl = exit_price - entry_price
            else:
                pnl = entry_price - exit_price

            trades.append(
                {
                    "session_date": session_date,
                    "entry_time": current_time,
                    "exit_time": exit_time,
                    "direction": direction,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "stop_price": stop_price,
                    "target_price": target_price,
                    "exit_reason": exit_reason,
                    "pnl_points": pnl,
                }
            )

            break

    return pd.DataFrame(trades)


def main():
    print(
        "VWAP-Kontrolltest. Keine Orders, kein Broker, "
        "keine Aenderung der Originaldaten."
    )

    print(
        "Zeitstempel-Konvention:",
        LABEL_CONVENTION,
        "- noch nicht vom Anbieter bestaetigt.",
    )

    data = load_local_data()
    session_data = prepare_session_data(data)
    session_data = calculate_vwap(session_data)

    trades = run_vwap_test(session_data)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")

    output_folder = OUTPUT_FOLDER / f"vwap_test_{run_id}"
    output_folder.mkdir(parents=True, exist_ok=False)

    session_data.to_csv(
        output_folder / "vwap_session_daten.csv",
        sep=";",
        encoding="utf-8-sig",
    )

    trades.to_csv(
        output_folder / "vwap_test_trades.csv",
        index=False,
        sep=";",
        encoding="utf-8-sig",
    )

    if trades.empty:
        summary = {
            "anzahl_trades": 0,
            "gewinn_trades": 0,
            "verlust_trades": 0,
            "trefferquote_prozent": 0.0,
            "gesamt_pnl_punkte": 0.0,
        }
    else:
        wins = trades[trades["pnl_points"] > 0]
        losses = trades[trades["pnl_points"] <= 0]

        summary = {
            "anzahl_trades": len(trades),
            "gewinn_trades": len(wins),
            "verlust_trades": len(losses),
            "trefferquote_prozent": round(
                len(wins) / len(trades) * 100,
                2,
            ),
            "gesamt_pnl_punkte": round(
                trades["pnl_points"].sum(),
                2,
            ),
        }

    summary_text = "\n".join(
        f"{key}: {value}"
        for key, value in summary.items()
    )

    (output_folder / "zusammenfassung.txt").write_text(
        "VWAP-KONTROLLTEST - KEIN BACKTEST\n"
        "=================================\n\n"
        f"Zeitstempel-Konvention: {LABEL_CONVENTION}\n"
        "Hinweis: Diese Konvention ist noch nicht vom "
        "Anbieter bestaetigt.\n\n"
        f"{summary_text}\n\n"
        "Dies ist nur ein erster Kontrolltest.\n"
        "Keine Aussage ueber belastbare Strategiequalitaet.\n",
        encoding="utf-8",
    )

    print()
    print(summary_text)
    print()
    print("Fertig. Bericht:")
    print(output_folder / "zusammenfassung.txt")


if __name__ == "__main__":
    main()