from edge_display import usd_rate, usd_label, heatmap, table_routes
from opportunity_log import safe_record
import json
import urllib.request
import streamlit as st
import pandas as pd
import math
from chain_gas import estimate
import concurrent.futures

TOKENS={
"Ethereum":{"cbBTC":"0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf","WETH":"0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2","WBTC":"0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599"},
"Arbitrum":{"WBTC":"0x2f2a2543B76A4166549F7aaB2e75Bef0aefC5B0f","WETH":"0x82aF49447D8a07e3bd95BD0d56f35241523fBab1"},
"Base":{"cbBTC":"0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf","WETH":"0x4200000000000000000000000000000000000006"},
"Optimism":{"WBTC":"0x68f180fcCe6836688e9084f035309E29Bf0A2095","WETH":"0x4200000000000000000000000000000000000006"},
"Polygon":{"WBTC":"0x1BFD67037B42Cf73acF2047067bd4F2C47D9BfD6","WETH":"0x7ceB23fD6bC0adD59E62ac25578270cFf1b9f619"},
"Avalanche":{"BTC.b":"0x152b9d0FdC40C096757F570A51E494bd4b943E50","WAVAX":"0xB31f66AA3C1e785363F0875A1B74E27b85FD66c7"},
"Solana":{"SOL":"So11111111111111111111111111111111111111112"}}
CHAINS={"Ethereum":"ethereum","Arbitrum":"arbitrum","Base":"base","Solana":"solana","Optimism":"optimism","Polygon":"polygon","Avalanche":"avalanche"}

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
    mode=st.radio("Scan scope",["All selected chains","Single chain"],horizontal=True)
    if mode=="All selected chains":
        render_multichain()
        return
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
        units=y.number_input("Total compute units / gas units for both legs",min_value=21000,value=400000 if chain=="Solana" else 500000,key="units_"+chain)
        l1=y.number_input("Additional L1 data fee allowance (USD)",min_value=0.,value=2. if chain in ("Base","Optimism","Arbitrum") else 0.,key="l1_"+chain)
        gas_extra=y.number_input("Extra gas allowance ("+quote+")",min_value=0.,value=0.,format="%.6f",key="dex_gas_"+q)
        other=y.number_input("Approval / other allocated costs ("+quote+")",min_value=0.,value=0.,format="%.6f",key="dex_other_"+q)
        st.caption("Enter actual estimated costs in quote units. Zero gas is not a verified fee. Constant-product scenario only; concentrated liquidity and stable-swap curves are not represented.")
    auto=st.checkbox("Auto-refresh every 30 seconds",value=True,key="dex_auto")
    @st.fragment(run_every=30 if auto else None)
    def monitor():
        if st.button("Refresh pools"): pools.clear()
        try: data=pools(chain,address)
        except Exception as e:
            st.warning("DEX data unavailable: "+type(e).__name__); return
        try:
            gas_usd,r,unit=estimate(chain,units,l1)
            conversions=[float(p["priceUsd"])/float(p["priceNative"]) for p in data if p.get("quoteToken",{}).get("address") and identity(p["quoteToken"]["address"])==q and identity(p.get("baseToken",{}).get("address",""))==identity(address) and float(p.get("priceNative") or 0)>0 and float(p.get("priceUsd") or 0)>0]
            import statistics
            fx=statistics.median(conversions)
            if not math.isfinite(fx) or fx<=0: raise ValueError()
            gas=gas_usd/fx+gas_extra
            st.caption(f"Current RPC rate: {r:.6g} {unit} · estimated two-leg gas: {gas:.6g} {quote} (assumed units and L1 allowance)")
        except Exception:
            st.warning("Gas rate or conversion unavailable; no net routes ranked.")
            return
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
        for r in routes: r["net_usd"]=r["net"]*fx
        safe_record("DEX model",chain,token+"/"+quote,quote,budget,routes)
        best=routes[0]
        st.info(("UNVERIFIED POSITIVE SCENARIO — " if best["net"]>0 else "NO POSITIVE MODELLED EDGE — ")+best["buy"]+" → "+best["sell"])
        x,y,z=st.columns(3)
        x.metric("Buy on "+best["buy"],f"{best['buy_vwap']:,.6f} {quote}")
        y.metric("Sell on "+best["sell"],f"{best['sell_vwap']:,.6f} {quote}")
        z.metric("Modelled net edge",usd_label(best["net_usd"]),f"{best['return_bps']/100:+.4f}%")
        st.caption(f"Matched quantity: {best['qty']:.8f} {token} · Swap fees included in effective prices")
        fig=go.Figure(go.Waterfall(measure=["absolute"]+["relative"]*6+["total"],x=["Gross spread","Pool impact","Buy fee","Sell fee","Slippage reserve","Gas","Other costs","Net edge"],y=[best["gross"],-best["depth"],-best["buy_fee"],-best["sell_fee"],-best["buffer"],-gas,-other,0],increasing={"marker":{"color":"#36B98A"}},decreasing={"marker":{"color":"#E16A75"}},totals={"marker":{"color":"#48B8D0"}}))
        fig.update_layout(height=340,margin=dict(l=10,r=10,t=20,b=10),yaxis_title=quote)
        st.plotly_chart(fig,use_container_width=True)
        st.subheader("All execution routes · ranked by modelled net edge")
        matrix=pd.DataFrame(index=list(books),columns=list(books),dtype=float)
        dollars=matrix.copy()
        for r in routes:
            matrix.loc[r["buy"],r["sell"]]=r["return_bps"]/100
            dollars.loc[r["buy"],r["sell"]]=r["net_usd"]
        heat=heatmap(matrix,dollars)
        heat.update_layout(height=420,xaxis_title="Sell pool",yaxis_title="Buy pool")
        st.plotly_chart(heat,use_container_width=True)
        st.dataframe(table_routes(routes),hide_index=True)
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

def render_multichain():
    selected=st.multiselect("Networks",list(TOKENS),default=list(TOKENS))
    budget=st.number_input("Trade size (USD equivalent)",min_value=10.,value=1000.)
    minimum=st.number_input("Minimum pool liquidity (USD)",min_value=10000,value=1000000,step=100000,key="multi_liq")
    fee=st.number_input("Assumed swap fee per leg (bps)",0.,500.,30.,key="multi_fee")/10000
    auto=st.checkbox("Auto-refresh every 60 seconds",value=True,key="multi_auto")
    @st.fragment(run_every=60 if auto else None)
    def scan():
        st.button("Refresh network scan")
        rows=[]; status=[]
        for chain in selected:
            try: gas,r,unit=estimate(chain,400000 if chain=="Solana" else 500000,2. if chain in ("Base","Optimism","Arbitrum") else 0.)
            except Exception:
                status.append({"Chain":chain,"Status":"Gas unavailable"}); continue
            status.append({"Chain":chain,"Status":"Gas estimate available","Rate":r,"Unit":unit,"Estimated gas USD":gas})
            for token,address in TOKENS[chain].items():
                try: data=pools(chain,address)
                except Exception: continue
                groups={}
                norm=lambda s:s if chain=="Solana" else s.lower()
                for p in data:
                    try:
                        if p["chainId"]!=CHAINS[chain] or norm(p["baseToken"]["address"])!=norm(address): continue
                        x=float(p["liquidity"]["base"]); y=float(p["liquidity"]["quote"]); usd=float(p["liquidity"]["usd"]); price=float(p["priceNative"]); fx=float(p["priceUsd"])/price
                        if not all(math.isfinite(v) and v>0 for v in (x,y,usd,price,fx)) or usd<minimum or abs(y/x/price-1)>.01: continue
                        groups.setdefault(norm(p["quoteToken"]["address"]),[]).append((p,x,y,fx))
                    except (KeyError,ValueError,TypeError,ZeroDivisionError): continue
                for group in groups.values():
                    for (a,x,y,fx),(b,u,v,fx2) in itertools.permutations(group,2):
                        if a["pairAddress"]==b["pairAddress"] or abs(fx/fx2-1)>.01 or abs((v/u)/(y/x)-1)>.03: continue
                        n=budget/fx; qty=x*n*(1-fee)/(y+n*(1-fee))
                        if max(n/y,qty/u)>.005: continue
                        out=v*qty*(1-fee)/(u+qty*(1-fee))
                        net=(out-n)*fx-gas-(out+n)*fx*.001
                        gross=budget*((v/u)/(y/x)-1)
                        qty0=x*n/(y+n)
                        out0=v*qty0/(u+qty0)
                        out1=v*qty/(u+qty)
                        impact=gross-(out0-n)*fx
                        buyfee=(out0-out1)*fx
                        sellfee=(out1-out)*fx
                        if math.isfinite(net): rows.append({"Gross USD":gross,"Impact USD":impact,"Buy fee USD":buyfee,"Sell fee USD":sellfee,"Slippage USD":(out+n)*fx*.001,"Buy price":n/qty,"Sell price":out/qty,"Quote":a["quoteToken"]["symbol"],"Quantity":qty,"Buy reserve USD":y*fx,"Sell reserve base":u,"Buy impact %":n/y*100,"Sell impact %":qty/u*100,"Chain":chain,"Pair":token+"/"+a["quoteToken"]["symbol"],"Buy":a["dexId"],"Sell":b["dexId"],"Buy pool":a["pairAddress"],"Sell pool":b["pairAddress"],"Gas USD":gas,"Modelled net USD":net,"Net bps":net/budget*10000})
        st.dataframe(pd.DataFrame(status),hide_index=True)
        if rows:
            df=pd.DataFrame(rows).sort_values("Modelled net USD",ascending=False)
            for (network,pair),group in df.groupby(["Chain","Pair"]):
                safe_record("DEX model",network,pair,"USD",budget,[dict(r,net=r["Modelled net USD"],return_bps=r["Net bps"],buy=r["Buy"]+" "+r["Buy pool"],sell=r["Sell"]+" "+r["Sell pool"]) for r in group.to_dict("records")])
            best=df.iloc[0]
            st.info(("POSITIVE MODELLED EDGE — " if best["Modelled net USD"]>0 else "NO POSITIVE MODELLED EDGE — ")+str(best["Chain"])+" · "+str(best["Pair"]))
            a,b,c=st.columns(3)
            a.metric("Buy on "+best["Buy"],f"{best['Buy price']:,.6f} {best['Quote']}")
            b.metric("Sell on "+best["Sell"],f"{best['Sell price']:,.6f} {best['Quote']}")
            c.metric("Modelled net edge",f"${best['Modelled net USD']:+,.2f}",f"{best['Net bps']/100:+.4f}%")
            st.caption("Best ranked route · same chain · unverified scenario")
            st.subheader("Execution cost breakdown")
            fig=go.Figure(go.Waterfall(measure=["absolute"]+["relative"]*5+["total"],x=["Gross spread","Pool impact","Buy fee","Sell fee","Slippage reserve","Gas","Net edge"],y=[best["Gross USD"],-best["Impact USD"],-best["Buy fee USD"],-best["Sell fee USD"],-best["Slippage USD"],-best["Gas USD"],0],increasing={"marker":{"color":"#36B98A"}},decreasing={"marker":{"color":"#E16A75"}},totals={"marker":{"color":"#48B8D0"}}))
            fig.update_layout(height=340,margin=dict(l=10,r=10,t=20,b=10),yaxis_title="USD")
            st.plotly_chart(fig,use_container_width=True)
            st.subheader("Network opportunity comparison")
            leaders=df.groupby("Chain",as_index=False)["Modelled net USD"].max().sort_values("Modelled net USD",ascending=False)
            fig=go.Figure(go.Bar(x=leaders["Chain"],y=leaders["Modelled net USD"],marker_color=["#36B98A" if v>0 else "#E16A75" for v in leaders["Modelled net USD"]]))
            fig.update_layout(height=300,yaxis_title="Best modelled net USD")
            st.plotly_chart(fig,use_container_width=True)
            st.subheader("Arbitrage heatmap")
            subset=df.copy()
            subset["Buy label"]=subset["Chain"]+" | "+subset["Pair"]+" | "+subset["Buy"]+" | "+subset["Buy pool"]
            subset["Sell label"]=subset["Chain"]+" | "+subset["Pair"]+" | "+subset["Sell"]+" | "+subset["Sell pool"]
            labels=sorted(set(subset["Buy label"])|set(subset["Sell label"]))
            matrix=subset.pivot_table(index="Buy label",columns="Sell label",values="Net bps",aggfunc="max").reindex(index=labels,columns=labels)
            short={label:" | ".join(label.split(" | ")[:3])+" · "+label.split(" | ")[-1][:8]+"…"+label[-4:] for label in labels}
            dollars=subset.pivot_table(index="Buy label",columns="Sell label",values="Modelled net USD",aggfunc="max")
            heat=heatmap(matrix/100,dollars)
            heat.update_layout(height=max(450,min(1100,24*len(labels)+180)),xaxis_title="Sell pool",yaxis_title="Buy pool",xaxis=dict(tickmode="array",tickvals=labels,ticktext=[short[l] for l in labels],tickangle=-60),yaxis=dict(tickmode="array",tickvals=labels,ticktext=[short[l] for l in labels],autorange="reversed"))
            st.caption(f"All {len(subset)} qualifying routes across {subset['Chain'].nunique()} networks and {len(labels)} chain/pair/pool combinations. Blank cells are incompatible or rejected routes, not zero profit. Zoom to inspect dense sections.")
            st.plotly_chart(heat,use_container_width=True)
            st.subheader("Liquidity and price impact · best route")
            sizes=[budget*i/10 for i in range(1,21)]
            fig=go.Figure()
            fig.add_scatter(x=sizes,y=[s/best["Buy reserve USD"]*100 for s in sizes],name="Buy pool",mode="lines")
            # Recompute matched base amount using the observed effective buy price and reserve.
            ratio=best["Buy impact %"]/100
            fig.add_scatter(x=sizes,y=[best["Sell impact %"]*(s/budget)*(1+ratio*(1-fee))/(1+ratio*(1-fee)*s/budget) for s in sizes],name="Sell pool",mode="lines")
            fig.update_layout(height=330,xaxis_title="Trade size (USD)",yaxis_title="Modelled reserve impact (%)")
            st.plotly_chart(fig,use_container_width=True)
            st.subheader("All execution routes · ranked by modelled net edge")
            st.dataframe(df.assign(**{"Net %":df["Net bps"]/100}).drop(columns=["Net bps"]),hide_index=True)
        else: st.info("No routes passed screening.")
        st.caption("Same-chain only. Assumed 500k EVM gas / 400k Solana compute units, two signatures, $2 L1 allowance on rollups, 10 bps extra reserve per leg. No executable quotes; no bridging.")
    scan()
