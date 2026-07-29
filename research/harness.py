"""Reusable ORB backtest harness for NG 1m data.

Key design choices vs the original code_1.py:
- timezone of the OR window is a parameter (compare fixed-MSK vs fixed-ET / DST).
- OR-size filter can be absolute ($) OR relative (% of price) OR ATR-based.
- transaction costs modelled in $/contract round-trip.
- returns a tidy trades DataFrame; analysis lives in separate scripts.
"""
import os
import pandas as pd
import numpy as np

TICK_VALUE = 10000.0  # $ per 1.0 price move per contract (NG: tick 0.001 = $10)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NG_PATH = os.path.join(REPO_ROOT, 'data', 'ng_1m_2010_2026.parquet')


def load_ng(start='2018-01-01'):
    if not os.path.exists(NG_PATH):
        raise FileNotFoundError(
            f"{NG_PATH} not found. The 50MB NG parquet exceeds GitHub's 25MB limit and is "
            f"git-ignored; place it under data/ before running (see research/README.md).")
    df = pd.read_parquet(NG_PATH)
    df = df[start:][['open', 'high', 'low', 'close', 'volume']].copy()
    return df


def _daily_atr(df_utc, lookback=14):
    """ATR(lookback) in price units, computed on daily bars, shifted (no lookahead)."""
    d = df_utc.copy()
    d['date'] = d.index.date
    daily = d.groupby('date').agg(high=('high', 'max'), low=('low', 'min'), close=('close', 'last'))
    daily.index = pd.to_datetime(daily.index)
    prev_close = daily['close'].shift(1)
    tr = pd.concat([
        daily['high'] - daily['low'],
        (daily['high'] - prev_close).abs(),
        (daily['low'] - prev_close).abs()
    ], axis=1).max(axis=1)
    atr = tr.rolling(lookback, min_periods=lookback).mean().shift(1)  # shift: known before today
    return atr  # indexed by date (Timestamp)


def build_trades(df_utc, or_tz='Europe/Moscow', or_start_h=16, or_start_m=0, or_end_m=30,
                 session_end_h=22, exit_minutes=360, cost=0.0, atr_lookback=14):
    """Run ORB; one trade per day on the FIRST breakout. Returns trades DataFrame.

    cost: $/contract round-trip subtracted from gross pnl_usd.
    """
    df = df_utc.copy()
    atr = _daily_atr(df_utc, atr_lookback)
    df.index = df.index.tz_convert(or_tz)
    df['date'] = df.index.date

    in_or = ((df.index.hour == or_start_h) & (df.index.minute >= or_start_m) & (df.index.minute < or_end_m))
    or_ranges = df[in_or].groupby('date').agg(or_high=('high', 'max'), or_low=('low', 'min')).reset_index()
    or_ranges['or_size'] = or_ranges['or_high'] - or_ranges['or_low']
    or_ranges = or_ranges[or_ranges['or_size'] > 0.001]

    after_or = ((df.index.hour > or_start_h) | ((df.index.hour == or_start_h) & (df.index.minute >= or_end_m)))
    is_session = after_or & (df.index.hour < session_end_h)
    session = df[is_session].copy()
    session = session.reset_index().merge(or_ranges, on='date', how='inner').set_index('ts_event')

    session['bo_up'] = session['close'] > session['or_high']
    session['bo_dn'] = session['close'] < session['or_low']
    session['bo'] = session['bo_up'] | session['bo_dn']
    session['cum'] = session.groupby('date')['bo'].cumsum()

    first = session[session['bo'] & (session['cum'] == 1)].copy()
    first['direction'] = np.where(first['bo_up'], 'BUY', 'SELL')

    session['next_open'] = session['open'].shift(-1)
    session['next_date'] = session['date'].shift(-1)
    session.loc[session['date'] != session['next_date'], 'next_open'] = np.nan
    first['entry_price'] = session.loc[first.index, 'next_open'].values
    first = first.dropna(subset=['entry_price'])

    grouped = {d: g for d, g in session.groupby('date')}
    pnl = []
    for ts, row in first.iterrows():
        day = grouped.get(row['date'])
        rem = day[day.index > ts]
        if len(rem) == 0:
            pnl.append(np.nan); continue
        target = ts + pd.Timedelta(minutes=exit_minutes)
        fut = rem[rem.index <= target]
        exit_p = fut.iloc[-1]['close'] if len(fut) > 0 else rem.iloc[-1]['close']
        move = (exit_p - row['entry_price']) if row['direction'] == 'BUY' else (row['entry_price'] - exit_p)
        pnl.append(move)
    first['move'] = pnl
    first = first.dropna(subset=['move'])

    first['date_ts'] = pd.to_datetime(first['date'])
    first['year'] = first['date_ts'].dt.year
    first['weekday'] = first['date_ts'].dt.day_name()
    first['price'] = first['entry_price']
    first['or_pct'] = first['or_size'] / first['price'] * 100.0
    first['atr'] = first['date_ts'].map(atr)
    first['or_atr'] = first['or_size'] / first['atr']
    first['pnl_gross'] = first['move'] * TICK_VALUE
    first['pnl'] = first['pnl_gross'] - cost  # net of round-trip cost
    first['win'] = first['pnl'] > 0
    return first.reset_index()[['date', 'date_ts', 'year', 'weekday', 'direction',
                                'entry_price', 'price', 'or_size', 'or_pct', 'atr', 'or_atr',
                                'move', 'pnl_gross', 'pnl', 'win']]


def summarize(s):
    if len(s) == 0:
        return dict(N=0, win=float('nan'), avg=float('nan'), med=float('nan'), total=float('nan'))
    return dict(N=len(s), win=s['win'].mean() * 100, avg=s['pnl'].mean(),
                med=s['pnl'].median(), total=s['pnl'].sum())


def fmt(s, label=''):
    d = summarize(s)
    return f"{label:24s} N={d['N']:>5,} Win%={d['win']:5.1f} $/trade={d['avg']:+7.0f} med={d['med']:+7.0f} total={d['total']:+10,.0f}"
