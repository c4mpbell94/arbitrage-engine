from opportunity_log import safe_record
import concurrent.futures
import itertools
import ccxt

VENUES={'Coinbase':'coinbaseexchange','Kraken':'kraken','Binance':'binance','OKX':'okx','Bybit':'bybit','Bitstamp':'bitstamp','Gemini':'gemini','KuCoin':'kucoin','Bitfinex':'bitfinex','Gate.io':'gate','MEXC':'mexc','Crypto.com':'cryptocom','BTC Markets':'btcmarkets','Independent Reserve':'independentreserve'}

import math
import time
import urllib.request
import urllib.parse
import json
import pandas as pd
import streamlit as st
import plotly.graph_objects as go

def get(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"ArbitrageEngine/0.8"}),timeout=6) as r:
        return json.load(r)

@st.cache_resource(ttl=3600)
def exchange(venue):
    e=getattr(ccxt,VENUES[venue])({'enableRateLimit':True,'timeout':8000,'options':{'defaultType':'spot'}})
    e.load_markets()
    return e

@st.cache_data(ttl=8,show_spinner=False)
def book(venue,base,quote):
    start=time.monotonic()
    e=exchange(venue)
    symbol=base+"/"+quote
    m=e.markets.get(symbol)
    if not m or not m.get("spot") or m.get("active") is False: raise ValueError("Spot pair unavailable")
    start=time.monotonic()
    d=e.fetch_order_book(symbol)
    timestamp=d.get("timestamp")
    if timestamp and abs(time.time()*1000-timestamp)>15000: raise ValueError("Stale exchange timestamp")
    out={}
    for side in ("bids","asks"):
        levels=[(float(x[0]),float(x[1])) for x in d[side]]
        if not levels or any(not math.isfinite(p) or not math.isfinite(q) or p<=0 or q<=0 for p,q in levels): raise ValueError("Invalid book")
        out[side]=sorted(levels,reverse=side=="bids")
    if out["bids"][0][0]>=out["asks"][0][0] or time.monotonic()-start>4: raise ValueError("Crossed or slow book")
    out["received"]=time.monotonic()
    return out

def buy_quantity(levels,budget):
    qty=0.
    for p,q in levels:
        take=min(q,budget/p); qty+=take; budget-=take*p
        if budget<=1e-8: return qty
    return None

def proceeds(levels,qty):
    total=0.
    for p,q in levels:
        take=min(q,qty); total+=take*p; qty-=take
        if qty<=1e-10: return total
    return None

def route(books,buy,sell,budget,fees,reserve,fixed):
    a=books[buy]["asks"]; b=books[sell]["bids"]
    qty=buy_quantity(a,budget)
    if qty is None: return None
    revenue=proceeds(b,qty)
    if revenue is None: return None
    gross=qty*(b[0][0]-a[0][0])
    depth=gross-(revenue-budget)
    bf=budget*fees[buy]/10000; sf=revenue*fees[sell]/10000
    buffer=(budget+revenue)*reserve/10000
    net=revenue-budget-bf-sf-buffer-fixed
    return dict(buy=buy,sell=sell,qty=qty,buy_vwap=budget/qty,sell_vwap=revenue/qty,gross=gross,depth=depth,buy_fee=bf,sell_fee=sf,buffer=buffer,fixed=fixed,net=net,return_bps=net/(budget+bf)*10000,revenue=revenue)

def render():
    st.header("Cross-exchange opportunity scanner")
    a,b,c=st.columns(3)
    base=a.selectbox("Asset",["BTC","ETH","SOL","XRP","ADA","DOGE","LINK","AVAX","LTC","BCH","DOT"])
    quote=b.selectbox("Quote currency",["USD","EUR","AUD","USDC","USDT","BTC"] if base!="BTC" else ["USD","EUR","AUD","USDC","USDT"])
    budget=c.number_input("Buy notional ("+quote+")",min_value=0.000001,value=0.01 if quote=="BTC" else 1000.,format="%.6f",key="budget_"+quote)
    selected=st.multiselect("Exchanges",list(VENUES),default=list(VENUES))
    if len(selected)<2:
        st.info("Select at least two exchanges.")
        return
    with st.expander("Execution fees and assumptions",expanded=False):
        x,y=st.columns(2)
        fees={v:(x if i%2==0 else y).number_input(v+" taker fee (bps)",0.,500.,60. if v=="Coinbase" else 40.,key="fee_"+v) for i,v in enumerate(selected)}
        reserve=x.number_input("Latency / extra slippage reserve per leg (bps)",0.,500.,5.)
        transfer=y.number_input("Allocated withdrawal / network cost ("+quote+")",min_value=0.,value=0.,format="%.6f",key="transfer_"+quote)
        rebalance=x.number_input("Other rebalancing / conversion costs ("+quote+")",min_value=0.,value=0.,format="%.6f",key="rebalance_"+quote)
        st.caption("Assumed fees, not verified account tiers. Prefunded spot execution; no borrowing. Enter expected allocated transfer, network, conversion and rebalancing costs in quote currency. Order-book slippage is already calculated separately.")
    auto=st.checkbox("Auto-refresh every 10 seconds",value=True)
    @st.fragment(run_every=10 if auto else None)
    def monitor():
        st.button("Refresh order books")
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                jobs={v:pool.submit(book,v,base,quote) for v in fees}
                books={}; failures={}
                for v,f in jobs.items():
                    try: books[v]=f.result()
                    except Exception as exc: failures[v]=type(exc).__name__
            st.caption(f"{len(books)} / {len(selected)} venues returned books")
            if failures:
                with st.expander("Unavailable venues"): st.write(failures)
            if len(books)<2:
                st.warning("Fewer than two venues available for this pair.")
                return
            routes=[]
            for buy,sell in itertools.permutations(books,2):
                stamps=[books[v]["received"] for v in (buy,sell)]
                if max(stamps)-min(stamps)>2 or time.monotonic()-min(stamps)>12: continue
                r=route(books,buy,sell,budget,fees,reserve,transfer+rebalance)
                if r is not None: routes.append(r)
            routes.sort(key=lambda r:r["net"],reverse=True)
            st.caption(f"{base}/{quote} · Retrieved {pd.Timestamp.now(tz='UTC').strftime('%H:%M:%S')} UTC · public snapshots")
            if not routes:
                st.warning("No sufficiently recent, aligned books with enough depth for this notional.")
                return
            safe_record("CEX order book","",base+"/"+quote,quote,budget,routes)
            best=max(routes,key=lambda r:r["net"])
            if best["net"]>0: st.success("POSITIVE ESTIMATED EDGE — "+best["buy"]+" → "+best["sell"])
            else: st.info("NO PROFITABLE ROUTE AFTER ASSUMED COSTS")
            x,y,z=st.columns(3)
            x.metric("Buy on "+best["buy"],f"{best['buy_vwap']:,.6f} {quote}")
            y.metric("Sell on "+best["sell"],f"{best['sell_vwap']:,.6f} {quote}")
            z.metric("Estimated net edge",f"{best['net']:+,.6f} {quote}",f"{best['return_bps']:+.2f} bps")
            st.caption(f"Matched quantity: {best['qty']:.8f} {base} · Buy notional excludes buy fee · Required cash: {budget+best['buy_fee']:,.6f} {quote}")
            fig=go.Figure(go.Waterfall(measure=["absolute"]+["relative"]*5+["total"],x=["Gross spread","Book slippage","Buy fee","Sell fee","Latency reserve","Other costs","Net edge"],y=[best["gross"],-best["depth"],-best["buy_fee"],-best["sell_fee"],-best["buffer"],-best["fixed"],0],increasing={"marker":{"color":"#36B98A"}},decreasing={"marker":{"color":"#E16A75"}},totals={"marker":{"color":"#48B8D0"}}))
            fig.update_layout(height=340,margin=dict(l=10,r=10,t=20,b=10),yaxis_title=quote)
            st.plotly_chart(fig,use_container_width=True)
            st.subheader("All execution routes · ranked by net edge")
            matrix=pd.DataFrame(index=list(books),columns=list(books),dtype=float)
            for r in routes: matrix.loc[r["buy"],r["sell"]]=r["return_bps"]
            heat=go.Figure(go.Heatmap(z=matrix.values,x=list(matrix.columns),y=list(matrix.index),colorscale="RdYlGn",zmid=0,colorbar=dict(title="Net bps"),hovertemplate="Buy %{y}<br>Sell %{x}<br>Net %{z:.2f} bps<extra></extra>"))
            heat.update_layout(height=420,xaxis_title="Sell venue",yaxis_title="Buy venue")
            st.plotly_chart(heat,use_container_width=True)
            st.dataframe(pd.DataFrame(routes)[["buy","sell","qty","buy_vwap","sell_vwap","gross","depth","buy_fee","sell_fee","buffer","fixed","net","return_bps"]],hide_index=True)
            st.subheader("Order book comparison")
            st.dataframe(pd.DataFrame([{"Exchange":v,"Best bid":b["bids"][0][0],"Best ask":b["asks"][0][0],"Bid levels":len(b["bids"]),"Ask levels":len(b["asks"])} for v,b in books.items()]),hide_index=True)
            fig=go.Figure()
            for v,b in books.items():
                for side in ("bids","asks"):
                    levels=b[side][:30]; cumulative=[]; total=0
                    for p,q in levels: total+=q; cumulative.append(total)
                    fig.add_scatter(x=[p for p,q in levels],y=cumulative,mode="lines",line_shape="hv",name=v+" "+side)
            fig.update_layout(height=330,xaxis_title="Price ("+quote+")",yaxis_title="Cumulative "+base,margin=dict(l=10,r=10,t=20,b=10))
            st.plotly_chart(fig,use_container_width=True)
            st.caption("Indicative only. Exchange-side freshness, available account balances, fee tiers, minimum order sizes, precision and independent-leg fills are not verified. No execution or transfer is triggered.")
        except Exception as e:
            st.warning("Cannot compare this pair right now. It may not be listed on both exchanges, or market data may be unavailable. "+type(e).__name__)
    monitor()
