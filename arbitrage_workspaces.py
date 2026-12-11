from opportunity_log import render_log
import streamlit as st
import math
from paper_dashboard import render_paper
from research_visuals import cost_surface, option_surface
from opportunity_monitor import render
from dex_monitor import render_dex

def pure():
    st.header("Pure arbitrage")
    page=st.radio("Workspace view",["Opportunity scanner","DEX discovery","Opportunity log","Paper portfolio (BTC/USD)","Cost research"],horizontal=True)
    if page=="Opportunity scanner":
        render()
    elif page=="DEX discovery":
        render_dex()
    elif page=="Opportunity log":
        render_log()
    elif page=="Paper portfolio (BTC/USD)":
        st.caption("Separate persistent BTC/USD worker; scanner selections do not change its configuration.")
        render_paper()
    else:
        cost_surface()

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
