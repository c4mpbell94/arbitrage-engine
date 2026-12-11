import json
import urllib.request
import streamlit as st
import pandas as pd
import math

TOKENS={
"Ethereum":{"WETH":"0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2","WBTC":"0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599"},
"Arbitrum":{"WETH":"0x82aF49447D8a07e3bd95BD0d56f35241523fBab1"},
"Base":{"WETH":"0x4200000000000000000000000000000000000006"},
"Solana":{"SOL":"So11111111111111111111111111111111111111112"}}
CHAINS={"Ethereum":"ethereum","Arbitrum":"arbitrum","Base":"base","Solana":"solana"}

@st.cache_data(ttl=30,show_spinner=False)
def pools(chain,address):
    url="https://api.dexscreener.com/token-pairs/v1/"+CHAINS[chain]+"/"+address
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"ArbitrageEngine/DEX"}),timeout=10) as r:
        return json.load(r)

import itertools
import plotly.graph_objects as go

def render_dex():
    st.header("Decentralised opportunity scanner")
    st.caption("Scenario estimates from reported pool prices and reserves. Not executable swap quotes.")
    a,b,c=st.columns(3)
    chain=a.selectbox("Blockchain",list(TOKENS))
    token=b.selectbox("Asset",list(TOKENS[chain]))
    address=TOKENS[chain][token]
    try: raw=pools(chain,address)
    except Exception as e:
        st.warning("DEX data unavailable: "+type(e).__name__)
        return
    def identity(s): return s if chain=="Solana" else s.lower()
    candidates=[p for p in raw if p.get("chainId")==CHAINS[chain] and identity(p.get("baseToken",{}).get("address",""))==identity(address) and p.get("quoteToken",{}).get("address")]
    quotes={identity(p["quoteToken"]["address"]):p["quoteToken"].get("symbol","Token") for p in candidates}
    if not quotes:
        st.info("No matching quote tokens.")
        return
    q=c.selectbox("Quote currency",list(quotes),format_func=lambda k:quotes[k]+" · "+k[:8]+"…")
    quote=quotes[q]
    a,b=st.columns(2)
    budget=a.number_input("Buy notional ("+quote+")",min_value=0.000001,value=1000. if quote in ("USDC","USDT","DAI") else 0.1,format="%.6f",key="dex_budget_"+q)
    minimum=b.number_input("Minimum reported liquidity (USD)",min_value=10000,value=1000000,step=100000)
    max_impact=st.number_input("Maximum modelled price impact per leg (%)",0.01,5.0,0.5,step=0.1)
    max_gap=st.number_input("Maximum plausible raw price discrepancy (%)",0.1,20.0,3.0,step=0.5)
    venues=sorted({p.get("dexId","Unknown") for p in candidates if identity(p["quoteToken"]["address"])==q})
    selected=st.multiselect("Exchanges",venues,default=venues,key="dex_venues")
    with st.expander("Execution fees and assumptions"):
        x,y=st.columns(2)
        fees={v:x.number_input(v+" assumed swap fee (bps)",0.,500.,30.,key="dex_fee_"+v) for v in selected}
        reserve=y.number_input("Slippage / MEV reserve per leg (bps)",0.,500.,10.)
        gas=y.number_input("Total gas cost ("+quote+")",min_value=0.,value=0.,format="%.6f",key="dex_gas_"+q)
        other=y.number_input("Approval / other allocated costs ("+quote+")",min_value=0.,value=0.,format="%.6f",key="dex_other_"+q)
        st.caption("Enter actual estimated costs in quote units. Zero gas is not a verified fee. Constant-product scenario only; concentrated liquidity and stable-swap curves are not represented.")
    auto=st.checkbox("Auto-refresh every 30 seconds",value=True,key="dex_auto")
    @st.fragment(run_every=30 if auto else None)
    def monitor():
        if st.button("Refresh pools"): pools.clear()
        try: data=pools(chain,address)
        except Exception as e:
            st.warning("DEX data unavailable: "+type(e).__name__); return
        books={}; rejected=0
        for p in data:
            try:
                v=p["dexId"]; l=p["liquidity"]; price=float(p["priceNative"]); x=float(l["base"]); y=float(l["quote"]); usd=float(l["usd"])
                if p["chainId"]!=CHAINS[chain] or identity(p["baseToken"]["address"])!=identity(address) or identity(p["quoteToken"]["address"])!=q or v not in selected: continue
                if not all(math.isfinite(n) and n>0 for n in (price,x,y,usd)) or usd<minimum: continue
                # Reserve-implied spot must agree with reported spot; reject inconsistent units.
                implied=y/x
                if abs(implied/price-1)>0.01 or budget/y*100>max_impact:
                    rejected+=1
                    continue
                label=v+" · "+p["pairAddress"][:8]+"…"+p["pairAddress"][-4:]
                books[label]=(v,price,x,y,usd)
            except (KeyError,TypeError,ValueError): continue
        books=dict(sorted(books.items(),key=lambda item:item[1][4],reverse=True)[:20])
        st.caption(f"{token}/{quote} · {len(books)} pools · top 20 by reported liquidity · retrieved {pd.Timestamp.now(tz='UTC').strftime('%H:%M:%S')} UTC")
        routes=[]; rejected_routes=0
        for buy,sell in itertools.permutations(books,2):
            bv,bp,bx,by,_=books[buy]; sv,sp,sx,sy,_=books[sell]
            # Reject extreme price discrepancies and size relative to either reserve.
            if abs(sp/bp-1)*100>max_gap:
                rejected_routes+=1
                continue
            # Constant-product approximation, not a protocol-specific quote.
            bf=budget*fees[bv]/10000
            qty0=bx*budget/(by+budget)
            qty=bx*(budget-bf)/(by+budget-bf)
            if qty<=0: continue
            buy_impact=budget/by*100
            sell_impact=qty/sx*100
            if max(buy_impact,sell_impact)>max_impact:
                rejected_routes+=1
                continue
            rev0=sy*qty/(sx+qty)
            rev=sy*(qty*(1-fees[sv]/10000))/(sx+qty*(1-fees[sv]/10000))
            gross=budget*((sy/sx)/(by/bx)-1)
            depth=gross-(sy*qty0/(sx+qty0)-budget)
            buyfee=sy*qty0/(sx+qty0)-rev0
            sellfee=rev0-rev
            buffer=(budget+rev)*reserve/10000
            net=rev-budget-buffer-gas-other
            if not math.isfinite(net) or net/budget*100>max_gap:
                rejected_routes+=1
                continue
            routes.append(dict(buy_impact_pct=buy_impact,sell_impact_pct=sell_impact,buy=buy,sell=sell,qty=qty,buy_vwap=budget/qty,sell_vwap=rev/qty,gross=gross,depth=depth,buy_fee=buyfee,sell_fee=sellfee,buffer=buffer,gas=gas,other=other,net=net,return_bps=net/budget*10000))
        st.caption(f"Rejected {rejected} pools for inconsistent reserves or buy impact; rejected {rejected_routes} routes for price discrepancy or impact limits.")
        if not routes:
            st.info("No routes passed liquidity, reserve consistency and price impact checks."); return
        routes.sort(key=lambda r:r["net"],reverse=True)
        best=routes[0]
        st.info(("UNVERIFIED POSITIVE SCENARIO — " if best["net"]>0 else "NO POSITIVE MODELLED EDGE — ")+best["buy"]+" → "+best["sell"])
        x,y,z=st.columns(3)
        x.metric("Buy on "+best["buy"],f"{best['buy_vwap']:,.6f} {quote}")
        y.metric("Sell on "+best["sell"],f"{best['sell_vwap']:,.6f} {quote}")
        z.metric("Modelled net edge",f"{best['net']:+,.6f} {quote}",f"{best['return_bps']:+.2f} bps")
        st.caption(f"Matched quantity: {best['qty']:.8f} {token} · Swap fees included in effective prices")
        fig=go.Figure(go.Waterfall(measure=["absolute"]+["relative"]*6+["total"],x=["Gross spread","Pool impact","Buy fee","Sell fee","Slippage reserve","Gas","Other costs","Net edge"],y=[best["gross"],-best["depth"],-best["buy_fee"],-best["sell_fee"],-best["buffer"],-gas,-other,0],increasing={"marker":{"color":"#36B98A"}},decreasing={"marker":{"color":"#E16A75"}},totals={"marker":{"color":"#48B8D0"}}))
        fig.update_layout(height=340,margin=dict(l=10,r=10,t=20,b=10),yaxis_title=quote)
        st.plotly_chart(fig,use_container_width=True)
        st.subheader("All execution routes · ranked by modelled net edge")
        matrix=pd.DataFrame(index=list(books),columns=list(books),dtype=float)
        for r in routes: matrix.loc[r["buy"],r["sell"]]=r["return_bps"]
        heat=go.Figure(go.Heatmap(z=matrix.values,x=list(matrix.columns),y=list(matrix.index),colorscale="RdYlGn",zmid=0,colorbar=dict(title="Net bps")))
        heat.update_layout(height=420,xaxis_title="Sell pool",yaxis_title="Buy pool")
        st.plotly_chart(heat,use_container_width=True)
        st.dataframe(pd.DataFrame(routes),hide_index=True)
        st.subheader("Liquidity and price impact")
        fig=go.Figure()
        for label,(v,p,x,y,usd) in books.items():
            sizes=[budget*i/10 for i in range(1,21)]
            impact=[s/y*100 for s in sizes]
            fig.add_scatter(x=sizes,y=impact,name=label,mode="lines")
        fig.update_layout(height=330,xaxis_title="Buy notional ("+quote+")",yaxis_title="Modelled price impact (%)")
        st.plotly_chart(fig,use_container_width=True)
        st.dataframe(pd.DataFrame([{"Pool":k,"DEX":v,"Reported price":p,"Base reserve":x,"Quote reserve":y,"Liquidity USD":usd} for k,(v,p,x,y,usd) in books.items()]),hide_index=True)
        if gas==0: st.warning("Gas cost is unset (zero); net edge excludes actual gas.")
        st.warning("Scenario only: pool curves, fees, gas, token taxes, freshness and executable quotes are unverified. Do not treat positive modelled edge as executable arbitrage. Same-chain identical token contracts only.")
    monitor()
