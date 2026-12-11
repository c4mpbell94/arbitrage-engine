import argparse
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import coint

def backtest(prices, window=252, entry=2., exit_z=.25, cost_bps=10., refit=21):
    p = prices.astype(float).dropna().sort_index()
    if p.shape[1]!=2 or not p.index.is_unique or (p<=0).any().any() or len(p)<=window or window<30 or refit<1 or not 0<=exit_z<entry or cost_bps<0:
        raise ValueError('Require two positive price series, unique dates, sufficient history and valid parameters')
    log=np.log(p); returns=p.pct_change().fillna(0).to_numpy(); weights=np.zeros(2); target=np.zeros(2); state=0; rows=[]
    for t in range(window,len(p)):
        gross=float(weights@returns[t]); drift=weights*(1+returns[t])/(1+gross) if 1+gross>0 else weights
        turnover=float(np.abs(target-drift).sum()); fee=turnover*cost_bps/10000; weights=target.copy()
        if (t-window)%refit==0:
            state=0
            train=log.iloc[t-window:t].to_numpy(); y,x=train.T
            beta,alpha=np.polyfit(x,y,1); residual=y-alpha-beta*x
            mu=residual.mean(); sd=residual.std(ddof=1); pv=float(coint(y,x)[1]); phi=np.polyfit(residual[:-1],residual[1:],1)[0]
            half=-np.log(2)/np.log(phi) if 0<phi<1 else np.nan
        z=(log.iloc[t,0]-alpha-beta*log.iloc[t,1]-mu)/sd if sd>1e-12 else np.nan
        eligible=pv<.05 and np.isfinite(half) and half<=window/2 and beta>0 and np.isfinite(z)
        if not eligible: state=0
        elif state and (abs(z)<=exit_z or state*z>=0): state=0
        elif state==0 and abs(z)>=entry: state=-int(np.sign(z))
        target=state*np.array([1.,-beta])/(1+abs(beta))
        rows.append(dict(date=p.index[t],z=z,beta=beta,pvalue=pv,half_life=half,signal=state,gross_return=gross,turnover=turnover,cost=fee,net_return=gross-fee))
    out=pd.DataFrame(rows).set_index('date'); out['equity']=(1+out.net_return).cumprod(); return out

def metrics(r):
    x=r.net_return; e=r.equity; vol=x.std(ddof=1); peak=e.cummax().clip(lower=1); downside=np.sqrt(np.mean(np.minimum(x,0)**2))
    return {'total_return':float(e.iloc[-1]-1),'annualised_sharpe_zero_rf':float(np.sqrt(252)*x.mean()/vol) if vol>0 else None,'annualised_sortino_zero_target':float(np.sqrt(252)*x.mean()/downside) if downside>0 else None,'max_drawdown':float((e/peak-1).min()),'total_turnover':float(r.turnover.sum())}

def synthetic(n=1500,seed=42):
    rng=np.random.default_rng(seed); x=4.5+np.cumsum(rng.normal(0,.012,n)); s=np.zeros(n)
    for i in range(1,n): s[i]=.88*s[i-1]+rng.normal(0,.012)
    return pd.DataFrame({'A':np.exp(.2+1.05*x+s),'B':np.exp(x)},index=pd.bdate_range('2020-01-01',periods=n))

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--csv'); parser.add_argument('--output',default='results.csv'); parser.add_argument('--cost-bps',type=float,default=10); args=parser.parse_args()
    p=pd.read_csv(args.csv,index_col=0,parse_dates=True) if args.csv else synthetic()
    print('USER-SUPPLIED DATA' if args.csv else 'SYNTHETIC DEMO — NOT MARKET EVIDENCE')
    r=backtest(p,cost_bps=args.cost_bps); r.to_csv(args.output); print(metrics(r))
