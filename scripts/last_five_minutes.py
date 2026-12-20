"""Who makes money in the last five minutes? TRAINING period only.

  .venv/bin/python scripts/last_five_minutes.py

Needs the trades saved by pull_trade_sample.py. "Taker" is the side that bought at the asking price.
"""
import json,warnings;warnings.filterwarnings("ignore")
import polars as pl, math
from datetime import datetime
from pull_data import RAW
import explore as e
w,_=e.load();W={r["ticker"]:r for r in w.to_dicts()}
def pk(d,*k):
    for x in k:
        if d.get(x) is not None: return d[x]
rows=[];seen=set()
for line in (RAW/"kalshi/trades_last5_sample.jsonl").open("rb"):
    r=json.loads(line);q=W[r["ticker"]]
    for x in r["trades"]:
        if x["trade_id"] in seen: continue
        seen.add(x["trade_id"])
        side=pk(x,"taker_outcome_side","taker_side");yp=float(pk(x,"yes_price_dollars","yes_price"));n=float(pk(x,"count_fp","count"))
        left=q["close_ts"]-datetime.fromisoformat(x["created_time"].replace("Z","+00:00")).timestamp()
        p=yp if side=="yes" else 1-yp;win=(side=="yes")==q["yes"]
        rows.append((r["ticker"],q["day"],q["month"],left,side,p,n,float(win),bool(x.get("is_block_trade"))))
d=pl.DataFrame(rows,schema=["ticker","day","month","left","side","p","n","win","block"],orient="row").filter(pl.col("left").is_between(0,300))
print("windows",d["ticker"].n_unique(),"trades",d.height,"contracts M",d["n"].sum()/1e6,"block",d["block"].sum(),"side",d.group_by("side").agg(pl.col("n").sum()).rows())
d=d.with_columns((100*(pl.col("win")-pl.col("p"))).alias("gross"),(7*pl.col("p")*(1-pl.col("p"))).alias("fee"))
def R(x,net=True):
    v=(x["gross"]-x["fee"]) if net else x["gross"]
    x=x.with_columns(v.alias("v"));N=x["n"].sum()
    if not N: return "none"
    mu=(x["v"]*x["n"]).sum()/N
    by=x.group_by("day").agg((pl.col("n")*(pl.col("v")-mu)).sum().alias("s"));g=by.height
    return f"{mu:+.2f}+/-{1.96*math.sqrt((by['s']**2).sum()*g/max(1,g-1))/N:.2f} ({x.height} trades, {N/1e6:.2f}M)"
print("ALL taker net",R(d),"| gross (maker P&L = minus this)",R(d,False))
T=d["n"].sum()
print("by seconds left: share of contracts, share at extreme price <=2c or >=98c, taker net, gross")
for a,b in((240,300),(180,240),(120,180),(60,120),(30,60),(10,30),(0,10)):
    x=d.filter((pl.col("left")>=a)&(pl.col("left")<b));ex=x.filter((pl.col("p")<=.02)|(pl.col("p")>=.98))["n"].sum()/x["n"].sum()
    print(f" {a}-{b}: vol {x['n'].sum()/T:.2%} per s {x['n'].sum()/T/(b-a):.3%} extreme {ex:.1%} net {R(x)} gross {R(x,False)}")
print("by price paid")
for a,b in((0,.02),(.02,.05),(.05,.2),(.2,.4),(.4,.6),(.6,.8),(.8,.95),(.95,.98),(.98,1.001)):
    x=d.filter((pl.col("p")>=a)&(pl.col("p")<b));print(f" {a}-{b}: vol {x['n'].sum()/T:.1%} net {R(x)} gross {R(x,False)} | months gross",[R(x.filter(pl.col('month')==k),False).split(" ")[0] for k in("2026-08","2026-09","2026-10")])
print("by trade size")
for a,b in((0,10),(10,100),(100,1000),(1000,1e12)):
    x=d.filter((pl.col("n")>=a)&(pl.col("n")<b));print(f" {a}-{b}: vol {x['n'].sum()/T:.1%} net {R(x)} gross {R(x,False)}")
dollars=(d["p"]*d["n"]).sum();print("equal-weight per window taker gross:",e.summarise(d.group_by("ticker","day").agg(((pl.col("gross")*pl.col("n")).sum()/pl.col("n").sum()).alias("v")),"v"))
