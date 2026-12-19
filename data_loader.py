from pathlib import Path
import zipfile
import numpy as np
import pandas as pd

BACKTEST_FOLDER = Path(__file__).resolve().parent
PROJECT_FOLDER = BACKTEST_FOLDER.parent
SOURCE_TIMEZONE = "Etc/GMT+6"  # Vom Nutzer bestaetigt: fester UTC-6-Offset.
TARGET_TIMEZONE = "America/New_York"
DATE_FORMAT = "%d/%m/%Y %H:%M:%S"
VALUE_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def find_data_zip():
    # Unterstuetzt die vorhandenen Schreibweisen, waehlt aber nie still
    # zwischen mehreren Kopien derselben Datendatei.
    folders = [PROJECT_FOLDER / n for n in ("nq-daten", "nq daten", "nq_daten")]
    matches = [folder / "nq-5m.zip" for folder in folders if (folder / "nq-5m.zip").is_file()]
    if len(matches) != 1:
        expected = "\n".join(str(folder / "nq-5m.zip") for folder in folders)
        if matches:
            raise ValueError("Mehrere Datenkopien gefunden. Eindeutigen Datenordner beibehalten: " + str(matches))
        raise FileNotFoundError("Keine nq-5m.zip neben dem Backtest-Ordner gefunden. Erwartet eine dieser Stellen:\n" + expected)
    return matches[0]


def load_local_data():
    zip_file = find_data_zip()
    with zipfile.ZipFile(zip_file) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        preferred = [n for n in members if Path(n).name.lower() == "nq-5m.csv"]
        if len(preferred) == 1:
            member = preferred[0]
        elif len(members) == 1:
            member = members[0]
        else:
            raise ValueError(f"CSV-Auswahl nicht eindeutig: {members}")
        with archive.open(member) as file:
            raw = pd.read_csv(file, sep=";", header=None, dtype=str,
                              keep_default_na=False, encoding="utf-8-sig", skip_blank_lines=False)
    if raw.empty or raw.shape[1] != 7:
        raise ValueError(f"Nichtleere CSV mit sieben Spalten erwartet, gefunden: {raw.shape}.")
    raw.columns = ["date", "time"] + VALUE_COLUMNS
    raw = raw.apply(lambda column: column.str.strip())
    times = pd.to_datetime(raw["date"] + " " + raw["time"], format=DATE_FORMAT,
                           errors="coerce", exact=True)
    bad = times.isna()
    if bad.any():
        examples = raw.loc[bad, ["date", "time"]].head().to_dict("records")
        raise ValueError(f"{int(bad.sum())} unlesbare Zeitstempel. Erwartet {DATE_FORMAT}. Beispiele: {examples}")
    values = raw[VALUE_COLUMNS].apply(pd.to_numeric, errors="coerce")
    finite = np.isfinite(values.to_numpy(dtype=float)).all(axis=1)
    if not finite.all():
        raise ValueError(f"{int((~finite).sum())} Zeilen mit ungueltigen Zahlen. Abbruch, kein Verwerfen.")
    bad_values = ((values["High"] < values[["Open", "Close", "Low"]].max(axis=1))
                  | (values["Low"] > values[["Open", "Close", "High"]].min(axis=1))
                  | (values[["Open", "High", "Low", "Close"]] <= 0).any(axis=1)
                  | (values["Volume"] < 0))
    if bad_values.any():
        raise ValueError(f"{int(bad_values.sum())} Zeilen mit widerspruechlichen OHLCV-Werten.")
    values.index = pd.DatetimeIndex(times, name="datetime")
    if not values.index.is_monotonic_increasing:
        raise ValueError("Rueckwaerts laufende Zeitstempel; keine automatische Sortierung.")
    repeated = values.loc[values.index.duplicated(keep=False)]
    if not repeated.empty:
        conflict = repeated.groupby(level=0)[VALUE_COLUMNS].nunique(dropna=False).gt(1).any(axis=1)
        if conflict.any():
            raise ValueError("Widerspruechliche Doppelzeitstempel: " + str(conflict[conflict].index[:5].tolist()))
    removed = int(values.index.duplicated(keep="first").sum())
    values = values.loc[~values.index.duplicated(keep="first")].copy()
    values.index = values.index.tz_localize(SOURCE_TIMEZONE).tz_convert(TARGET_TIMEZONE)
    if (values.index > pd.Timestamp.now(tz=TARGET_TIMEZONE) + pd.Timedelta(days=1)).any():
        raise ValueError("Zeitstempel mehr als einen Tag in der Zukunft. Daten und Rechneruhr pruefen.")
    values.attrs.update(source_zip=str(zip_file), source_member=member,
                        source_timezone=SOURCE_TIMEZONE, target_timezone=TARGET_TIMEZONE,
                        date_format=DATE_FORMAT, raw_rows=len(raw),
                        identical_duplicates_removed=removed,
                        validation_status="Datums-/OHLCV-Pruefung; Session-Abdeckung und Kontraktrollen offen")
    print("Hauptordner:", PROJECT_FOLDER)
    print("Daten-ZIP:", zip_file)
    print("Datumsformat: Tag/Monat/Jahr")
    print("Rohzeilen:", len(raw))
    print("Identische Doppelzeilen entfernt:", removed)
    print("Verwendbare Kerzen:", len(values))
    print("Quellzeitzone:", SOURCE_TIMEZONE, "(fester UTC-6-Offset)")
    print("Zielzeitzone:", TARGET_TIMEZONE)
    print("Zeitraum:", values.index.min(), "bis", values.index.max())
    print("Noch offen: Kerzenanfang/-ende, Session-Abdeckung, Kontraktrollen.")
    return values
