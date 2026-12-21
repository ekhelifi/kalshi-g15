# Learnings

Everything new learned while building the Gold 15-minute strategy. Newest entries go at the bottom of each section.

**How to use it.** Each entry gives the idea, why it matters here, and the evidence. Entries marked **(to prove)** are expectations we have not tested. When a result contradicts an entry, keep the entry and add what changed: wrong guesses are part of the record.

Background theory (binary pricing, Greeks, no-arbitrage) is in the Derivatives study guide and is not repeated here.

## 1. How this market works

**1.1 The strike is the previous window's settlement.**
Each window asks whether gold will finish at or above where it started. The closing print of one window became the next one's strike in 7,137 of 7,139 cases. So every window starts close to a coin flip, and the interesting part is what happens as the price moves away from the strike.
*Evidence: Step 0, Nov 16.*

**1.2 Ties go to YES.**
The rule is "at least", and prices are rounded to 2 decimals. A backtest that uses "greater than" mislabels ties.
*Evidence: contract rules.*

**1.3 It settles on one specific price feed.**
Settlement uses a Pyth gold index, not the gold price on your broker's screen. Two feeds can disagree by a few cents, and that flips the result when gold finishes near the strike. This is called **basis risk**.
*Evidence: series record names `Metal.Index.1OZGOLD/USD`.*

## 2. Costs and edge

**2.1 Being right 51% of the time can lose money.**
At a 50 cent ask the fee is 1.75 cents, so break-even is 51.75%. Formula: fee = 0.07 x P x (1 - P).

**2.2 Fees are highest at 50 cents and shrink toward the extremes.**
At 95 cents the fee is 0.33 cents. The trade-off is that one loss at 95 cents wipes out about 20 wins.

**2.3 The spread is a cost too.**
You buy at the ask, not at the midpoint. A backtest using midpoints or last-traded prices reports profit nobody could have earned.

**2.4 Taker and maker are different businesses.**
A taker accepts a posted price and pays the fee. A maker posts a price and waits. The API's fee type suggests makers pay nothing here, but a maker tends to get filled just when the price is moving against them. That is **adverse selection**, and 1-minute candles cannot show it.

## 3. Statistics

**3.1 Direction looks like a coin flip.**
In August and September, YES won 50.7% of 4,273 windows. With a standard error of 0.8 points, that is indistinguishable from 50%. A window matched the previous one's direction 51.0% of the time.

**3.2 Size of move is predictable even when direction is not.**
The typical 15-minute move was 25 basis points in the 8 AM ET hour and 7 in the 5 PM hour (1 basis point = 0.01%). A 10 point lead means much less at 8 AM than at 5 PM. This is **volatility seasonality**.

**3.3 Small edges need a lot of trades to prove.**
To detect a 2 cent edge reliably (80% of the time, at 95% confidence) takes about 4,900 trades at a 50 cent price. A 5 cent edge takes about 780. A great week proves very little.

**3.4 Search enough patterns and you will find fake ones.**
Split by 24 hours and 5 weekdays and you get 120 groups. About 6 will look significant at the 5% level by luck alone. This is the **multiple testing** problem.

**3.5 A holdout only works once.**
Train on one period, tune on a second, and judge on a third that you open a single time. If you adjust the strategy after seeing the third, it has become training data.

**3.8 A real pattern can still be too small to trade.**
Silver windows reversed the previous one 52.3% of the time, more than luck easily explains. After the fee and spread it still lost money. Always ask "is it bigger than the cost?" as well as "is it real?"
*Evidence: training data, 6,040 pairs, Dec 20.*

**3.9 Calm follows calm, and big follows big.**
The last window says almost nothing about gold's next direction, but it does hint at the size of the next move. This is **volatility clustering**.
*Evidence: training data, Dec 20.*

**3.6 The most striking pattern can be the least useful.**
Windows opening in the 5 PM ET hour finished YES 65% of the time, by far the most extreme hour. But spot gold is shut from 5 to 6 PM, and Kalshi stopped listing those windows after September 30. With 24 hours tested, always ask why a pattern exists and whether you can still trade it.
*Evidence: training data, Dec 19.*

**3.7 Many rows can hold few facts.**
All the minutes in a window share one result, and windows in a day are related. Our intervals group results by day, which makes them wider and more honest.

## 4. Backtesting

**4.1 Look-ahead bias: using information before it existed.**
A 1-minute candle's closing price is known only when the minute ends. So a signal from minute 5 can only trade in minute 6. The strike itself arrived about 12 seconds after open in the window we captured.

**4.2 The market price is the benchmark to beat.**
A model that predicts outcomes well is worthless if the market predicts them just as well. Compare the two directly, using **log loss** or **Brier score** (both measure how good probabilities are, lower is better).

**4.3 Test the backtester with a strategy that should lose.**
Random trades should lose about the fee plus half the spread. If they make money, the backtester is broken.

**4.4 Write the pass or fail rule before seeing the result.**
Otherwise it is easy to argue any result into a success. Ours is in `PLAN.md`, under "Gates for D9".

**4.5 Kalshi reprices within the same minute as gold.**
The correlation between gold and Kalshi price changes is 0.83 in the same minute and about 0.01 one minute later. At this resolution there is no lag to trade. A lag of a few seconds could exist, but minute data cannot show it.
*Evidence: training data, Dec 19.*

**4.6 The market beat our simple model, yet the model was still useful.**
Overall the market price predicted better (log loss 0.4474 against 0.4497). The gap worth studying was narrow: when gold was far from the strike, the favourite won more often than its price implied. With gold 1.5 to 2 units ahead, YES was priced at 94.5% and won 96.9%.
*Evidence: training data, Dec 19.*

**4.7 Stress-test a good result before believing it.**
Our best rule earned 1.22 cents per contract. Filling a minute late cut it to 0.92, and using minute-old gold as well cut it to 0.53, which could be luck.

**4.8 High volume does not mean opportunity.**
55% of trading happens in the last five minutes, but much of it is at prices near 0 or 100, where the result is almost decided. Buyers there lost about 0.7 cents per contract after fees. Heavy trading usually means prices are already accurate.
*Evidence: 400 random training windows, 712,000 trades, Dec 20.*

**4.9 When you trade can matter as much as what you trade.**
Buying the favourite with more than 5 minutes left earned 2.46 cents per contract. With 5 minutes or fewer left it earned 0.83. One explanation is that uncertainty still discounts the favourite early on, and by the end that discount is gone.
*Evidence: training data, Dec 20. The explanation is a guess, not tested.*

**4.10 Test an idea somewhere you did not find it.**
Our gold rule earned 2.46 cents on gold but only 0.51 on silver, which could be luck. Either gold is special, or part of the gold result came from choosing the cutoffs after seeing the data.
*Evidence: training data, Dec 20.*

**4.11 A neural network cannot find a signal that is not there.**
Asked whether gold would finish up or down, it was right 51.05% of the time, and we need 51.75% to break even. Four simple-to-complex methods all lost to the market price at predicting. More complexity did not help.
*Evidence: walk-forward test, Sep to Oct, Dec 20.*

**4.12 Beating the market and filtering a rule are different jobs.**
When a model disagrees with Kalshi's price, the price is usually right, so trading every disagreement loses money. But our rule did better when a model agreed with it, in both metals. Combining weak opinions can beat any one of them **(to prove)**.

**4.13 Walk-forward testing.**
Learn from the past, score on the weeks that follow, move forward, repeat. Shuffling the data randomly would let the model learn from the future.

**4.14 Correlated trades are one bigger bet.**
Gold and silver trades lost together 15 times in 881 shared windows, against about 2 if they were unrelated.

**4.15 A better forecast does not always mean more profit.**
Our new volatility measures predicted the size of moves better, yet gold profit did not improve. What matters is being more right than the price, not just more right than before.
*Evidence: training data, Sep to Oct, Dec 20.*

**4.16 Cutting losses early can lock in a bad price.**
When gold's lead shrank below 1.0, we could sell for 73.6 cents, but those trades went on to win 79.9% of the time. Selling made results steadier and less profitable.
*Evidence: training data, 184 of 971 trades, Dec 20.*

**4.17 Write the pass rule before seeing the result.**
We said an idea must help both metals. Without that, it would have been tempting to keep the volatility change because it helped silver.

**4.18 The backtest that looked best did not survive new data.**
Our rule made 2.46 cents per contract in training and lost 0.77 in November. We had picked its cutoffs after seeing the training data, so part of the profit was us fitting luck. This is **overfitting**, and it happened even with a simple two-number rule.
*Evidence: 387 gold trades, Nov 1 to 20, opened once on Dec 20.*

**4.19 High win rates hide thin margins.**
The rule still won 93.8% of its November trades and lost money, because it paid 94.2 cents on average. Three fewer losses out of 387 would have meant break-even.

**4.20 A second market is an early warning.**
Silver had already failed to confirm the rule before November did. When an idea has a general reason to work, it should show up in a similar market too.

**4.21 Keep the last test closed when nothing earns it.**
Opening it anyway "just to see" would use up our only untouched data. Closed, it can still test a future idea fairly.

**4.22 Start from the market's price, then ask what it missed.**
The price already holds most of what is known. Our correction found a small, steady lean on gold (Kalshi slightly slow to react), but it was too small to beat the costs reliably.
*Evidence: walk-forward, Sep 1 to Nov 20, 622 gold trades, Dec 20.*

**4.23 Test the test.**
We planted fake mistakes in the price to see if our method could find them. It caught medium and large ones and missed small ones. Without that check, "we found nothing" could just mean the tool was broken. This is a **positive control**.

**4.24 An explanation is not a prediction.**
The dollar and bond prices explain gold's moves well, but they move in the same minute. By the time we see them, gold has already reacted.
*Evidence: Aug 1 to Nov 20, 1-minute prices, Dec 20.*

**4.25 More data made the model better, and it still did not beat the price.**
With five years instead of three months, our model went from worse than Kalshi's price to equal with it. To profit we must be better than the price by more than the costs.

**4.26 Check a surprisingly good number before believing it.**
The model called direction right 54.5% of the time when it was surest. We checked for a data quirk, then scored it on Kalshi's own results in later months, where it fell to 51.6%. A real pattern in one year can fade in the next.

**4.27 A filter has to remove bad trades, not just trades.**
Keeping only the rule's trades that the new model agreed with raised gold from 1.78 to 1.98 cents per contract. But the trades it removed had earned 1.46 cents each, so total profit at one contract per trade fell from about $33 to $22. Always look at what a filter throws away.

**4.28 Two equal forecasts can be better blended than apart.**
Our five-year model and Kalshi's price predict about equally well, but they make different mistakes. When we let the data choose the mix, it settled near half and half every week. Such a blend is called a **residual model**: start from the market's price and model only what is left over. Whether it earns money is **(to prove)**.

**4.29 Rerun with a different random seed.**
Neural networks start from random numbers. The same design earned between 1.52 and 3.57 cents per gold contract across five seeds. If a result needs one lucky seed, it is not a result.

**4.30 Few trades can show a big number and mean nothing.**
The first residual model made 6.50 cents per gold contract, on 18 trades. The margin of error was 15 cents.

**4.31 Decide in advance when you will judge.**
If we check a paper test every day and stop when it looks good, luck gets many chances. This is called **peeking**. We judge once, on the first 1,000 trades, and wrote that down before the first one.

## 5. Data and engineering

**5.1 The same API can return two formats.**
Kalshi's live candles use `close_dollars` and its historical ones use `close`. Code written for one can read the other as empty without any error.

**5.2 Re-test old blockers.**
Dukascopy's free gold data failed on Nov 16 and worked on Dec 19. Re-testing took under a minute and reopened the fair-value model.

**5.3 Avoid floats for money.**
Computers store 0.1 inexactly. Near a tie that can change who wins, so prices stay as text or whole numbers of 1/10,000 dollar.

**5.4 Build the smallest thing that answers the question.**
The recorder spec is good but takes weeks. Free candles can answer "is there an edge?" first, and only a yes justifies the recorder.

**5.5 Every gap needs an explanation.**
151 windows returned no candles. All 151 had no strike and no volume, so they were never real markets. Four gold files also failed, but those were temporary server errors and worked on a second try.

## 6. Expectations to test

| Claim | Why we think so | Result |
|---|---|---|
| Cheap contracts are overpriced and favourites slightly underpriced **(to prove)** | Found across 300,000+ Kalshi contracts (study guide, 5.2) | Training data agrees. Contracts bought at 5 to 20 cents lost about 2.7 cents each, more than costs explain. Favourites helped only when gold was well past the strike |
| Any mispricing is larger in the fast morning hours **(to prove)** | Volatility is highest, so prices may lag | |
| Dukascopy gold tracks the settlement index closely **(to prove)** | Both follow the same metal | Yes. Agrees with 97.8% of results, typical error 0.37 basis points |
| An edge found in August to October survives into December **(to prove)** | Volume appears to have grown, which usually shrinks edges | Not tested yet. Volume did grow: weekly median from 29K to 457K contracts per window |

## 7. Aditionnal Notes

Highly liquid markets on Kalshi therefore tend to be closer and closer to the true value of the market, making finding a real usable edge extremely complicated. Paths to explore could be less liquid markets, where the edge from analyzing data and trading at a higher frequency using the Kalshi API would potentially create real edge and make actual profit. Prediction markets are still relatively new, making finding edges in them a very interesting but also complicated task. 
