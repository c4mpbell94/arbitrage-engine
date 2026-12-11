import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from engine import backtest, synthetic, metrics
from market_data import fetch_pair
from live_monitor import render
from arbitrage_workspaces import pure, derivatives
from research_visuals import style, sensitivity
st.set_page_config(page_title='Arbitrage Engine',layout='wide')
style()
st.title('ARBITRAGE ENGINE')
st.caption('v0.7 / Quantitative research terminal')
workspace=st.sidebar.radio('Strategy workspace',['Pure arbitrage','Statistical arbitrage','Derivatives arbitrage'],index=1)
if workspace=='Pure arbitrage':
    pure()
    st.stop()
if workspace=='Derivatives arbitrage':
    derivatives()
    st.stop()
page=st.sidebar.radio('Statistical workspace',['Backtesting','Live monitor'])
if page=='Live monitor':
    render()
    st.stop()
with st.sidebar:
    st.header('Research parameters')
    mode=st.radio('Data source',['Yahoo Finance','CSV upload','Synthetic demo'])
    ticker_a=st.text_input('Asset A','KO')
    ticker_b=st.text_input('Asset B','PEP')
    years=st.selectbox('Years of history',[2,3,5,10],index=2)
    refresh=st.button('Refresh market data')
    file=st.file_uploader('Historical prices CSV (date, asset A, asset B)',type='csv')
    window=st.slider('Training window (observations)',60,504,252)
    entry=st.slider('Entry z-score',0.5,4.,2.,.25)
    exit_z=st.slider('Exit z-score',0.,entry-.25,min(.25,entry-.25),.25,key=f'exit_{entry}')
    cost=st.slider('Transaction cost (bps)',0.,50.,10.)
    refit=st.slider('Refit interval',1,63,21)
    run=st.button('Run backtest',type='primary')
@st.cache_data
def calculate(p,w,e,x,c,f):
    return backtest(p,window=w,entry=e,exit_z=x,cost_bps=c,refit=f)
@st.cache_data(ttl=900)
def market(a,b,y):
    return fetch_pair(a,b,y)
try:
    if refresh: market.clear()
    if run or refresh or 'result' not in st.session_state:
        if mode=='Yahoo Finance':
            p,fetched=market(ticker_a,ticker_b,years)
            source=f'Yahoo Finance adjusted daily closes | fetched {fetched}'
        elif mode=='CSV upload':
            if not file: st.info('Upload a CSV and run the backtest.'); st.stop()
            p=pd.read_csv(file,index_col=0,parse_dates=True); source='Uploaded CSV'
        else:
            p=synthetic(); source='Synthetic demo'
        p=p.astype(float).dropna().sort_index()
        r=calculate(p,window,entry,exit_z,cost,refit)
        st.session_state.result=(p,r,entry,exit_z,source)
        st.session_state.research_params=(window,refit,cost,exit_z)
        st.session_state.pop('surface_result',None)
    p,r,e,x,source=st.session_state.result
    if source=='Synthetic demo': st.warning('Synthetic demo — not market evidence.')
    st.caption(f'{p.columns[0]} / {p.columns[1]} | Latest observation: {p.index[-1]} | {len(p)} aligned observations')
    if source.startswith('Yahoo'): st.info('Daily adjusted closes, not a streaming quote feed. Current US calendar day excluded to avoid incomplete bars.')
except Exception as exc:
    st.error(str(exc)); st.stop()
st.caption(f'Displayed run: {source}. Press Run backtest to apply changes. Refresh market data forces a new download.')
m=metrics(r)
for col,label,val in zip(st.columns(4),['Total return','Sharpe (zero RF)','Max drawdown','Sortino'],[f"{m['total_return']:.2%}",str(round(m['annualised_sharpe_zero_rf'],2)) if m['annualised_sharpe_zero_rf'] is not None else 'N/A',f"{m['max_drawdown']:.2%}",str(round(m['annualised_sortino_zero_target'],2)) if m['annualised_sortino_zero_target'] is not None else 'N/A']): col.metric(label,val)
a,b,c,d=st.tabs(['Performance','Signals & prices','Model diagnostics','3D research'])
with a:
    st.subheader('Net equity curve'); st.plotly_chart(go.Figure(go.Scatter(x=r.index,y=r.equity,mode='lines',name='Equity')).update_layout(yaxis_title='Growth of $1'),use_container_width=True)
    if not r.turnover.gt(1e-10).any(): st.warning('No executed trades. Inspect cointegration p-values, half-life, hedge ratio and entry thresholds in Model diagnostics.')
    st.subheader('Drawdown'); st.plotly_chart(go.Figure(go.Scatter(x=r.index,y=r.equity/r.equity.cummax().clip(lower=1)-1,fill='tozeroy')).update_layout(yaxis_tickformat='.1%'),use_container_width=True)
    st.caption('Costs include turnover-based transaction fees; financing, borrow and market impact are not modelled.')
with b:
    st.subheader('Normalised asset prices'); st.line_chart(p/p.iloc[0]*100)
    fig=go.Figure(go.Scatter(x=r.index,y=r.z,name='Spread z-score'))
    for level in [-e,e,-x,x]: fig.add_hline(y=level,line_dash='dash')
    changes=r.signal.ne(r.signal.shift()) & r.signal.ne(0)
    for sign,label in [(1,'Long signal'),(-1,'Short signal')]:
        s=r[changes & r.signal.eq(sign)]; fig.add_scatter(x=s.index,y=s.z,mode='markers',name=label)
    st.plotly_chart(fig,use_container_width=True)
    st.caption('Markers are signals, not fills. Engine executes at the following close.')
    st.line_chart(r.signal)
with c:
    for field in ['beta','pvalue','half_life','turnover','cost']:
        st.subheader(field.replace('_',' ').title()); st.line_chart(r[field])
    st.dataframe(r.tail(100)); st.download_button('Export backtest CSV',r.to_csv(),'backtest.csv','text/csv')

with d:
    sensitivity(p,*st.session_state.get('research_params',(window,refit,cost,exit_z)))
