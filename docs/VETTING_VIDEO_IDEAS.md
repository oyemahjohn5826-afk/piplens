# Vetting lessons from *TOE Gold update 3.01*

**Source:** [TOE Gold update 3.01 — KairosBeats](https://www.youtube.com/watch?v=rMoJf3v3_zU) (64 seconds, published 2026-11-12).
Reviewed from the YouTube subtitles/transcript and frames sampled every four seconds. Timestamps below are approximate. The video is promotional material for TOE Gold; its performance figures are claims in the video, not results independently verified here.

## What the video actually shows

| # | Video timestamp | Idea | What is shown / said | Lesson worth borrowing |
|---|---|---|---|---|
| 1 | 0:06–0:09, 0:15–0:26 | **A locked final holdout** | “The last 20% of the data is locked away. Nothing sees it until the final exam.” A candidate that looked strong (PF 1.94 in training) failed on the locked period (PF 0.68, −$16,374). Others passed at PF 2.49 and 2.05 on data they had not seen. | Decide the holdout before tuning, do not let selection see it, and judge the final candidate once. A good training curve is not evidence of out-of-sample edge. |
| 2 | 0:32–0:37 | **Altered price histories** | “100 altered price histories. 100/100 still profitable.” | Test against many plausible perturbations of market data, not one perfect history. Judge the distribution of outcomes and the worst cases. |
| 3 | 0:38–0:42 | **Random-strategy benchmark** | “1,000 random strategies — same trades, same long/short share, same holding times. Must beat 95% of them.” | Compare against a no-skill distribution with matched trade count, direction mix and holding times, rather than simply beating zero. |
| 4 | 0:43–0:47 | **Late fills** | “Fills up to 3 bars late. Every test still profitable.” | Treat execution as an adversary. An edge that disappears under small delays is fragile and expensive to trade. |
| 5 | 0:48–0:52 | **Monte Carlo with trades skipped and reshuffled** | “1,000 runs, trades skipped and reshuffled. No losing runs.” | Simulate alternative sequences and omissions of the same realised trades. Inspect the lower tail and drawdowns, not only the median. |
| 6 | 0:53–0:58 | **Parameter neighbourhood** | “49 settings around the one found. 49/49 profitable.” | Prefer a broad profitable plateau over a sharp optimum. Neighbouring inputs should also work or the “best” setting is probably fitted to noise. |
| 7 | 0:59–1:04 | **All gates, not an average score** | “Only what passes every test goes into TOE Gold.” The footer repeatedly says it is a hypothetical backtest on historical data and past results do not guarantee future results. | Use a strict AND gate for promotion decisions. A great PF should not buy forgiveness for failing a robustness check. |

## How the ideas translate into PipLens

PipLens reads a completed MT5 Strategy Tester report. It has closed round trips (times, side, volume, prices, costs and net P&L), report inputs, and other locally stored runs. It does **not** have the original tick/bar history or the EA's decision logic. That boundary matters: two of the video's tests cannot be reproduced literally from report P&L alone.

| Video idea | PipLens gate | What PipLens can honestly compute | Important limit |
|---|---|---|---|
| Locked 20% holdout | **Chronological holdout** (`holdout`) | Sort trades by close time; evaluate the last 20% separately with its own net, profit factor and trade count. | The report already includes that period. This is a **retrospective split**, not proof the period was untouched during optimisation. |
| 100 altered price histories | **Price-shock histories** (`noise`) | Generate 100 seeded paths with adverse entry and exit price shocks (bps of price), converted to currency using each trade's realised dollar sensitivity to price. | A trade-level cost proxy. It does not replay bars, stops, spread regimes or missed entries. |
| 1,000 random strategies | **Direction-randomised null** (`random`) | Generate 1,000 seeded null P&L paths by randomly reversing each trade's realised outcome, then require the actual net to beat the 95th percentile. | Tests whether the result depends on getting directions right. It is **not** a random-entry simulation with matching holding times; that needs bars. |
| Fills up to 3 bars late | **Late-fill cost stress** (`delay`) | Apply an adverse cost for 1, 2 and 3 bars of delay to every trade and require all three scenarios to stay profitable. | A cost proxy, not an actual fill-at-future-bar simulation. |
| 1,000 Monte Carlo runs, skip and resample | **Monte Carlo resampling** (`monte_carlo`) | For each path, randomly omit 10% of trades and bootstrap back to the original count; report profit probability, percentile outcomes and tail risk. | Closed-trade resampling only. It cannot create intratrade equity paths that the report never recorded. |
| 49 neighbouring parameter settings | **Parameter neighbourhood** (`parameter_grid`) | Find distinct stored runs with the same strategy/version, symbol, timeframe and full date range (not duplicates), count how many are profitable, and require at least 49 distinct settings. | **Never filled with synthetic “settings”.** The gate remains `NEEDS DATA` until 49 genuine neighbour backtests are in the local store. |
| Only candidates passing everything advance | **Gate verdict + baseline prerequisite** | Baseline profitability first, then six stress gates; any failure rejects, missing evidence holds, all seven pass advances to independent forward testing. | Report-only verdict. It is not a live-trading approval and does not remove overfitting risk already baked into the original test. |

The feature is designed around this distinction, so the UI and API expose each gate's method and limitation instead of hiding report-only proxies behind the video's language.

## Practical operating rules we should keep

1. **Lock the holdout before optimisation.** PipLens can audit a retrospective split, but it cannot undo a tester run that already learned from the whole period. Future EA research should reserve the final period up front and open it once.
2. **Generate the real comparison evidence before trusting the result.** Run the parameter neighbourhood in MT5 and store each report. Forward/demo data is stronger than any reshuffle of the same trades.
3. **Adversarial execution assumptions are mandatory.** Costs, swaps, spread spikes and delay belong in the test plan, not as afterthoughts.
4. **Read the tails.** Keep the worst perturbation, 5th-percentile Monte Carlo balance, profit probability and drawdown, not only average return or profit factor.
5. **Use gates, not a blended score.** A dazzling net profit cannot compensate for a failed holdout or a fragile parameter peak.
6. **Keep the selection honest.** Trying many variants and reporting only the survivor inflates confidence. Record every candidate tested and keep an independent forward period for the final pick.

## What the video claims, and what it does not establish

- The 60-second video is a **marketing overview**, not a methodology paper. It does not show how price histories were altered, how random trades were constrained fully, what costs were modelled, or the exact pass thresholds for every gate. Treat its numbers as unverified claims.
- The specific 49 settings, 1,000 random strategies and altered bar histories are not present in an MT5 HTML report. PipLens therefore labels its versions as report-only proxies and requires genuine extra reports for the parameter gate.
- Even a candidate passing every test here only earns **a forward test**. Backtests on historical data do not guarantee future results.
