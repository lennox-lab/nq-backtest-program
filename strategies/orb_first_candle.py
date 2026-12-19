import pandas as pd

from config import SESSION_START, SESSION_END, COMMISSION_PER_TRADE, SLIPPAGE_POINTS

COLUMNS = ["date", "direction", "entry_time", "exit_time", "entry", "exit", "initial_stop", "trailing_stop", "pnl", "exit_reason"]


def calculate_atr(data, period=14):
    previous = data["Close"].shift()
    tr = pd.concat([data["High"] - data["Low"], (data["High"] - previous).abs(), (data["Low"] - previous).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def run_backtest(data, atr_multiplier=2.0, max_range_atr=1.0, trade_start=None):
    if atr_multiplier <= 0 or max_range_atr <= 0:
        raise ValueError("ATR und maximale Range müssen positiv sein.")
    if data.empty:
        return pd.DataFrame(columns=COLUMNS)
    data = data.sort_index().copy()
    data["ATR"] = calculate_atr(data)
    trades = []
    for day, group in data.groupby(data.index.date):
        if trade_start is not None and day < trade_start:
            continue
        session = group.between_time(SESSION_START, SESSION_END, inclusive="left")
        if session.empty:
            continue
        record = dict.fromkeys(COLUMNS)
        record.update(date=day, direction="SKIP", pnl=0.0)
        opening = session[session.index.strftime("%H:%M") == SESSION_START]
        if opening.empty:
            record["exit_reason"] = "Missing opening candle"
            trades.append(record)
            continue
        first = opening.iloc[0]
        atr = first["ATR"]
        remaining = session[session.index > first.name]
        if pd.isna(atr) or atr <= 0:
            record["exit_reason"] = "ATR not ready"
        elif float(first["High"] - first["Low"]) > max_range_atr * atr:
            record["exit_reason"] = "First candle too volatile"
        elif first["Close"] == first["Open"]:
            record["exit_reason"] = "No clear direction"
        elif remaining.empty or remaining.index[0] != first.name + pd.Timedelta(minutes=5):
            record["exit_reason"] = "Missing entry candle"
        else:
            direction = 1 if first["Close"] > first["Open"] else -1
            entry = float(remaining.iloc[0]["Open"])
            stop = float(first["Low"] if direction == 1 else first["High"])
            initial_stop = stop
            if (entry - stop) * direction <= 0:
                record["exit_reason"] = "Entry beyond initial stop"
                trades.append(record)
                continue
            extreme = entry
            exit_price = None
            reason = "Session end or last available candle"
            for timestamp, candle in remaining.iterrows():
                bar_open = float(candle["Open"])
                if direction == 1:
                    if bar_open <= stop:
                        exit_price, reason = bar_open, "Gap through stop"
                    elif float(candle["Low"]) <= stop:
                        exit_price, reason = stop, "Stop hit"
                else:
                    if bar_open >= stop:
                        exit_price, reason = bar_open, "Gap through stop"
                    elif float(candle["High"]) >= stop:
                        exit_price, reason = stop, "Stop hit"
                if exit_price is not None:
                    exit_time = timestamp
                    break
                if direction == 1:
                    extreme = max(extreme, float(candle["High"]))
                    stop = max(stop, extreme - atr_multiplier * atr)
                else:
                    extreme = min(extreme, float(candle["Low"]))
                    stop = min(stop, extreme + atr_multiplier * atr)
            if exit_price is None:
                exit_price = float(remaining.iloc[-1]["Close"])
                exit_time = remaining.index[-1]
            record.update(direction="LONG" if direction == 1 else "SHORT", entry_time=remaining.index[0], exit_time=exit_time, entry=entry, exit=exit_price, initial_stop=initial_stop, trailing_stop=stop, pnl=(exit_price-entry)*direction-SLIPPAGE_POINTS-COMMISSION_PER_TRADE, exit_reason=reason)
        trades.append(record)
    return pd.DataFrame(trades, columns=COLUMNS)
