# Arbitrage Engine

A Python research engine for statistical arbitrage using cointegration, mean reversion and walk-forward backtesting of US equities and ETFs. Interactive dashboard built with Streamlit and Plotly.

## Mathematical model

Estimate the log-price relationship by ordinary least squares:

$$
\log P_{A,t}=\alpha+\beta\log P_{B,t}+\varepsilon_t
$$

The residual spread is standardised using rolling training-window statistics:

$$
s_t=\log P_{A,t}-\alpha-\beta\log P_{B,t},
\qquad z_t=\frac{s_t-\mu_s}{\sigma_s}
$$

Cointegration is assessed using the Engle–Granger test. Mean reversion is approximated by an AR(1) process:

$$
s_t=c+\phi s_{t-1}+\eta_t,
\qquad t_{1/2}=-\frac{\ln 2}{\ln\phi},\quad 0<\phi<1
$$

## Strategy

Enter long spread at $z_t\leq -z_{\mathrm{entry}}$ or short spread at $z_t\geq z_{\mathrm{entry}}$. Exit near the mean or on a mean crossing. Entries require cointegration significance ($p<0.05$), positive hedge ratio and estimated half-life no greater than half the training window.

$$
\mathbf w_t=\frac{q_t}{1+|\beta|}(1,-\beta),
\qquad q_t\in\{-1,0,1\}
$$

Parameters are fitted on trailing observations only. Signals execute at the following close; positions are reset at refits before evaluating new signals.

$$
r_t^{\mathrm{net}}=\mathbf w_{t-1}^{\top}\mathbf r_t-c_{\mathrm{trade}}\tau_t
$$

Here $\tau_t$ is traded notional relative to portfolio value. Performance is assessed using cumulative returns, annualised Sharpe and Sortino ratios, and maximum drawdown.

## Run

```bash
pip install -r requirements.txt
python -m streamlit run app.py
```

Market data: Yahoo Finance, adjusted daily closes. Not a streaming feed.

Research prototype only. Borrow fees, financing, market impact and terminal liquidation are not modelled. Synthetic demonstrations are not evidence of market profitability.

## Pure arbitrage paper worker

Run `python paper_engine.py --db paper.sqlite3` alongside Streamlit on the same persistent host. Public BTC/USD order books from Coinbase and Kraken; assumed taker fees 60/40 bps, 500 ms additional latency, $1,000 maximum buy notional. Configurable via `--help`. SQLite stores inventory, simulated fills and marked equity. Use one worker per database. No actual orders. Paired fills assume both legs can execute; partial-leg risk, exchange-side snapshot age, queue position, rebalancing and market impact beyond displayed depth are not modelled. Streamlit Community Cloud does not provide an always-on worker or shared database with an external host. Keep database files outside Git.
