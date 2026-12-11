from edge_display import usd_rate, usd_label, heatmap, table_routes
import os, sqlite3, json, math, hashlib
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
import plotly.express as px

def connect():
    db=sqlite3.connect(os.environ.get("OPPORTUNITY_DB","opportunities.sqlite3"),timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, utc TEXT, source TEXT, chain TEXT, pair TEXT, buy TEXT, sell TEXT, currency TEXT, notional REAL, net REAL, bps REAL, details TEXT)")
    return db

def record(source,chain,pair,currency,budget,routes):
    now=datetime.now(timezone.utc)
    stamp=now.isoformat()
    bucket=int(now.timestamp())//10
    entries=[]
    for r in routes:
        net=float(r["net"]); bps=float(r["return_bps"])
        if not math.isfinite(net) or not math.isfinite(bps) or net<=0: continue
        details=json.dumps(r,default=str,sort_keys=True)
        ident=hashlib.sha256(json.dumps([bucket,source,chain,pair,currency,budget,details]).encode()).hexdigest()
        entries.append((ident,stamp,source,chain,pair,r["buy"],r["sell"],currency,budget,net,bps,details))
    if entries:
        db=connect()
        try:
            with db: db.executemany("INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",entries)
        finally: db.close()
        st.toast(f"{len(entries)} positive estimated routes observed · {source}")
        
def safe_record(*args):
    try: record(*args)
    except Exception as e: st.warning("Opportunity logging unavailable: "+type(e).__name__)

def render_log():
    st.header("Opportunity log")
    st.caption("Positive estimated observations, not executed trades. UTC detection time; repeated observations may represent the same opportunity. Scanners must be running to collect data.")
    @st.fragment(run_every=10)
    def view():
        try:
            db=connect()
            try: df=pd.read_sql_query("SELECT * FROM observations ORDER BY utc DESC LIMIT 10000",db)
            finally: db.close()
        except Exception as e:
            st.warning("Log unavailable: "+type(e).__name__); return
        if df.empty:
            st.info("No positive opportunities recorded yet. Leave a scanner open with automatic refresh enabled.")
            return
        source=st.multiselect("Source",list(df.source.unique()),default=list(df.source.unique()),key="log_source")
        df=df[df.source.isin(source)].copy()
        if df.empty: return
        df["utc"]=pd.to_datetime(df.utc,utc=True)
        df["Net %"]=df.bps/100
        def historical_usd(row):
            if row.currency=="USD": return row.net
            return json.loads(row.details).get("net_usd")
        df["Net USD"]=df.apply(historical_usd,axis=1)
        a,b,c=st.columns(3)
        a.metric("Logged observations",len(df))
        b.metric("Best estimated edge",f"{df['Net %'].max():.4f}%")
        c.metric("Latest detection (UTC)",df.utc.max().strftime("%H:%M:%S"))
        fig=px.scatter(df,x="utc",y="Net %",color="source",hover_data=["chain","pair","buy","sell","net","currency","Net USD"],labels={"utc":"Detection time (UTC)","Net %":"Estimated net edge (%)"})
        st.plotly_chart(fig,use_container_width=True)
        st.dataframe(df.drop(columns=["id","details","bps"]),hide_index=True)
        st.download_button("Export observations CSV",df.to_csv(index=False),"opportunities.csv","text/csv")
        st.caption("Latest 10,000 observations. SQLite survives page changes but cloud storage may reset on redeploy. No external notifications or background scanner.")
    view()
