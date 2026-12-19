from pathlib import Path
from datetime import datetime
import json
from data_loader import load_local_data


def main():
    print("Nur Ladepruefung. Keine Strategie, kein Broker, keine Orders.")
    data = load_local_data()
    report = dict(data.attrs)
    report.update(checked_at=datetime.now().isoformat(timespec="seconds"),
                  loaded_rows=len(data), first_timestamp=str(data.index.min()),
                  last_timestamp=str(data.index.max()),
                  unique_timestamps=bool(data.index.is_unique),
                  chronological=bool(data.index.is_monotonic_increasing),
                  rows_per_year={str(k): int(v) for k, v in data.groupby(data.index.year).size().items()})
    folder = Path(__file__).resolve().parent / "output" / "datenpruefung"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / ("ladepruefung_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json")
    file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Ladepruefung bestanden. Kein Backtest ausgefuehrt.")
    print("Bericht:", file)


if __name__ == "__main__":
    main()
