import json, urllib.request, statistics, math
import streamlit as st
RPC={"Ethereum":"https://ethereum-rpc.publicnode.com","Arbitrum":"https://arbitrum-one-rpc.publicnode.com","Base":"https://base-rpc.publicnode.com","Optimism":"https://optimism-rpc.publicnode.com","Polygon":"https://polygon-bor-rpc.publicnode.com","Avalanche":"https://avalanche-c-chain-rpc.publicnode.com","Solana":"https://api.mainnet-beta.solana.com"}
COIN={"Ethereum":"ethereum","Arbitrum":"ethereum","Base":"ethereum","Optimism":"ethereum","Polygon":"polygon-ecosystem-token","Avalanche":"avalanche","Solana":"solana"}
def rpc(chain,method,params):
    req=urllib.request.Request(RPC[chain],data=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode(),headers={"Content-Type":"application/json","User-Agent":"ArbitrageEngine"})
    with urllib.request.urlopen(req,timeout=8) as r: return json.load(r)["result"]
@st.cache_data(ttl=30,show_spinner=False)
def rate(chain):
    if chain=="Solana":
        fees=sorted(int(x["prioritizationFee"]) for x in rpc(chain,"getRecentPrioritizationFees",[]))
        if not fees: raise ValueError("No priority data")
        return fees[int(.9*(len(fees)-1))],"micro-lamports/CU"
    return int(rpc(chain,"eth_gasPrice",[]),16)/1e9,"gwei"
@st.cache_data(ttl=60,show_spinner=False)
def native_usd(chain):
    key="coingecko:"+COIN[chain]
    with urllib.request.urlopen("https://coins.llama.fi/prices/current/"+key,timeout=8) as r: d=json.load(r)["coins"][key]
    import time
    p=float(d["price"])
    if not math.isfinite(p) or p<=0 or abs(time.time()-d["timestamp"])>600: raise ValueError("Stale native price")
    return p
def estimate(chain,units,l1_usd):
    r,u=rate(chain)
    native=(10000+r*units/1e6)/1e9 if chain=="Solana" else r*units/1e9
    return native*native_usd(chain)+l1_usd,r,u
