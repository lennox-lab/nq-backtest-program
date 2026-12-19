import argparse
import csv
import io
import json
import math
from collections import Counter, deque
from datetime import date, datetime, timedelta
from pathlib import Path
import zipfile

DEFAULT_ZIP = Path(r"C:\Users\lenno\Desktop\nq-daten\nq-5m.zip")
DATE_FORMATS = [
    ("Tag.Monat.Jahr", "%d.%m.%Y"),
    ("Monat.Tag.Jahr", "%m.%d.%Y"),
    ("Tag/Monat/Jahr", "%d/%m/%Y"),
    ("Monat/Tag/Jahr", "%m/%d/%Y"),
    ("Jahr-Monat-Tag", "%Y-%m-%d"),
    ("Tag-Monat-Jahr", "%d-%m-%Y"),
    ("Monat-Tag-Jahr", "%m-%d-%Y"),
    ("JahrMonatTag", "%Y%m%d"),
]


def decode_line(line):
    return line.decode("utf-8-sig", errors="replace").rstrip("\r\n")


def parse_time(value):
    for fmt in ["%H:%M:%S", "%H:%M", "%H:%M:%S.%f"]:
        try:
            parsed = datetime.strptime(value, fmt)
            if parsed.microsecond:
                return None
            return parsed.hour * 3600 + parsed.minute * 60 + parsed.second
        except ValueError:
            pass
    return None


def new_state(label, fmt):
    return {
        "label": label, "format": fmt, "date_cache": {}, "valid_dates": 0,
        "valid_timestamps": 0, "invalid_dates": 0, "invalid_examples": [],
        "seen": set(), "duplicate_timestamps": 0, "previous": None,
        "backward_steps": 0, "equal_adjacent_steps": 0,
        "positive_intervals_seconds": Counter(), "first": None, "last": None,
        "min": None, "max": None, "year_counts": Counter(), "days": Counter(),
        "future_count": 0, "future_examples": [],
    }


def timestamp_text(value):
    if value is None:
        return None
    ordinal, seconds = divmod(value, 86400)
    return date.fromordinal(ordinal).isoformat() + " " + f"{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}"


def inspect_zip(zip_path, csv_member=None):
    states = [new_state(*pair) for pair in DATE_FORMATS]
    today = date.today()
    # Allow one calendar day for a local/source time-zone difference. No TZ claim.
    future_boundary = (today.toordinal() + 2) * 86400
    raw_head, raw_tail = [], deque(maxlen=5)
    result = {
        "zip_path": str(zip_path), "checked_at_local": datetime.now().isoformat(timespec="seconds"),
        "zip_modified_at_local": datetime.fromtimestamp(zip_path.stat().st_mtime).isoformat(timespec="seconds"),
        "csv_member": None, "csv_members": [], "delimiter": None,
        "header": None, "raw_rows": 0, "blank_rows": 0, "data_rows": 0,
        "column_counts": Counter(), "invalid_column_rows": 0,
        "invalid_time_rows": 0, "invalid_time_examples": [],
        "invalid_numeric_rows": 0, "invalid_numeric_examples": [],
        "invalid_ohlc_rows": 0, "nonpositive_price_rows": 0, "negative_volume_rows": 0,
        "zero_volume_rows": 0, "raw_date_examples": [], "ambiguous_examples": [],
        "numeric_interpretation": "Punkt als Dezimalzeichen; keine automatische Ersetzung.",
    }
    time_cache = {}
    with zipfile.ZipFile(zip_path) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith(".csv") and not n.endswith("/")]
        result["csv_members"] = names
        if not names:
            raise ValueError("Keine CSV in der ZIP gefunden.")
        if csv_member:
            if csv_member not in names:
                raise ValueError("Angegebene CSV ist nicht in der ZIP enthalten.")
            member = csv_member
        elif len(names) == 1:
            member = names[0]
        else:
            raise ValueError("Mehrere CSV-Dateien: mit --csv den exakten Namen angeben: " + repr(names))
        result["csv_member"] = member
        with archive.open(member) as binary:
            sample = binary.read(16384).decode("utf-8-sig", errors="replace")
        nonempty = [line for line in sample.splitlines() if line.strip()]
        if not nonempty:
            raise ValueError("CSV ist leer.")
        first = nonempty[0]
        delimiter = max([";", ",", "\t"], key=first.count)
        if first.count(delimiter) == 0:
            raise ValueError("Kein passendes Trennzeichen gefunden.")
        result["delimiter"] = repr(delimiter)
        first_fields = next(csv.reader([first], delimiter=delimiter))
        header_terms = {"date", "datum", "time", "zeit", "open", "high", "low", "close", "volume", "volumen", "datetime", "timestamp"}
        has_header = any(field.strip().lower() in header_terms for field in first_fields)
        if has_header:
            normalized = [field.strip().lower() for field in first_fields]
            aliases = [{"date", "datum"}, {"time", "zeit"}, {"open"}, {"high"}, {"low"}, {"close"}, {"volume", "volumen"}]
            if len(normalized) != 7 or not all(field in permitted for field, permitted in zip(normalized, aliases)):
                raise ValueError("Header nicht wie erwartet (Date, Time, Open, High, Low, Close, Volume). Bitte Originalzeilen senden: " + repr(first_fields))
        result["header"] = first_fields if has_header else None
        with archive.open(member) as binary:
            text = io.TextIOWrapper(binary, encoding="utf-8-sig", errors="replace", newline="")
            reader = csv.reader(text, delimiter=delimiter)
            first_nonblank = True
            for fields in reader:
                result["raw_rows"] += 1
                if not fields or not any(field.strip() for field in fields):
                    result["blank_rows"] += 1
                    continue
                display = delimiter.join(fields)
                if len(raw_head) < 5:
                    raw_head.append(display)
                raw_tail.append(display)
                if first_nonblank:
                    first_nonblank = False
                    if has_header:
                        continue
                result["data_rows"] += 1
                result["column_counts"][len(fields)] += 1
                if len(fields) != 7:
                    result["invalid_column_rows"] += 1
                    continue
                ds, ts = fields[0].strip(), fields[1].strip()
                if len(result["raw_date_examples"]) < 8 and ds not in result["raw_date_examples"]:
                    result["raw_date_examples"].append(ds)
                if ts not in time_cache:
                    time_cache[ts] = parse_time(ts)
                seconds = time_cache[ts]
                if seconds is None:
                    result["invalid_time_rows"] += 1
                    if len(result["invalid_time_examples"]) < 3:
                        result["invalid_time_examples"].append(display)
                try:
                    o, h, l, c, volume = [float(v.strip()) for v in fields[2:]]
                    if not all(math.isfinite(v) for v in [o, h, l, c, volume]):
                        raise ValueError("nicht endliche Zahl")
                    if h < l or h < max(o, c) or l > min(o, c):
                        result["invalid_ohlc_rows"] += 1
                    if min(o, h, l, c) <= 0:
                        result["nonpositive_price_rows"] += 1
                    if volume < 0:
                        result["negative_volume_rows"] += 1
                    if volume == 0:
                        result["zero_volume_rows"] += 1
                except ValueError:
                    result["invalid_numeric_rows"] += 1
                    if len(result["invalid_numeric_examples"]) < 3:
                        result["invalid_numeric_examples"].append(display)
                meanings = []
                for state in states:
                    cache = state["date_cache"]
                    if ds not in cache:
                        try:
                            cache[ds] = datetime.strptime(ds, state["format"]).date().toordinal()
                        except ValueError:
                            cache[ds] = None
                    ordinal = cache[ds]
                    if ordinal is None:
                        state["invalid_dates"] += 1
                        if len(state["invalid_examples"]) < 3 and ds not in state["invalid_examples"]:
                            state["invalid_examples"].append(ds)
                        continue
                    state["valid_dates"] += 1
                    meanings.append((state["label"], date.fromordinal(ordinal).isoformat()))
                    if seconds is None:
                        continue
                    stamp = ordinal * 86400 + seconds
                    state["valid_timestamps"] += 1
                    if state["first"] is None:
                        state["first"] = stamp
                    state["last"] = stamp
                    state["min"] = stamp if state["min"] is None else min(state["min"], stamp)
                    state["max"] = stamp if state["max"] is None else max(state["max"], stamp)
                    if stamp in state["seen"]:
                        state["duplicate_timestamps"] += 1
                    else:
                        state["seen"].add(stamp)
                    if state["previous"] is not None:
                        delta = stamp - state["previous"]
                        if delta > 0:
                            state["positive_intervals_seconds"][delta] += 1
                        elif delta == 0:
                            state["equal_adjacent_steps"] += 1
                        else:
                            state["backward_steps"] += 1
                    state["previous"] = stamp
                    state["days"][ordinal] += 1
                    state["year_counts"][date.fromordinal(ordinal).year] += 1
                    if stamp >= future_boundary:
                        state["future_count"] += 1
                        if len(state["future_examples"]) < 3:
                            state["future_examples"].append({"raw": display, "interpreted": timestamp_text(stamp)})
                if len(result["ambiguous_examples"]) < 5 and len(set(v for _, v in meanings)) > 1:
                    example = {"raw_date": ds, "interpretations": dict(meanings)}
                    if not any(e["raw_date"] == ds for e in result["ambiguous_examples"]):
                        result["ambiguous_examples"].append(example)
    result["raw_first_lines"] = raw_head
    result["raw_last_lines"] = list(raw_tail)
    result["column_counts"] = dict(result["column_counts"])
    result["date_candidates"] = []
    for state in states:
        count = state["valid_timestamps"]
        if not count and not state["valid_dates"]:
            continue
        days = state["days"]
        candidate = {key: state[key] for key in ["label", "format", "valid_dates", "valid_timestamps", "invalid_dates", "invalid_examples", "duplicate_timestamps", "backward_steps", "equal_adjacent_steps", "future_count", "future_examples"]}
        candidate["invalid_date_percent"] = round(state["invalid_dates"] / max(1, result["data_rows"] - result["invalid_column_rows"]) * 100, 3)
        for key in ["first", "last", "min", "max"]:
            candidate[key] = timestamp_text(state[key])
        candidate["unique_timestamps"] = len(state["seen"])
        candidate["calendar_days_with_rows"] = len(days)
        candidate["year_counts"] = dict(sorted(state["year_counts"].items()))
        candidate["most_common_positive_intervals_seconds"] = state["positive_intervals_seconds"].most_common(10)
        candidate["five_minute_positive_steps"] = state["positive_intervals_seconds"].get(300, 0)
        candidate["raw_days_with_fewer_than_78_rows"] = sum(n < 78 for n in days.values())
        result["date_candidates"].append(candidate)
    result["limitations"] = [
        "Keine Daten korrigiert oder geloescht. Keine automatische Formatwahl.",
        "Zeitstempel ohne Zeitzonenannahme ausgewertet. Quellzeitzone, DST und Kerzenanfang/-ende bleiben Anbieterfragen.",
        "Rohdaten-Tageszahlen sind keine validierten US-Sessions. Die Kennzahl <78 Zeilen/Tag ist nur ein grober Rohdatenhinweis, kein Vollstaendigkeitsnachweis.",
        "Zeitabstaende beziehen sich auf die Dateireihenfolge, ohne vorheriges Sortieren oder Entfernen von Duplikaten.",
        "Positive Abstaende ungleich 300 Sekunden sind nicht automatisch Datenfehler: Handelspausen, Wochenenden oder fehlende Kerzen unterscheiden.",
        "Zukunftszaehlung: Kalenderdatum mindestens uebermorgen laut lokaler Rechneruhr; kann Datumsfehler anzeigen, beweist aber keine Ursache.",
        "Keine Bestaetigung von Instrument, Kontraktwechseln, Preisadjustierung, Lieferumfang oder Echtzeitstempel durch diesen Bericht.",
        "Eine gut passende Datumsinterpretation allein beweist nicht das korrekte Format. Originalzeilen und Anbieterangaben muessen zusammenpassen.",
    ]
    return result


def report_text(result):
    lines = ["NQ-DATENPRUEFUNG - NUR LESEND", "=" * 60,
             "Pruefung: " + result["checked_at_local"],
             "ZIP: " + result["zip_path"], "CSV: " + str(result["csv_member"]),
             "Trennzeichen: " + str(result["delimiter"]), "Header: " + str(result["header"]), ""]
    labels = [("data_rows", "Datenzeilen"), ("invalid_column_rows", "Zeilen mit anderer Spaltenzahl"),
              ("invalid_time_rows", "Ungueltige Uhrzeiten"), ("invalid_numeric_rows", "Ungueltige Zahlenzeilen"),
              ("invalid_ohlc_rows", "Widerspruechliche OHLC-Zeilen"), ("nonpositive_price_rows", "Nichtpositive Preise"),
              ("negative_volume_rows", "Negatives Volumen"), ("zero_volume_rows", "Null-Volumen-Zeilen")]
    lines += [label + ": " + str(result[key]) for key, label in labels]
    lines += ["", "ERSTE ORIGINALZEILEN"] + result["raw_first_lines"]
    lines += ["", "LETZTE ORIGINALZEILEN"] + result["raw_last_lines"]
    lines += ["", "DATUMSVERGLEICH (keine Zeitzonenumrechnung)"]
    for c in result["date_candidates"]:
        lines += ["", c["label"] + " / " + c["format"],
                  f"  Lesbare Datumswerte: {c['valid_dates']}; unlesbar: {c['invalid_dates']} ({c['invalid_date_percent']} %)",
                  f"  Lesbare Zeitstempel: {c['valid_timestamps']}; eindeutige: {c['unique_timestamps']}",
                  f"  Minimum: {c['min']} | Maximum: {c['max']}",
                  f"  Erste Dateizeile: {c['first']} | Letzte Dateizeile: {c['last']}",
                  f"  Doppelte Zeitstempel: {c['duplicate_timestamps']}; Rueckwaertsschritte: {c['backward_steps']}",
                  f"  Zeitstempel ab uebermorgen (lokale Rechneruhr): {c['future_count']}",
                  f"  Kalendertage mit Daten: {c['calendar_days_with_rows']}",
                  "  Haeufigste positive Zeitabstaende in Sekunden: " + str(c["most_common_positive_intervals_seconds"]),
                  "  Datenzeilen pro interpretiertem Jahr: " + str(c["year_counts"]),
                  "  Beispiele unlesbarer Daten: " + str(c["invalid_examples"])]
    lines += ["", "MEHRDEUTIGE DATUMSBEISPIELE"]
    lines += [json.dumps(e, ensure_ascii=False) for e in result["ambiguous_examples"]]
    lines += ["", "GRENZEN UND OFFENE PUNKTE"] + ["- " + s for s in result["limitations"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="ZIP-Daten pruefen, ohne Quelldateien zu veraendern.")
    parser.add_argument("--zip", type=Path, default=DEFAULT_ZIP)
    parser.add_argument("--csv", default=None, help="Exakter CSV-Name in der ZIP, falls mehrere enthalten sind.")
    args = parser.parse_args()
    if not args.zip.is_file():
        raise SystemExit("ZIP nicht gefunden: " + str(args.zip))
    print("Lese ZIP nur zur Pruefung. Dies kann einen Moment dauern ...", flush=True)
    result = inspect_zip(args.zip, args.csv)
    folder = Path(__file__).resolve().parent / "output" / "datenpruefung"
    folder.mkdir(parents=True, exist_ok=True)
    run = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    txt = folder / ("nq_datenpruefung_" + run + ".txt")
    js = folder / ("nq_datenpruefung_" + run + ".json")
    txt.write_text(report_text(result), encoding="utf-8")
    js.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Fertig. Original-ZIP unveraendert.")
    print("Textbericht:", txt)
    print("Detailbericht:", js)
    print("Bitte den Textbericht im Chat hochladen. Noch keinen Strategie-Backtest starten.")


if __name__ == "__main__":
    main()
