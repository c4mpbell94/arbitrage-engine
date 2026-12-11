"""Daily adjusted market prices; no synthetic fallback."""
import pandas as pd
import numpy as np

def fetch_pair(a,b,years):
    import yfinance as yf
    a,b=a.strip().upper(),b.strip().upper()
    if not a or not b or a==b: raise ValueError('Enter two distinct tickers.')
    end=pd.Timestamp.now(tz='America/New_York').normalize().tz_localize(None)
    start=end-pd.DateOffset(years=years)
    series=[]
    for ticker in (a,b):
        h=yf.Ticker(ticker).history(start=start.date(),end=end.date(),interval='1d',auto_adjust=True,raise_errors=True)
        if h.empty: raise ValueError(f'No data returned for {ticker}')
        s=h['Close'].copy(); s.index=pd.DatetimeIndex(s.index).tz_localize(None).normalize(); series.append(s.rename(ticker))
    p=pd.concat(series,axis=1,join='inner').dropna().sort_index()
    if p.empty or not p.index.is_unique or not np.isfinite(p.to_numpy()).all() or (p<=0).any().any(): raise ValueError('Invalid or missing aligned market prices.')
    return p, pd.Timestamp.now(tz='UTC').isoformat()
