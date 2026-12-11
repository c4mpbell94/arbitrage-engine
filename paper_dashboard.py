import os
import sqlite3
from pathlib import Path
import pandas as pd
import streamlit as st

def render_paper():
    st.subheader("Paper execution portfolio")
    st.caption("Read-only view of the separate paper worker. No real orders.")
    path=Path(os.environ.get("PAPER_DB","paper.sqlite3")).resolve()
    @st.fragment(run_every=15)
    def view():
        if not path.is_file():
            st.info("Worker database not available on this host. Start python paper_engine.py on the same persistent host as the dashboard.")
            return
        try:
            with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5) as db:
                balances=pd.read_sql_query("SELECT * FROM balances",db)
                equity=pd.read_sql_query("SELECT * FROM (SELECT * FROM equity ORDER BY rowid DESC LIMIT 2000) ORDER BY utc",db)
                trades=pd.read_sql_query("SELECT * FROM trades ORDER BY id DESC LIMIT 100",db)
                count=db.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
            if equity.empty:
                st.info("Waiting for first valid order books.")
                return
            last=equity.iloc[-1]
            age=(pd.Timestamp.now(tz="UTC")-pd.Timestamp(last.utc)).total_seconds()
            for col,label,value in zip(st.columns(3),["Marked equity (USD)","Cumulative execution edge (USD)","Paired fills"],[f"{last.equity:,.2f}",f"{last.cumulative_edge:,.2f}",str(count)]): col.metric(label,value)
            st.caption(f"Last recorded tick: {last.utc} | {age:.0f}s ago")
            if age>30: st.warning("Worker data is stale.")
            st.dataframe(balances,hide_index=True)
            equity["utc"]=pd.to_datetime(equity.utc,format="mixed",utc=True)
            st.line_chart(equity.set_index("utc")[["equity"]])
            st.line_chart(equity.set_index("utc")[["cumulative_edge"]])
            st.dataframe(trades,hide_index=True)
        except Exception as e:
            st.error("Paper database unavailable: "+type(e).__name__)
    view()
