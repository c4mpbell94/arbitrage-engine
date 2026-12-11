import math,json,urllib.request
import streamlit as st
import pandas as pd
import plotly.graph_objects as go

@st.cache_data(ttl=60,show_spinner=False)
def usd_rate(quote):
    if quote=="USD": return 1.
    try:
        with urllib.request.urlopen("https://api.coinbase.com/v2/prices/"+quote+"-USD/spot",timeout=5) as r:
            v=float(json.load(r)["data"]["amount"])
        return v if math.isfinite(v) and v>0 else None
    except Exception: return None

def usd_label(v):
    return f"${v:+,.2f} USD" if v is not None and math.isfinite(v) else "USD unavailable"

def heatmap(matrix,dollars):
    return go.Figure(go.Heatmap(z=matrix.values,customdata=dollars.reindex(index=matrix.index,columns=matrix.columns).values,x=list(matrix.columns),y=list(matrix.index),colorscale="RdYlGn",zmid=0,colorbar=dict(title="Net %"),hoverongaps=False,hovertemplate="Buy %{y}<br>Sell %{x}<br>Net %{z:.4f}%<br>USD %{customdata:+.2f}<extra></extra>"))

def table_routes(routes):
    return pd.DataFrame(routes).assign(**{"Net %":lambda d:d.return_bps/100}).drop(columns=["return_bps"])
