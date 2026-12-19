import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from data_loader import load_local_data


BASE_FOLDER = Path(__file__).resolve().parent
OUTPUT_FOLDER = BASE_FOLDER / "output" / "datenpruefung"

TIMEZONE = "America/New_York"

SESSION_START_MINUTE = 9 * 60 + 30
SESSION_END_MINUTE = 16 * 60

EXPECTED_MINUTES = list(
    range(SESSION_START_MINUTE, SESSION_END_MINUTE, 5)
)


def format_time(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def inspect_session(data, convention):
    labels = data.index.tz_convert(TIMEZONE)

    if convention == "opening":
        interval_starts = labels
        explanation = "Zeitstempel bezeichnet den Kerzenanfang."
    elif convention == "closing":
        interval_starts = labels - pd.Timedelta(minutes=5)
        explanation = (
            "Zeitstempel bezeichnet das Kerzenende. "
            "Intervallanfang liegt fuenf Minuten davor."
        )
    else:
        raise ValueError("Unbekannte Zeitstempelkonvention.")

    minutes = interval_starts.hour * 60 + interval_starts.minute

    in_session = (
        (minutes >= SESSION_START_MINUTE)
        & (minutes < SESSION_END_MINUTE)
    )

    selected = interval_starts[in_session]

    session_rows = pd.DataFrame(
        {
            "date": selected.date,
            "minute": selected.hour * 60 + selected.minute,
            "second": selected.second,
            "microsecond": selected.microsecond,
            "nanosecond": selected.nanosecond,
        }
    )

    grouped = {
        day: group
        for day, group in session_rows.groupby("date", sort=True)
    }

    first_date = interval_starts.min().date()
    last_date = interval_starts.max().date()

    # Montag bis Freitag als Pruefreferenz.
    # Dies ist ausdruecklich KEIN Boersenkalender.
    reference_dates = set(
        pd.bdate_range(first_date, last_date).date
    )

    # Eventuelle Wochenendzeilen ebenfalls sichtbar machen.
    reference_dates.update(grouped.keys())

    empty_group = session_rows.iloc[:0]
    daily_results = []

    for day in sorted(reference_dates):
        group = grouped.get(day, empty_group)

        on_grid = (
            ((group["minute"] - SESSION_START_MINUTE) % 5 == 0)
            & (group["second"] == 0)
            & (group["microsecond"] == 0)
            & (group["nanosecond"] == 0)
        )

        available_slots = set(
            int(value)
            for value in group.loc[on_grid, "minute"]
        )

        missing_slots = [
            minute
            for minute in EXPECTED_MINUTES
            if minute not in available_slots
        ]

        if day.weekday() >= 5:
            status = "WOCHENENDZEILEN_PRUEFEN"
        elif group.empty:
            status = "KEINE_RTH_DATEN_KALENDER_UNGEPRUEFT"
        elif len(available_slots) == 78 and len(group) == 78:
            status = "ALLE_78_REFERENZSLOTS_VORHANDEN"
        else:
            status = "TEILWEISE_ODER_AUSSERHALB_RASTER"

        daily_results.append(
            {
                "datum": day.isoformat(),
                "szenario": convention,
                "status": status,
                "referenzslots_normale_session": 78,
                "vorhandene_zeilen": len(group),
                "eindeutige_passende_slots": len(available_slots),
                "zeilen_ausserhalb_raster": int((~on_grid).sum()),
                "fehlende_referenzslots": len(missing_slots),
                "fehlende_intervallanfaenge_NY": ",".join(
                    format_time(minute)
                    for minute in missing_slots
                ),
                "randdatum_des_datensatzes": day in {
                    first_date,
                    last_date,
                },
            }
        )

    daily_table = pd.DataFrame(daily_results)

    yearly_table = (
        daily_table.assign(
            jahr=daily_table["datum"].str[:4]
        )
        .groupby(["jahr", "status"])
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )

    summary = {
        "szenario": convention,
        "erklaerung": explanation,
        "rth_zeilen": int(in_session.sum()),
        "zeilen_ausserhalb_raster": int(
            daily_table["zeilen_ausserhalb_raster"].sum()
        ),
        "tagesstatus": {
            str(key): int(value)
            for key, value in (
                daily_table["status"].value_counts().items()
            )
        },
    }

    return daily_table, yearly_table, summary


def inspect_gaps(data, report_folder):
    labels = data.index.tz_convert(TIMEZONE)

    label_series = pd.Series(
        labels,
        index=data.index,
    )

    elapsed_seconds = (
        label_series.diff().dt.total_seconds()
    )

    previous_close = data["Close"].shift(1)

    table = pd.DataFrame(
        {
            "vorheriges_label_NY": label_series.shift(1),
            "aktuelles_label_NY": label_series,
            "abstand_sekunden": elapsed_seconds,
            "vorheriger_close": previous_close,
            "aktueller_open": data["Open"],
            "aktueller_close": data["Close"],
            "open_minus_vorheriger_close_punkte": (
                data["Open"] - previous_close
            ),
            "close_aenderung_punkte": data["Close"].diff(),
        },
        index=data.index,
    )

    irregular = table.loc[
        elapsed_seconds.notna()
        & (elapsed_seconds != 300)
    ].copy()

    irregular.to_csv(
        report_folder / "zeitabstaende_ungleich_5min.csv",
        index=False,
        sep=";",
        encoding="utf-8-sig",
    )

    consecutive = table.loc[
        elapsed_seconds == 300
    ].copy()

    for column, filename in [
        (
            "open_minus_vorheriger_close_punkte",
            "top100_open_spruenge.csv",
        ),
        (
            "close_aenderung_punkte",
            "top100_close_aenderungen.csv",
        ),
    ]:
        largest_indices = (
            consecutive[column]
            .abs()
            .nlargest(100)
            .index
        )

        largest = consecutive.loc[
            largest_indices
        ].copy()

        largest["hinweis"] = (
            "Nur Auffaelligkeit. Kein Nachweis "
            "fuer Datenfehler oder Kontraktwechsel."
        )

        largest.to_csv(
            report_folder / filename,
            index=False,
            sep=";",
            encoding="utf-8-sig",
        )

    return len(irregular)


def main():
    print(
        "Nur Session-Pruefung. "
        "Keine Strategie, kein Broker, keine Orders.",
        flush=True,
    )

    data = load_local_data()

    if data.empty:
        raise ValueError("Keine Daten geladen.")

    if not isinstance(data.index, pd.DatetimeIndex):
        raise ValueError("DatetimeIndex erforderlich.")

    if data.index.tz is None:
        raise ValueError("Zeitindex ohne Zeitzone.")

    if not data.index.is_unique:
        raise ValueError(
            "Doppelte Zeitstempel im geladenen Datensatz."
        )

    if not data.index.is_monotonic_increasing:
        raise ValueError(
            "Zeitstempel sind nicht aufsteigend."
        )

    run_id = datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    report_folder = (
        OUTPUT_FOLDER / f"sessionpruefung_{run_id}"
    )

    report_folder.mkdir(
        parents=True,
        exist_ok=False,
    )

    summaries = []

    for convention in ["opening", "closing"]:
        print(
            f"Pruefe Szenario: {convention}",
            flush=True,
        )

        daily, yearly, summary = inspect_session(
            data,
            convention,
        )

        daily.to_csv(
            report_folder / f"tage_{convention}.csv",
            index=False,
            sep=";",
            encoding="utf-8-sig",
        )

        yearly.to_csv(
            report_folder / f"jahre_{convention}.csv",
            index=False,
            sep=";",
            encoding="utf-8-sig",
        )

        summaries.append(summary)

    print(
        "Pruefe Zeitabstaende und Preisbewegungen ...",
        flush=True,
    )

    irregular_count = inspect_gaps(
        data,
        report_folder,
    )

    limitations = [
        (
            "Die Pruefung entscheidet nicht, welche "
            "Zeitstempelkonvention richtig ist."
        ),
        (
            "78 Slots sind nur die Referenz fuer eine "
            "normale Session von 09:30 bis 16:00 New York."
        ),
        (
            "Kein Boersenkalender: Feiertage, verkuerzte "
            "Sessions und Randtage sind gesondert zu pruefen."
        ),
        (
            "Fehlende Referenzslots und Zeitabstaende "
            "ungleich 300 Sekunden sind nicht automatisch "
            "Datenfehler."
        ),
        (
            "Grosse Preisbewegungen beweisen keine "
            "Kontraktwechsel. Keine Rollbereinigung."
        ),
        (
            "Keine Originaldaten veraendert oder aufgefuellt. "
            "Kein Backtest ausgefuehrt."
        ),
    ]

    full_report = {
        "kerzen": len(data),
        "erstes_label_NY": str(data.index.min()),
        "letztes_label_NY": str(data.index.max()),
        "datenmetadaten": dict(data.attrs),
        "szenarien": summaries,
        "zeitabstaende_ungleich_5min": irregular_count,
        "grenzen": limitations,
    }

    (report_folder / "zusammenfassung.json").write_text(
        json.dumps(
            full_report,
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    lines = [
        "NQ-SESSIONPRUEFUNG – KEIN BACKTEST",
        "=" * 55,
        f"Kerzen: {len(data)}",
        f"Erstes Label NY: {data.index.min()}",
        f"Letztes Label NY: {data.index.max()}",
        "",
    ]

    for summary in summaries:
        lines.extend(
            [
                summary["szenario"].upper(),
                summary["erklaerung"],
                f"RTH-Zeilen: {summary['rth_zeilen']}",
                (
                    "Zeilen ausserhalb Raster: "
                    f"{summary['zeilen_ausserhalb_raster']}"
                ),
                "Tagesstatus:",
            ]
        )

        for status, count in summary["tagesstatus"].items():
            lines.append(f"  {status}: {count}")

        lines.append("")

    lines.extend(
        [
            (
                "Zeitabstaende ungleich 5 Minuten: "
                f"{irregular_count}"
            ),
            "",
            "GRENZEN:",
        ]
    )

    lines.extend(
        f"- {limitation}"
        for limitation in limitations
    )

    text_report = (
        report_folder / "zusammenfassung.txt"
    )

    text_report.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )

    print()
    print("Fertig. Originaldaten unveraendert.")
    print("Bericht:", text_report)
    print(
        "Bitte zusammenfassung.txt im Chat hochladen."
    )


if __name__ == "__main__":
    main()