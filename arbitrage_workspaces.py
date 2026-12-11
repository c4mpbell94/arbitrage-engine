import streamlit as st
from paper_dashboard import render_paper
import pandas as pd
import urllib.request
import json
import math
from research_visuals import cost_surface, option_surface
import concurrent.futures

def request(url):
    req=urllib.request.Request(url,headers={"User-Agent":"ArbitrageEngine/0.5"})
    with urllib.request.urlopen(req,timeout=8) as response:
        return json.load(response)

def coinbase():
    d=request("https://api.exchange.coinbase.com/products/BTC-USD/ticker")
    return float(d["bid"]),float(d["ask"]),d.get("time","")

def kraken():
    d=request("https://api.kraken.com/0/public/Ticker?pair=XBTUSD")
    if d["error"]: raise ValueError("Kraken API error")
    q=next(iter(d["result"].values()))
    return float(q["b"][0]),float(q["a"][0]),"Not supplied by endpoint"

def pure():
    st.header("Pure arbitrage")
    st.caption("BTC/USD cross-venue indicative quotes. Public endpoints; no orders.")
    fee=st.number_input("Assumed taker fee per leg (bps)",0.,200.,40.)
    slip=st.number_input("Additional slippage per leg (bps)",0.,100.,5.)
    @st.fragment(run_every=15)
    def monitor():
        st.button("Refresh cross-venue quotes")
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(coinbase); b=pool.submit(kraken)
                quotes={"Coinbase":a.result(),"Kraken":b.result()}
            st.dataframe(pd.DataFrame([{"Venue":k,"Bid":v[0],"Ask":v[1],"Source timestamp":v[2]} for k,v in quotes.items()]),hide_index=True)
            rows=[]
            for buy,sell in [("Coinbase","Kraken"),("Kraken","Coinbase")]:
                ask=quotes[buy][1]; bid=quotes[sell][0]
                if not all(math.isfinite(v) and v>0 for v in (ask,bid)): raise ValueError("Invalid quote")
                net=bid-ask-(bid+ask)*(fee+slip)/10000
                rows.append({"Buy":buy,"Sell":sell,"Gross USD/BTC":bid-ask,"Estimated net USD/BTC":net})
            st.dataframe(pd.DataFrame(rows),hide_index=True)
            st.caption("Retrieved UTC: "+pd.Timestamp.now(tz="UTC").isoformat())
            st.warning("Indicative only: quotes are not synchronised, depth and inventory are unverified, fees are assumptions. No executable opportunity is confirmed.")
        except Exception as e:
            st.error("Public market data unavailable: "+type(e).__name__)
    monitor()
    render_paper()
    cost_surface()
    st.subheader("Triangular arbitrage")
    st.info("Planned: executable three-leg order-book scanner.")

def derivatives():
    st.header("Derivatives arbitrage")
    st.caption("Manual European option parity calculator; not a live options feed.")
    s=st.number_input("Spot price",min_value=0.01,value=100.)
    k=st.number_input("Strike",min_value=0.01,value=100.)
    days=st.number_input("Days to expiry",min_value=0,value=30)
    rate=st.number_input("Continuously compounded annual rate (%)",value=4.)
    div=st.number_input("Continuous dividend yield (%)",value=0.)
    cb=st.number_input("Call bid",min_value=0.,value=3.)
    ca=st.number_input("Call ask",min_value=0.,value=3.2)
    pb=st.number_input("Put bid",min_value=0.,value=2.5)
    pa=st.number_input("Put ask",min_value=0.,value=2.7)
    t=days/365
    parity=s*math.exp(-div/100*t)-k*math.exp(-rate/100*t)
    st.latex(r"C-P=Se^{-qT}-Ke^{-rT}")
    st.metric("Theoretical call minus put",f"{parity:.4f}")
    if cb>ca or pb>pa:
        st.error("Bid cannot exceed ask.")
    else:
        st.metric("Midpoint parity residual",f"{(cb+ca-pb-pa)/2-parity:.4f}")
        st.write("Option-side executable difference interval:",round(cb-pa,4), "to",round(ca-pb,4))
    st.warning("Manual inputs only. Stock execution, borrowing, dividends, exercise style and costs must be verified. US equity options are generally American-style; European equality is not directly applicable.")
    option_surface(s,k,rate,div)
    st.subheader("Futures cost of carry")
    st.latex(r"F_0=Se^{(r-q)T}")
    st.metric("Theoretical forward price",f"{s*math.exp((rate-div)/100*t):.4f}")
    st.caption("Assumes continuous carry and no other costs. Live futures data and execution are not implemented.")
