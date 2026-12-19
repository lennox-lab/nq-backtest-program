import yfinance as yf
import pandas as pd

SYMBOL = "NQ=F"
TIMEZONE = "America/New_York"

data = yf.download(
    SYMBOL,
    period="60d",
    interval="5m",
    progress=False,
    auto_adjust=False
)

if isinstance(data.columns, pd.MultiIndex):
    data.columns = data.columns.get_level_values(0)

data = data.tz_convert(TIMEZONE)

print("Spalten:")
print(data.columns)

print("\nErste 10 Zeilen:")
print(data.head(10))

print("\nLetzte 10 Zeilen:")
print(data.tail(10))

high = data["High"]
low = data["Low"]
close = data["Close"]

true_range = pd.concat(
    [
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ],
    axis=1
).max(axis=1)

data["ATR"] = true_range.rolling(14).mean()

dates = sorted(set(data.index.date))

print("\nPruefung der ersten Kerzen der ersten 5 Handelstage:")
print("-----------------------------------------------------")

checked = 0

for day in dates:
    day_data = data[data.index.date == day]

    if day_data.empty:
        continue

    opening_candles = day_data.between_time("09:30", "09:35")

    if opening_candles.empty:
        print(f"{day}: Keine Kerze zwischen 09:30 und 09:35 gefunden.")
        continue

    first_candle = opening_candles.iloc[0]
    atr_value = data.loc[:first_candle.name, "ATR"].iloc[-1]
    candle_range = float(first_candle["High"] - first_candle["Low"])

    print(
        f"{day} | "
        f"erste Kerze: {first_candle.name.time()} | "
        f"Open: {first_candle['Open']:.2f} | "
        f"Close: {first_candle['Close']:.2f} | "
        f"Hoch: {first_candle['High']:.2f} | "
        f"Tief: {first_candle['Low']:.2f} | "
        f"Range: {candle_range:.2f} | "
        f"ATR: {atr_value:.2f}"
    )

    checked += 1

    if checked >= 5:
        break