# The November test: what we commit to before looking

Written Dec 20, 2026, before any November result, profit or prediction was looked at.

**What we already know about this period:** settlement results up to Nov 16 were saved by an earlier API check in November, and data checks counted windows and compared Kalshi's results with its own strikes. No strategy, model or pattern was ever scored on it.

## The four contenders

All four act at the end of minutes 2 to 9 (more than 5 minutes left), buy at the next minute's opening ask, hold to settlement, and make at most one trade per window. Costs: the ask price plus 0.07 x P x (1 - P).

1. **Rule.** At the first minute when gold's lead is at least 1.5 units of remaining volatility, buy the side gold favours.
2. **Neural network.** At the first minute when it expects at least 2 cents of profit after the fee, buy that side.
3. **Rule + neural network.** Take the rule's trade only if the network expects any profit from it.
4. **Rule + boosted trees.** Take the rule's trade only if boosted trees expect any profit from it.

Models are trained once, on Dukascopy gold and silver prices ending a day before the period starts. Settings are unchanged from the training comparison.

## How the winner is chosen

- The plain rule is the default.
- A challenger replaces it only if it earns more per contract than the rule on **both** gold and silver, with at least 50 trades on each.
- If several qualify, take the one that earns most per contract on gold.
- If the chosen one does not make money on gold, nothing goes forward and the final test stays closed.

## What November can and cannot tell us

- With about 320 rule trades, the margin of error is roughly +/- 2 cents. November can catch a broken idea. It cannot prove a 2 cent edge.
- Differences between contenders will mostly be within noise. This is a way to choose fairly, not proof that the winner is better.
- The trade, paper or stop verdict comes only from the final test, using the gates in `PLAN.md`.

## The final test

Nov 22 to Dec 18, gold, opened once, for the winner only, with models retrained the same way on prices up to a day before Nov 22. Silver is reported beside it as support.
