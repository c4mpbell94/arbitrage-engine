"""Public market data only. No real orders or private exchange endpoints."""
import argparse, concurrent.futures, json, math, sqlite3, time, urllib.request
from datetime import datetime, timezone

def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"ArbitrageEngine/0.7"}),timeout=5) as r:
        return json.load(r)

def book(venue):
    start=time.monotonic()
    if venue=="Coinbase":
        d=fetch("https://api.exchange.coinbase.com/products/BTC-USD/book?level=2")
    else:
        d=fetch("https://api.kraken.com/0/public/Depth?pair=XBTUSD&count=50")
        if d["error"]: raise ValueError("Kraken error")
        d=next(iter(d["result"].values()))
    out={}
    for side in ("bids","asks"):
        levels=[(float(x[0]),float(x[1])) for x in d[side]]
        if not levels or any(not math.isfinite(p) or not math.isfinite(q) or p<=0 or q<=0 for p,q in levels): raise ValueError("Invalid book")
        out[side]=sorted(levels,reverse=side=="bids")
    if out["bids"][0][0]>=out["asks"][0][0]: raise ValueError("Crossed book")
    if time.monotonic()-start>3: raise ValueError("Slow snapshot")
    out["received"]=time.monotonic()
    return out

def snapshots():
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(book,"Coinbase"); b=pool.submit(book,"Kraken")
        d={"Coinbase":a.result(),"Kraken":b.result()}
    stamps=[x["received"] for x in d.values()]
    if max(stamps)-min(stamps)>1 or time.monotonic()-min(stamps)>2: raise ValueError("Snapshot skew or age")
    return d

def fill(levels,qty):
    remaining=qty; total=0.
    for p,q in levels:
        take=min(q,remaining); total+=take*p; remaining-=take
        if remaining<=1e-10: return total
    return None

def db_open(path):
    db=sqlite3.connect(path,timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS balances(venue TEXT PRIMARY KEY, usd REAL, btc REAL);
    CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, utc TEXT, buy TEXT, sell TEXT, qty REAL, buy_cost REAL, sell_proceeds REAL, fees REAL, net REAL, latency_ms REAL);
    CREATE TABLE IF NOT EXISTS equity(utc TEXT, equity REAL, cumulative_edge REAL);
    """)
    return db

def now(): return datetime.now(timezone.utc).isoformat()

def evaluate(books,balances,fees,max_usd,min_edge):
    candidates=[]
    for buy,sell in (("Coinbase","Kraken"),("Kraken","Coinbase")):
        ask=books[buy]["asks"][0][0]
        qty=min(max_usd/ask,balances[buy][0]/(ask*(1+fees[buy])),balances[sell][1])
        if qty<=1e-8: continue
        cost=fill(books[buy]["asks"],qty); proceeds=fill(books[sell]["bids"],qty)
        if cost is None or proceeds is None or cost>max_usd or cost*(1+fees[buy])>balances[buy][0]: continue
        fee=cost*fees[buy]+proceeds*fees[sell]
        net=proceeds-cost-fee
        if net>=min_edge: candidates.append((net,buy,sell,qty,cost,proceeds,fee))
    return max(candidates,default=None)

def tick(db,fees,max_usd,min_edge,latency):
    books=snapshots()
    mids={v:(b["bids"][0][0]+b["asks"][0][0])/2 for v,b in books.items()}
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM balances LIMIT 1").fetchone():
            db.executemany("INSERT INTO balances VALUES(?,?,?)",[(v,25000,25000/mids[v]) for v in books])
        balances={v:(u,b) for v,u,b in db.execute("SELECT venue,usd,btc FROM balances")}
        signal=evaluate(books,balances,fees,max_usd,min_edge)
        if signal:
            _,buy,sell,qty,*_=signal
            started=time.monotonic(); time.sleep(latency)
            fresh=snapshots()
            cost=fill(fresh[buy]["asks"],qty); proceeds=fill(fresh[sell]["bids"],qty)
            if cost is not None and proceeds is not None:
                bf=cost*fees[buy]; sf=proceeds*fees[sell]
                # Conservative paired-fill simulation; cancel both if inventory or depth insufficient.
                if cost<=max_usd and cost+bf<=balances[buy][0] and qty<=balances[sell][1]:
                    net=proceeds-cost-bf-sf
                    db.execute("UPDATE balances SET usd=usd-?,btc=btc+? WHERE venue=?",(cost+bf,qty,buy))
                    db.execute("UPDATE balances SET usd=usd+?,btc=btc-? WHERE venue=?",(proceeds-sf,qty,sell))
                    db.execute("INSERT INTO trades(utc,buy,sell,qty,buy_cost,sell_proceeds,fees,net,latency_ms) VALUES(?,?,?,?,?,?,?,?,?)",(now(),buy,sell,qty,cost,proceeds,bf+sf,net,(time.monotonic()-started)*1000))
                    books=fresh
        mids={v:(b["bids"][0][0]+b["asks"][0][0])/2 for v,b in books.items()}
        equity=sum(u+b*mids[v] for v,u,b in db.execute("SELECT venue,usd,btc FROM balances"))
        edge=db.execute("SELECT COALESCE(SUM(net),0) FROM trades").fetchone()[0]
        db.execute("INSERT INTO equity VALUES(?,?,?)",(now(),equity,edge))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--db",default="paper.sqlite3")
    p.add_argument("--coinbase-bps",type=float,default=60)
    p.add_argument("--kraken-bps",type=float,default=40)
    p.add_argument("--max-usd",type=float,default=1000)
    p.add_argument("--min-edge",type=float,default=1)
    p.add_argument("--latency-ms",type=float,default=500)
    p.add_argument("--interval",type=float,default=5)
    a=p.parse_args()
    if not all(math.isfinite(v) for v in (a.coinbase_bps,a.kraken_bps,a.max_usd,a.min_edge,a.latency_ms,a.interval)) or min(a.coinbase_bps,a.kraken_bps,a.min_edge,a.latency_ms)<0 or a.max_usd<=0 or a.interval<2: p.error("Invalid parameters")
    db=db_open(a.db)
    while True:
        try: tick(db,{"Coinbase":a.coinbase_bps/10000,"Kraken":a.kraken_bps/10000},a.max_usd,a.min_edge,a.latency_ms/1000)
        except Exception as e: print(now(),type(e).__name__,str(e),flush=True)
        time.sleep(a.interval)

if __name__=="__main__": main()
