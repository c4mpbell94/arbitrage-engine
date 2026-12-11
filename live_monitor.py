import json
import hmac
import urllib.request
import urllib.parse
import streamlit as st
import pandas as pd
from quote_stream import render_stream

def render():
    st.header("Live market monitor")
    st.caption("Alpaca streaming quotes · paper account only · no order execution")
    try:
        key=st.secrets["ALPACA_API_KEY"]
        secret=st.secrets["ALPACA_SECRET_KEY"]
        password=st.secrets["DASHBOARD_PASSWORD"]
        if not all(isinstance(v,str) and v.strip() for v in (key,secret,password)):
            raise ValueError()
    except Exception:
        st.info("Configure ALPACA_API_KEY, ALPACA_SECRET_KEY and DASHBOARD_PASSWORD in Streamlit Secrets.")
        return
    entered=st.text_input("Dashboard password",type="password",key="live_password")
    if not hmac.compare_digest(entered.encode(),password.encode()):
        st.info("Owner authentication required.")
        return
    view=st.radio('Live view',['Streaming pair','Paper account / REST snapshot'],horizontal=True)
    if view=='Streaming pair':
        render_stream(key,secret)
        return
    def get(base,path,params=None):
        url=base+path
        if params: url+="?"+urllib.parse.urlencode(params)
        req=urllib.request.Request(url,headers={"APCA-API-KEY-ID":key,"APCA-API-SECRET-KEY":secret})
        with urllib.request.urlopen(req,timeout=12) as response:
            return json.load(response)
    symbols=st.text_input("US symbols","KO,PEP",key="live_symbols")
    tickers=list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))[:10]
    auto=st.checkbox("Refresh every 15 seconds",value=False)
    @st.fragment(run_every=15 if auto else None)
    def monitor():
        st.button("Refresh quotes and account")
        try:
            base="https://paper-api.alpaca.markets"
            account=get(base,"/v2/account")
            clock=get(base,"/v2/clock")
            positions=get(base,"/v2/positions")
            cols=st.columns(3)
            for col,label,field in zip(cols,["Paper equity","Cash","Buying power"],["equity","cash","buying_power"]):
                col.metric(label,f"USD {float(account[field]):,.2f}")
            st.write("Regular market: "+("Open" if clock["is_open"] else "Closed"))
            if tickers:
                data=get("https://data.alpaca.markets","/v2/stocks/quotes/latest",{"symbols":",".join(tickers),"feed":"iex"})
                rows=[]
                for symbol in tickers:
                    q=data.get("quotes",{}).get(symbol,{})
                    bid=q.get("bp"); ask=q.get("ap"); stamp=q.get("t")
                    age=(pd.Timestamp.now(tz="UTC")-pd.Timestamp(stamp)).total_seconds() if stamp else None
                    rows.append({"Symbol":symbol,"Bid":bid,"Ask":ask,"Mid":(bid+ask)/2 if bid and ask else None,"Quote UTC":stamp,"Age (s)":round(age,1) if age is not None else None})
                st.dataframe(pd.DataFrame(rows),hide_index=True)
            st.subheader("Paper positions")
            if positions:
                st.dataframe(pd.DataFrame([{k:p.get(k) for k in ("symbol","qty","side","market_value","unrealized_pl")} for p in positions]),hide_index=True)
            else: st.caption("No open positions.")
            st.caption("Last successful poll: "+pd.Timestamp.now(tz="UTC").isoformat())
        except Exception as exc:
            st.error("Alpaca request failed. Check paper credentials, data entitlement and connectivity. "+type(exc).__name__)
    monitor()
