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

def render_dex():
    st.subheader("Decentralised exchange discovery")
    st.caption("Indicative pool prices from DEX Screener; not executable swap quotes.")
    chain=st.selectbox("Blockchain",list(TOKENS))
    token=st.selectbox("Token",list(TOKENS[chain]))
    address=TOKENS[chain][token]
    st.code(address)
    minimum=st.number_input("Minimum reported pool liquidity (USD)",min_value=0,value=100000)
    if st.button("Refresh DEX pools"): pools.clear()
    try:
        rows=[]
        for p in pools(chain,address):
            if p.get("chainId")!=CHAINS[chain]: continue
            actual=p.get("baseToken",{}).get("address","")
            if (actual.lower()!=address.lower() if chain!="Solana" else actual!=address): continue
            price=float(p.get("priceNative") or 0)
            usd=float(p.get("priceUsd") or 0)
            liq=float((p.get("liquidity") or {}).get("usd") or 0)
            if not all(math.isfinite(v) for v in (price,usd,liq)) or min(price,usd)<=0 or liq<minimum: continue
            rows.append({"DEX":p.get("dexId"),"Pool":p.get("pairAddress"),"Quote":p.get("quoteToken",{}).get("symbol"),"Quote address":p.get("quoteToken",{}).get("address"),"Price in quote":price,"Indicative USD":usd,"Liquidity USD":liq})
        if not rows:
            st.info("No matching pools returned.")
            return
        df=pd.DataFrame(rows).sort_values("Liquidity USD",ascending=False)
        st.dataframe(df,hide_index=True)
        st.caption("Compare only identical quote-token contracts on the same chain.")
        comparisons=[]
        for quote,g in df.dropna(subset=["Quote address"]).groupby("Quote address"):
            if len(g)<2: continue
            low=g.loc[g["Price in quote"].idxmin()]; high=g.loc[g["Price in quote"].idxmax()]
            comparisons.append({"Quote":low["Quote"],"Quote address":quote,"Low DEX":low["DEX"],"High DEX":high["DEX"],"Low pool":low["Pool"],"High pool":high["Pool"],"Indicative gap bps":(high["Price in quote"]/low["Price in quote"]-1)*10000})
        if comparisons:
            st.dataframe(pd.DataFrame(comparisons).sort_values("Indicative gap bps",ascending=False),hide_index=True)
        st.warning("Discovery only: no executable arbitrage or net profit confirmed. Pool fees, price impact, gas, approvals, MEV, token taxes and quote freshness are not verified. Wrapped tokens are not interchangeable with native assets without conversion. No wallet or transactions.")
    except Exception as e:
        st.warning("DEX data unavailable: "+type(e).__name__)
