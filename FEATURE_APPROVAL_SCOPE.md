# PipLens parity expansion — approval scope

**Status: PROPOSAL ONLY — nothing in this document has been built yet.**

Reference reviewed: the FX Blue Live public demonstration at
`admiral.fxblue.com/users/example/analysis`, `/risk` and `/stats` (the same public example
pages on FX Blue's Admiral mirror; the main `fxblue.com/example` URL currently serves its
generic marketing placeholder to a headless browser). Labels below come from the rendered
pages and controls, not invented metrics. FX Blue branding, assets and code will not be copied.

The current PipLens tabs are useful but much smaller than these FX Blue pages. Below is the
complete feature inventory to approve. Identifiers in brackets are for approval replies:
for example **“approve everything except A6 and S13”**.

---

## A. ANALYSIS tab — six sub-views + shared controls

### A0. Shared Analysis toolbar

- Time presets: **Today, Week, Month, Year, All, Custom** date range.
- Attribution basis: **Close Time / Open time** selector (used to assign a trade to a period).
- Per-panel settings gear, reusable grid filtering, include-open-positions option where data exists,
  add/remove analysis panels, reorder layout, temporary widget view, reset.
- Export / download and print actions on tabular views.

### A1. Analysis (dashboard)

**KPI highlights with context, not just raw numbers**

- Net profit + return %, closing balance, average net per trade, best day, worst day.
- Profit factor, gross profit/loss, average win/loss.
- Total trades, wins/losses, long/short split, average holding time, date span covered,
  longest winning and losing streaks, win rate.
- Balance growth area chart with deposits overlaid.

**Analysis chart wall**

1. Trades: Profit (best / worst / average trade).
2. Trades: Market / Profit.
3. Market: Number of trades (donut).
4. Market: % return.
5. Day (open time): Number of trades.
6. Day (close time): % return.
7. Buy/Sell: Number of trades.
8. Buy/Sell: % return.
9. Duration: Number of trades by holding-time band.
10. Duration: % return by holding-time band.
11. Winners / Losers: Number of trades.
12. Winners / Losers: % return.
13. Hour of day × Day of week: % return bubble heatmap.
14. Market × Buy/Sell: Profit bubble chart.
15. Duration × Profit: Market scatter.
- Each chart is selectable/drawable from the analysis builder, not a fixed static image.

**Two summary grids already on the default Analysis dashboard**

- Market: market, % return, win rate, number of trades.
- Time period: Total / Day / Week / Month / Quarter / Year with % return, profit, pips,
  balance drawdown, trades, winners, losers, win rate, best/worst % return, best/worst
  profit, best/worst pips, and best/worst trade counts.

### A2. Calendar

- Month-by-month Monday–Sunday trading calendar with arrows/scroll through history.
- Monthly header: profit, % return, pips, trades, win rate.
- Each trading day: net P&L and trade count; positive/negative colour coding.
- Weekly **Total** column: P&L and trades for each week in the month.
- “No trades” months labelled explicitly; month selection follows the Analysis date/basis controls.

### A3. Insights

A “best versus worst” matrix by **% return**, showing the winning category and losing
category side by side for each dimension:

- Market
- Day of week
- Hour of day
- Day (close time)
- Week
- Month
- Quarter
- Year
- Duration bucket
- Buy/Sell
- Stop-loss usage (`has S/L` / none)
- Comment group
- Strategy ID / magic group

### A4. List

Full trade/order explorer, not only a closed-trade search table:

- Date range presets and Open time vs Close time choice.
- Columns: ID, Action, Market, Lots, Net profit, Pips, % return, Open time, Open price,
  S/L, T/P, Close time, Close price, Profit, Swap, Comment, Strategy ID, Duration (minutes).
- Deposit/withdrawal rows appear in the ledger alongside trade rows.
- Expandable order/trade rows, download/copy, configurable grid, sorting/filtering.

### A5. Statement

Raw account cash/order ledger view:

- Columns: Time, Reference/ID, Type, Description, Market, Lots, Price, Amount.
- Events include deposits, balance operations, Open, Close; a transaction history suitable
  for reconciling reported balance movement, not just a trade P&L list.

### A6. AI — optional, needs a product decision

- FX Blue's Analysis menu has an AI view, but it rendered empty for the public example
  without a logged-in/entitled session, so its exact feature set is not evidenced.
- A generative assistant is external/cloud-dependent unless run with a local model and would
  need its own privacy design. Recommended: **defer or replace with a local, deterministic
  “ask this report” query search**. Approve only if you want this scope now.

---

## S. STATS tab — 13 sub-tabs + global filters/grid tools

### S0. Global tools

- **Filter** applies to all Stats tabs. Captured fields: Start date, End date, Min lots,
  Max lots, Symbol(s), Buy/sell, Day of week, Magic #, Open time/hour, Comment.
- Grid actions: Download, Print, Filtered chart, Bespoke chart, Clear grid filter.
- Individual grids also allow right-click filtering; filters should flow into a chosen chart.

### S1. Overview — the account scorecard

- Top cards: Weekly return, Monthly return, Profit factor, History (days), Currency, Equity,
  Balance, Floating P/L.
- **Deposits, profit and loss:** Credits rows Deposits / Withdrawals / Net; Banked trades,
  Open trades, Total with Profit / Loss / Net columns.
- **Returns:** Total return, Banked return, Per day, Per week, Per month.
- **Banked profits per day/week/month/trade:** Winning, Losing, Win/loss %, Best, Worst,
  Best sequence, Worst sequence for Days, Weeks, Months, Closed trades.
- **Stats on closed trades:** Winners, Losers, All trades with Trades, Profit, Avg cash,
  Avg pips, Avg length, Cash/hr, Pips/hr, Long sequence.

### S2. Charts — the full chart catalogue

21 chart families and **90 selectable chart presets** captured from the reference. Full list
is in the appendix. Families:

- Cumulative profit, cumulative % growth, balance, balance change in $ and %, pips banked,
  non-cumulative profit/pips, winners/losers, positions, lots, average lots, average win/loss.
- Equity, floating P/L, open-position size and leverage.
- Per-symbol, per-direction, per-symbol+direction, per-EA/magic, strategy-tag charts.
- Results at each order close.
- Risk charts: risk of ruin, daily/weekly return spread, weighted daily return spread,
  profit versus duration, pips versus duration.

### S3. Open/Closed

- Separate **Closed positions** and **Open positions** rows.
- Columns: Gross profit, Gross loss, Net profit, Trades, Winners, Losers, Buys, Sells,
  Winner %, Loser %, Avg win, Avg loss, Avg trade, Best trade, Worst trade, Lots traded.
- Closed positions row is fully supported by MT5 HTML; open/floating rows require live/open
  trade data and should be N/A for closed-history reports rather than fabricated.

### S4–S11. Deep breakdown grids

All are sortable, filterable, downloadable grids. The same report can be sliced by:

- **S4 Symbol** — instrument row.
- **S5 Direction** — Buy / Sell.
- **S6 Sym+dir** — each instrument × side (e.g. EURUSD / Buy, EURUSD / Sell).
- **S7 Month** — calendar month, e.g. 2025/01.
- **S8 Week** — week-ending date.
- **S9 Day** — each trading date (large daily table).
- **S10 Hour** — entry clock hour 00:00…23:00.
- **S11 DoW** — day of week, numbered Monday–Sunday.

The rich breakdown columns (Symbol / Direction / Sym+dir / Hour / DoW) are:

Trades, Gross profit, Gross loss, Net profit, Profit factor, Winners, Winner %, Losers,
Loser %, Avg win, Avg loss, Avg trade, Best trade, Worst trade, Longest (hours), Shortest
(hours), Average length (hours), Total win pips, Total loss pips, Net pips, Pip profit factor,
Avg win pips, Avg loss pips, Avg pips per trade, Lots traded, Avg lots, Average winner length,
Average loser length, consecutive winners/losses, consecutive profit/loss, consecutive win/loss
pips, Valley (cash), Valley (pips).

Period rows (Month / Week / Day) additionally include % change, opening balance, closing
balance, and the same profit/loss/win/loss/average/holding-time/pip/lot breakdown.

### S12. Strategy

- Group by **Magic # / Comment / Strategy ID**, with the same rich breakdown columns as Symbol.
- **Strategy Tags:** caption + match type (any of / all of / none of) + comma-separated match
  text tested against order comments. Allows dividing one account into strategy sleeves.
- For our TN reports, the engine already recovers model/exit tags from comments; Strategy
  should expose those and optionally a generic comment/magic classifier.

### S13. MAE/MFE — optional/approximate

- Chart selector: MAE vs trade outcome (pips); MAE vs MFE pips — winners vs losers;
  MAE vs MFE cash — winners vs losers.
- Max Adverse Excursion = worst intratrade move against entry; Max Favorable Excursion = best
  move in favour. Scatter shows whether stops are too wide / targets cut too early.
- FX Blue itself labels this approximate. **MT5 Strategy Tester HTML reports do not include
  the intratrade high/low path**, so PipLens cannot compute genuine MAE/MFE from its current
  import alone. Options: (a) label unavailable, or (b) add optional M1/tick history import
  and mark the result approximate. Do not fabricate it from open/close prices.

---

## R. RISK tab — single stacked analytical page, five modules

The reference Risk page does not have a second horizontal tab bar like Stats. It is one
scrollable page with five top cards and five analytical modules.

### R1. Top risk cards

Monthly return, average trade length, trades per day, history in days, and Risk/Reward Ratio.

### R2. Risk of Ruin

- Probability table for losing **10%, 20%, 30%, …, 100%** of account.
- Area chart: Loss % on x-axis, probability on y-axis.
- Reference text: projection from account trading history. PipLens currently has a different
  Monte Carlo trade-shuffle ruin table; add this loss-threshold projection alongside it,
  clearly showing method/assumptions rather than mixing diagrams.

### R3. Balance risk

- Worst day %, worst week %, worst month %, deepest valley (peak-to-trough balance decline),
  loss from outset.
- Global period controls matter: worst day/week/month over selected period.

### R4. Equity risk (approximate)

- Same five cards measured on marked-to-market equity: worst day/week/month, deepest valley,
  loss from outset.
- Requires intraday/open-position equity marks; for closed-deal-only HTML this is approximate
  or unavailable. Must show a data-quality label. Official MT5 max equity DD is not a substitute
  for full daily equity history.

### R5. Spread of historic returns

- Losing-day / losing-week frequency table: worse than 10%, then each 10%…1% loss bucket,
  total days/weeks.
- Daily / Weekly switch.
- Histogram of daily % returns with buckets from <−10%, −10%…−1%, Flat, +1%…+10%, >+10%,
  and counts per bin.
- A weighted daily-return variant is also available in the chart catalogue.

### R6. Trade outcome versus duration

- Scatter of duration (hours) vs profitability ($).
- Scatter of duration (hours) vs pips.
- Separate winner/loser colouring, all trades, and relationship to % return on day of trade open.
- Helps identify whether long holds earn enough or short holds are damaging.

---

## Current PipLens coverage and gap

| Area | Already present | Main missing work |
|---|---|---|
| Analysis | Instrument grid, long/short cards, entry-hour chart, weekday chart, 24h heatmap, duration scatter/buckets, model/exit split | Five Analysis sub-views, calendar, insights, true order ledger, statement ledger, ~all multi-dimensional chart wall and builder |
| Stats | Monthly/yearly matrix, scorecard, extremes/streaks, distribution, exit/model footprint | All 13 FX Blue subtab views as deep drilldowns, 90-chart catalogue, global filter, grid downloads/bespoke charts, timeframe/day/week/hour deep tables, strategy tags, MAE/MFE status |
| Risk | Ratios, drawdown episodes, interpretation, Monte Carlo trade shuffle and ruin at risk-per-trade | Worst day/week/month/deepest valley/loss from outset for balance & equity, loss-threshold risk-of-ruin table/curve, daily/weekly return distributions, duration-vs-dollar outcome scatters |

## Data honesty / feasibility decisions needed

1. **Closed deals** drive profit, PF, win rate, pips, lots, streaks, drawdowns, calendar and
   period tables. This is all available from the existing MT5 HTML/CSV/XML parser.
2. **Open positions, floating P/L, marked-to-market equity curves and hourly equity** are not
   in closed-deal reports. Build them only when live/open-trade snapshots exist; otherwise
   label N/A. Never multiply closed-trade rows to pretend they are equity observations.
3. **MAE/MFE** needs intratrade bars/ticks — optional external price-history import or N/A.
4. **Deposits/withdrawals:** backtest HTML normally has only the starting balance; the
   statement can show what is available from deals/balance operations. Full cash ledger needs
   live account transaction sync.
5. **AI tab:** optional, empty in public demo; cloud AI conflicts with local-first unless
   explicitly approved. Recommend deferring or replacing with local report search.
6. Currency conversion for cent/CHF/JPY accounts, timezone, and open-vs-close attribution must
   be explicit in every new view.

## Suggested approval checklist

- [ ] A1 Analysis dashboard + chart wall
- [ ] A2 Calendar
- [ ] A3 Insights best/worst matrix
- [ ] A4 List ledger
- [ ] A5 Statement ledger
- [ ] A6 AI assistant — optional, default exclude/defer
- [ ] S1 Overview
- [ ] S2 Charts (approve all 90 or specify subset)
- [ ] S3 Open/Closed
- [ ] S4–S11 Symbol, Direction, Sym+dir, Month, Week, Day, Hour, DoW deep grids
- [ ] S12 Strategy / magic / comment tags
- [ ] S13 MAE/MFE — requires extra price history; optional
- [ ] S0 Global Stats filters, grid tools, downloadable/printable views
- [ ] R1–R6 full Risk page upgrade
- [ ] Data-honesty labels for equity/open positions and approximate metrics

**Recommended build scope:** approve A1–A5, all S1–S12 plus S0, and R1–R6. Defer A6 AI and
S13 MAE/MFE until a local data source is agreed.

---

## Appendix — complete chart catalogue (90 options in 21 families)

### Cumulative profit per day/week/month (3)

- Cumulative profit banked per day (excluding deposits)
- Cumulative profit banked per week (excluding deposits)
- Cumulative profit banked per month (excluding deposits)

### Cumulative % growth per day/week/month (3)

- Cumulative percentage growth
- Cumulative percentage growth each week
- Cumulative percentage growth each month

### Equity and floating P/L (11)

- Banked and floating P/L (day-end)
- Banked and floating P/L (hourly)
- Floating P/L cash (day-end)
- Floating P/L cash (hourly)
- Floating P/L % (day-end)
- Floating P/L % (hourly)
- Open position size per symbol (day-end)
- Open position size per symbol (hourly)
- Balance and equity (day-end)
- Leverage (day-end)
- Leverage (hourly)

### Balance per day/week/month (3)

- Balance (day-end)
- Balance (week-end)
- Balance (month-end)

### $ change in balance per day/week/month (3)

- Daily balance change $
- Weekly balance change $
- Monthly balance change $

### % change in balance per day/week/month (3)

- Daily balance change %
- Weekly balance change %
- Monthly balance change %

### Pips banked per day/week/month (3)

- Cumulative pips banked per day
- Cumulative pips banked per week
- Cumulative pips banked per month

### Non-cumulative pips banked per day/week/month (3)

- Pips banked per individual day
- Pips banked per individual week
- Pips banked per individual month

### Non-cumulative profit per day/week/month (3)

- Daily gross profit and loss
- Weekly gross profit and loss
- Monthly gross profit and loss

### Winning and losing trades (3)

- Daily winners and losers
- Weekly winners and losers
- Monthly winners and losers

### Number of positions (3)

- Number of positions closed each day
- Number of positions closed each week
- Number of positions closed each month

### Lots traded (3)

- Number of lots closed each day
- Number of lots closed each week
- Number of lots closed each month

### Average lots traded per day/week/month (3)

- Average lots per trade each day
- Average lots per trade each week
- Average lots per trade each month

### Average win/loss per day/week/month (4)

- Average trade result per day
- Average trade result per week
- Average trade result per month
- Average trade result per symbol

### Per-symbol charts (10)

- Total banked profit per symbol
- Per-symbol daily cumulative profit
- Per-symbol non-cumulative profit each day
- Per-symbol daily cumulative pips
- Positions closed per symbol
- Winners and losers per symbol
- Lots closed per symbol
- Average trade size per symbol
- Average trade duration per symbol
- Profit factor per symbol

### Per-direction charts (3)

- Per-direction cumulative profit
- Per-direction non-cumulative profit each day
- Per-direction cumulative pips

### Per-direction & symbol charts (3)

- Cumulative profit per symbol/direction
- Non-cumulative profit each day per symbol/direction
- Cumulative pips per symbol/direction

### Per-EA charts (magic number) (8)

- Total banked profit per EA
- Daily cumulative profit per EA
- Daily non-cumulative profit per EA
- Daily cumulative pips per EA
- Positions closed per EA
- Winners and losers per EA
- Lots closed per EA
- Average trade size per EA

### Strategy Tag charts (4)

- Total banked profit per tag
- Daily cumulative profit per tag
- Daily non-cumulative profit per tag
- Daily cumulative pips per tag

### Results at each order close (5)

- Cumulative profit/loss at each order close
- Cumulative net pips at each order close
- Cumulative % growth at each order close
- Per-symbol cumulative profit/loss at each order close
- Per-symbol cumulative net pips at each order close

### Risk (6)

- Risk of ruin
- Spread of daily returns
- Spread of weekly returns
- Weighted spread of daily returns
- Trade profit versus duration
- Trade pips versus duration

