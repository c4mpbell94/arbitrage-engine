import json, threading, time, math, re
from collections import deque
import websocket
import streamlit as st
import pandas as pd
import numpy as np

class Feed:
    def __init__(self):
        self.lock=threading.Lock()
        self.stop=threading.Event()
        self.quotes={}
        self.status="Connecting"
        self.last_view=time.monotonic()
        self.ws=None
        self.thread=None

    def start(self,key,secret,symbols,feed):
        self.thread=threading.Thread(target=self.run,args=(key,secret,symbols,feed),daemon=True)
        self.thread.start()

    def run(self,key,secret,symbols,feed):
        delay=1
        while not self.stop.is_set() and time.monotonic()-self.last_view<60:
            try:
                self.status="Connecting"
                self.ws=websocket.create_connection("wss://stream.data.alpaca.markets/v2/"+feed,timeout=5)
                self.ws.send(json.dumps({"action":"auth","key":key,"secret":secret}))
                with self.lock: self.quotes.clear()
                while not self.stop.is_set() and time.monotonic()-self.last_view<60:
                    try: raw=self.ws.recv()
                    except websocket.WebSocketTimeoutException: continue
                    if not raw: raise ConnectionError()
                    for m in json.loads(raw):
                        if m.get("T")=="error":
                            self.status="Alpaca error "+str(m.get("code",""))
                            raise ConnectionError()
                        if m.get("T")=="success" and m.get("msg")=="authenticated":
                            self.ws.send(json.dumps({"action":"subscribe","quotes":symbols}))
                        if m.get("T")=="subscription":
                            self.status="Subscribed"; delay=1
                        if m.get("T")=="q" and m.get("S") in symbols:
                            bid=float(m["bp"]); ask=float(m["ap"])
                            if math.isfinite(bid) and math.isfinite(ask) and 0<bid<=ask:
                                with self.lock: self.quotes[m["S"]]=(bid,ask,m["t"])
            except Exception:
                if not self.status.startswith("Alpaca error"): self.status="Disconnected; retrying"
            finally:
                if self.ws:
                    try: self.ws.close()
                    except Exception: pass
            self.stop.wait(delay)
            delay=min(delay*2,30)
        self.status="Stopped"

    def close(self):
        self.stop.set()
        if self.ws:
            try: self.ws.close()
            except Exception: pass

@st.cache_resource
def manager():
    return {"lock":threading.Lock(),"feed":None,"owner":None}

def render_stream(key,secret):
    st.subheader("Streaming pair monitor")
    a,b,c=st.columns(3)
    x=a.text_input("Asset A","KO").strip().upper()
    y=b.text_input("Asset B","PEP").strip().upper()
    feed=c.selectbox("Data feed",["iex","sip"])
    st.caption("IEX is single-venue data; SIP requires entitlement. Stream is read-only.")
    owner=st.session_state.setdefault("stream_owner",__import__("uuid").uuid4().hex)
    m=manager()
    a,b=st.columns(2)
    if a.button("Start / change stream"):
        if x==y or not all(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}",v) for v in (x,y)):
            st.error("Enter two distinct valid US symbols.")
        else:
            with m["lock"]:
                old=m["feed"]
                if old and old.thread.is_alive() and m["owner"]!=owner:
                    st.warning("Another session owns the active stream.")
                else:
                    if old:
                        old.close()
                        old.thread.join(timeout=6)
                    if old and old.thread.is_alive():
                        st.warning("Previous connection still closing. Retry shortly.")
                    else:
                        f=Feed(); m.update(feed=f,owner=owner)
                        st.session_state["stream_pair"]=(x,y,feed)
                        st.session_state["stream_history"]=deque(maxlen=1800)
                        f.start(key,secret,[x,y],feed)
    if b.button("Stop stream"):
        with m["lock"]:
            if m["owner"]==owner and m["feed"]: m["feed"].close()
    @st.fragment(run_every=1)
    def view():
        if m["owner"]!=owner or not m["feed"]:
            st.info("Start a stream to receive quotes.")
            return
        f=m["feed"]; f.last_view=time.monotonic()
        x,y,source=st.session_state["stream_pair"]
        st.caption(f"{x} / {y} · {source.upper()} · {f.status}")
        with f.lock: quotes=dict(f.quotes)
        rows=[]; mids={}; stamps={}
        for symbol in (x,y):
            if symbol not in quotes: continue
            bid,ask,t=quotes[symbol]; stamp=pd.Timestamp(t)
            age=(pd.Timestamp.now(tz="UTC")-stamp).total_seconds()
            mids[symbol]=(bid+ask)/2; stamps[symbol]=stamp
            rows.append({"Symbol":symbol,"Bid":bid,"Ask":ask,"Mid":mids[symbol],"Quote age (s)":round(age,2),"Quote UTC":t})
        if rows: st.dataframe(pd.DataFrame(rows),hide_index=True)
        if len(rows)!=2 or f.status!="Subscribed" or any(not 0<=r["Quote age (s)"]<=15 for r in rows) or abs((stamps[x]-stamps[y]).total_seconds())>5:
            st.warning("Waiting for fresh, aligned quotes. Market may be closed.")
            return
        h=st.session_state["stream_history"]
        stamp=max(stamps.values())
        if not h or stamp>h[-1][0]: h.append((stamp,mids[x],mids[y]))
        df=pd.DataFrame(list(h),columns=["UTC",x,y]).set_index("UTC")
        st.line_chart(df/df.iloc[0]*100)
        ratio=np.log(df[x]/df[y])
        st.line_chart(ratio.rename("Log price ratio"))
        st.caption("Session-only sampled midquotes, refreshed once per second. Log ratio is descriptive, not a fitted cointegration signal.")
    view()
