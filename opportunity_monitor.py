import concurrent.futures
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

def book(venue,base,quote):
    start=time.monotonic()
    if venue=="Coinbase":
        d=get("https://api.exchange.coinbase.com/products/"+base+"-"+quote+"/book?level=2")
    else:
        pair=("XBT" if base=="BTC" else base)+quote
        d=get("https://api.kraken.com/0/public/Depth?"+urllib.parse.urlencode({"pair":pair,"count":100}))
        if d["error"]: raise ValueError("Pair unavailable")
        d=next(iter(d["result"].values()))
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
    quote=b.selectbox("Quote currency",["USD","EUR","USDC","USDT","BTC"] if base!="BTC" else ["USD","EUR","USDC","USDT"])
    budget=c.number_input("Buy notional ("+quote+")",min_value=0.000001,value=0.01 if quote=="BTC" else 1000.,format="%.6f",key="budget_"+quote)
    with st.expander("Execution fees and assumptions",expanded=False):
        x,y=st.columns(2)
        fees={"Coinbase":x.number_input("Coinbase taker fee (bps)",0.,500.,60.),"Kraken":y.number_input("Kraken taker fee (bps)",0.,500.,40.)}
        reserve=x.number_input("Latency / extra slippage reserve per leg (bps)",0.,500.,5.)
        transfer=y.number_input("Allocated withdrawal / network cost ("+quote+")",min_value=0.,value=0.,format="%.6f",key="transfer_"+quote)
        rebalance=x.number_input("Other rebalancing / conversion costs ("+quote+")",min_value=0.,value=0.,format="%.6f",key="rebalance_"+quote)
        st.caption("Assumed fees, not verified account tiers. Prefunded spot execution; no borrowing. Enter expected allocated transfer, network, conversion and rebalancing costs in quote currency. Order-book slippage is already calculated separately.")
    auto=st.checkbox("Auto-refresh every 10 seconds",value=True)
    @st.fragment(run_every=10 if auto else None)
    def monitor():
        st.button("Refresh order books")
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                jobs={v:pool.submit(book,v,base,quote) for v in fees}
                books={v:f.result() for v,f in jobs.items()}
            stamps=[b["received"] for b in books.values()]
            if max(stamps)-min(stamps)>1.5 or time.monotonic()-min(stamps)>2: raise ValueError("Snapshots too far apart")
            routes=[r for buy,sell in [("Coinbase","Kraken"),("Kraken","Coinbase")] if (r:=route(books,buy,sell,budget,fees,reserve,transfer+rebalance)) is not None]
            st.caption(f"{base}/{quote} · Retrieved {pd.Timestamp.now(tz='UTC').strftime('%H:%M:%S')} UTC · public snapshots")
            if not routes:
                st.warning("Insufficient displayed depth for selected notional.")
                return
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
            st.subheader("All execution routes")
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
