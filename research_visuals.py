import streamlit as st
import numpy as np
import plotly.graph_objects as go
from scipy.special import ndtr

def style():
    st.markdown("""<style>
    .block-container {padding-top:2rem; padding-bottom:2rem; max-width:1600px;}
    [data-testid="stMetric"] {background:#141E2C; border:1px solid #26364A; border-radius:6px; padding:14px;}
    [data-testid="stMetricValue"] {font-variant-numeric:tabular-nums; font-size:1.65rem;}
    h1,h2,h3 {letter-spacing:-0.035em;}
    [data-testid="stSidebar"] {border-right:1px solid #26364A;}
    </style>""",unsafe_allow_html=True)

def surface(x,y,z,labels):
    fig=go.Figure(go.Surface(x=x,y=y,z=z,colorscale="Viridis",colorbar=dict(title=labels[2]),hovertemplate="X: %{x:.3f}<br>Y: %{y:.3f}<br>Z: %{z:.3f}<extra></extra>"))
    fig.update_layout(template="plotly_dark",paper_bgcolor="#0B111B",height=490,margin=dict(l=0,r=0,t=20,b=0),scene=dict(xaxis_title=labels[0],yaxis_title=labels[1],zaxis_title=labels[2]))
    st.plotly_chart(fig,use_container_width=True)

def cost_surface():
    st.subheader("Execution cost sensitivity")
    st.caption("Scenario model, not live quotes. Gross spread versus combined fees and slippage, in basis points of matched notional.")
    x=np.linspace(0,150,41); y=np.linspace(0,150,41)
    X,Y=np.meshgrid(x,y)
    surface(x,y,X-Y,("Gross spread (bps)","Total costs (bps)","Net edge (bps)"))

def option_surface(s,k,rate,div):
    st.subheader("European call pricing surface")
    vol=st.slider("Assumed annual volatility (%)",5,100,25)/100
    strikes=np.linspace(k*.6,k*1.4,50); maturity=np.linspace(1/365,2,50)
    K,T=np.meshgrid(strikes,maturity)
    d1=(np.log(s/K)+(rate/100-div/100+vol**2/2)*T)/(vol*np.sqrt(T))
    d2=d1-vol*np.sqrt(T)
    values=s*np.exp(-div/100*T)*ndtr(d1)-K*np.exp(-rate/100*T)*ndtr(d2)
    surface(strikes,maturity,values,("Strike","Maturity (years)","Call value"))
    st.caption("Black–Scholes theoretical prices under constant volatility; not observed market prices or an implied volatility surface.")

def sensitivity(p,window,refit,cost,exit_z):
    from engine import backtest,metrics
    st.subheader("Strategy parameter sensitivity")
    st.caption("Historical in-sample research only. Not independent validation. Each cell runs the walk-forward engine with a different entry threshold and transaction cost.")
    @st.cache_data(show_spinner=False)
    def grid(p,window,refit,exit_z):
        entries=np.linspace(max(1.,exit_z+.25),3.5,6)
        costs=np.linspace(0,50,6)
        z=np.full((len(costs),len(entries)),np.nan)
        for j,c in enumerate(costs):
            for i,e in enumerate(entries):
                r=backtest(p,window=window,entry=e,exit_z=exit_z,cost_bps=c,refit=refit)
                v=metrics(r)["annualised_sharpe_zero_rf"]
                if v is not None: z[j,i]=v
        return entries,costs,z
    if st.button("Calculate sensitivity surface"):
        with st.spinner("Running 36 backtests..."):
            st.session_state["surface_result"]=grid(p,window,refit,exit_z)
    if "surface_result" in st.session_state:
        x,y,z=st.session_state["surface_result"]
        if np.isfinite(z).any(): surface(x,y,z,("Entry z-score","Cost (bps)","Annualised Sharpe"))
        else: st.info("No measurable Sharpe ratios in this parameter grid.")
        st.caption("Surface reflects the last calculation; recalculate after changing data or parameters.")
