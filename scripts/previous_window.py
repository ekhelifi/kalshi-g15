"""Does the previous window's settlement predict the next result? TRAINING period only.

  .venv/bin/python scripts/previous_window.py
"""
import warnings;warnings.filterwarnings("ignore")
import polars as pl, explore as e, pair
sh=lambda d,v="same":pair.show(pair.S(d,v))
for metal,pre in(("gold",""),("silver","silver_")):
    w,m=pair.load(pre);w=w.sort("open_ts")
    w=w.with_columns(*[pl.col(c).shift(1).alias("p_"+c) for c in("bps","yes","close_ts","settle_c")],pl.col("yes").shift(2).alias("p2"),pl.col("yes").shift(3).alias("p3"),pl.col("open_ts").shift(3).alias("o3"))
    c=w.filter(pl.col("p_close_ts")==pl.col("open_ts")).with_columns((100*(pl.col("yes")==pl.col("p_yes")).cast(pl.Float64)).alias("same"),(100*pl.col("yes").cast(pl.Float64)).alias("y"))
    print(f"\n== {metal}: consecutive pairs {c.height}, strike = previous settlement in {(c['strike_c']==c['p_settle_c']).mean():.4f}")
    print("same direction as previous",sh(c),"| after YES, YES%",sh(c.filter("p_yes"),"y"),"| after NO, YES%",sh(c.filter(~pl.col("p_yes")),"y"))
    print("by month",[(k,sh(c.filter(pl.col("month")==k))) for k in("2026-08","2026-09","2026-10")])
    print("correlation of signed moves",round(c.select(pl.corr("p_bps","bps")).item(),4),"rank",round(c.select(pl.corr("p_bps","bps",method="spearman")).item(),4),"| SIZE of moves, rank",round(c.select(pl.corr(pl.col("p_bps").abs(),pl.col("bps").abs(),method="spearman")).item(),3))
    s=c.filter((pl.col("open_ts")-pl.col("o3")==2700)&(pl.col("p_yes")==pl.col("p2")))
    print("after 2 in a row",sh(s),"| after 3 in a row",sh(s.filter(pl.col("p2")==pl.col("p3"))))
    q=c.filter(pl.col("p_bps")!=0).with_columns(pl.col("p_bps").abs().qcut([.2,.4,.6,.8,.95],labels=["1 tiny","2","3","4","5 big","6 top 5%"]).cast(pl.Utf8).alias("q"))
    print("by previous size",[(k,sh(q.filter(pl.col("q")==k))) for k in("1 tiny","2","3","4","5 big","6 top 5%")])
    for k in("2026-08","2026-09","2026-10"): print("   middle group",k,sh(q.filter((pl.col("q")=="3")&(pl.col("month")==k))),"top 5%",sh(q.filter((pl.col("q")=="6 top 5%")&(pl.col("month")==k))))
    # spot in the final minutes before the open
    f=pair.feed(metal).select("end_ts","mid")
    for mins in(1,2,5):
        z=c.join(f.rename({"end_ts":"open_ts","mid":"a"}),on="open_ts").join(f.with_columns(pl.col("end_ts")+60*mins).rename({"end_ts":"open_ts","mid":"b"}),on="open_ts").filter(pl.col("a")!=pl.col("b")).with_columns((100*((pl.col("a")>pl.col("b"))==pl.col("yes")).cast(pl.Float64)).alias("f"),(1e4*(pl.col("a")/pl.col("b")).log()).abs().alias("sz"))
        print(f"last {mins} min before open, next goes same way",sh(z,"f"),"| biggest tenth",sh(z.filter(pl.col("sz")>=pl.col("sz").quantile(.9)),"f"))
    # tradeable? buy at the end of minute 1's ask, following or fading the previous result
    o=m.filter((pl.col("minute")==1)).select("ticker",pl.col("n_ask").alias("ay"),(1-pl.col("n_bid")).alias("an"),((pl.col("bid")+pl.col("ask"))/2).alias("mid1"))
    t=c.join(o,on="ticker").filter(pl.col("ay").is_between(.01,.99)&pl.col("an").is_between(.01,.99))
    net=lambda y:pl.when(y).then(100*(pl.col("yes").cast(pl.Float64)-pl.col("ay")-.07*pl.col("ay")*(1-pl.col("ay")))).otherwise(100*(1-pl.col("yes").cast(pl.Float64)-pl.col("an")-.07*pl.col("an")*(1-pl.col("an"))))
    t=t.with_columns(net(pl.col("p_yes")).alias("follow"),net(~pl.col("p_yes")).alias("fade"))
    print("profit buying after minute 1: follow previous",sh(t,"follow"),"| fade previous",sh(t,"fade"),"| fade after top-20% move",sh(t.filter(pl.col("p_bps").abs()>=pl.col("p_bps").abs().quantile(.8)),"fade"))
