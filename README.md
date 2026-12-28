# Fund Dashboard

Institutional sales dashboard on Indian mutual funds, life insurers and pension funds. Opening the app shows a home
page with every fund house, each with its own data, filters, caches and URL. How benchmarks, prices and the home page
work today is in "Benchmarks, prices, checks and the home page" at the end. The first two houses were:

- **ICICI Prudential Life** (`?provider=icici`): the original radar on full holdings. Who to call,
  why, what to pitch, and how each manager is doing against their own benchmark. Unchanged.
- **SBI Life** (`?provider=sbi`): the same app, page for page, on SBI Life's equity funds, built
  stock by stock from SBI Life's monthly per-fund portfolio PDFs. The older newsletter archive (every
  SBI Life fund back to 2010) sits behind `?provider=sbi&page=archive`. See "SBI Life" below.

## Two houses, one app

`provider_ctx.py` decides which house a run belongs to (URL `provider=` first, then the session).
Every `st.cache_data` result is keyed on the house, so ICICI and SBI never share a cached table, and
every URL the app writes carries the current house: a click never moves you to the other one.
Per-house inputs are listed in `provider_ctx.PROVIDERS` (holdings file, factsheet, top sectors,
benchmarks, promoter group, data-gap log).

Where each house's numbers come from:

| | ICICI Pru Life | SBI Life |
|---|---|---|
| Holdings | `icici_data.csv`, from the monthly workbooks you supply | `sbi_data.csv`, built from SBI Life's per-fund portfolio PDFs (sbilife.co.in) |
| AUM, equity/debt, benchmark | `assets/fund_factsheet.csv` (workbook Summary sheet) | `data/sbi/fund_factsheet.csv` (same PDFs + newsletter) |
| Top sectors | `assets/fund_top_sectors.csv` (workbook fund sheets) | `data/sbi/fund_top_sectors.csv` (SBI's own sector groups) |
| Index members used for benchmarks | the index rows in your workbooks | copied from the same index rows in `icici_data.csv` |
| Company names, sectors, BB codes | your workbooks | matched to the names in your workbooks; unmatched names keep SBI's sector group |
| Ratings, targets | `pl_coverage.csv` (PL ratings) | same |
| Live prices, headlines | Yahoo Finance, public RSS | same |

Rebuild SBI after new PDFs: `py scripts/sbi_portfolios.py --start YYYY-MM --end YYYY-MM` then
`py -m providers.sbi_holdings`. Problems in SBI's own documents (PDFs that stop part-way, months
missing from SBI's archive) go to `data/sbi/data_gaps.csv` and are shown in the app: a banner on
every page and, on X-Ray, a note listing each affected month for the fund in view.

## Every month on file (History tab)

`data/<house>/ratings_history.pq` holds one row per fund, month and share, as far back as the house's own site still lists files (HDFC to 2005, many of the others to 2012 or 2013).
The house pages stay on the months since April 2025; the History tab reads the older ones a stock or a fund at a time (`past.py`).

    py scripts/history.py --fetch dsp nippon     download the older months the site lists (raw files stay on this computer)
    py scripts/history.py dsp nippon             put the file together
    py scripts/history.py --reread dsp           after a parser fix: read the saved files again, no download
    py scripts/check_months.py                  after a build: do each month's share prices belong to that month?
    py scripts/old_names.py                     old company names with their ISINs, for insurers' factsheets that print names only

A fund's month goes in only when its shares add up to the equity total printed on the sheet, within 1% of net assets; the rest are listed in
`data/<house>/history.log`. Old months have no index comparison and no manager names. `python-calamine` is needed on the computer that reads
Aditya Birla's 2017-18 `.xlsb` files, not on the server.

## Run it locally

    pip install -r requirements.txt
    streamlit run app.py

## Pages

1. **Command Centre**: KPI cards, top-3 clickable "Who to Call" cards, a sector-filtered treemap you can click through, and flow momentum by manager
2. **Manager X-Ray**: PITCH/WARN pills vs PL ratings, sector tilts, cap donut, hit-or-miss trades, value of ₹100
3. **Stock Deep-Dive**: valuation cards, stock vs sector index vs benchmark (rebased to 100), active weight per fund, recent momentum
4. **Valuation Matrix**: PL ratings with PE coloured against the sector median
5. **Data**: append a month, edit or delete rows, export raw layers

The sidebar timeline, flow lens and benchmark override drive every page.

## Files

- `app.py`: page layout only (5 pages + sidebar controls)
- `ui/theme.py`: all CSS (glass cards, no Streamlit boxes) and the Plotly look
- `ui/components.py`: HTML blocks and unit formatters
- `datastore.py`: Data-tab saves: local backup in `backups/`, plus a GitHub commit of `icici_data.csv` when `GITHUB_TOKEN` is in secrets
- `data.py`: assembles engine output; trades net of price drift; valuations
- `signals.py`: call ranking, pitch sentences, PL rating gaps
- `engine.py`: tested math (cleaning, ETF look-through, implied returns, cap buckets)
- `refdata.py`: AUM, fund mandates, index valuations
- `icici_data.csv`: holdings + benchmark constituents
- `pl_coverage.csv`: PL ratings (rating, TP, PE, PB, EV/EBITDA); `valuation_data.csv` overrides it if present
- `.streamlit/config.toml`: dark theme
- `app_legacy.py`: the previous app, archived

## Navigation, links and the web (Dec 2026)

- **URL routing.** Every view is in the URL: `?page=<command|xray|deepdive|compare|valuation|data>&entity=<stock|sector|manager|fund>&id=<value>`.
  The browser's Back/Forward buttons move between views, and any view can be bookmarked or pasted.
  Stock ids are BB codes without " IN" (e.g. `HDFCB`). An unknown id falls back to a default instead of erroring.
- **Linked views.** Fund and manager pills on a stock open the X-Ray. Holdings, ideas and trades on the X-Ray open the stock, and sector bars open the Sector view. On the treemap, clicking a sector zooms in and clicking a stock opens it.
- **Skill matrix** (Command Centre and X-Ray): active share vs excess return over the selected window.
  The vertical split is the median active share of this fund house. Returns are estimated from holdings, before fees and cash.
- **webdata.py:** everything that uses the internet. Each call has a timeout and a try/except, and TLS is always verified.
  - Logos come from Google or DuckDuckGo favicons. The company websites are listed in `assets/logo_domains.csv` (add rows to cover more names), and the logos are cached in `assets/logos/`.
  - The NIFTY 50 quote comes from `yfinance`, or from Yahoo's chart endpoint if yfinance isn't installed.
  - The news feeds are listed in `assets/feeds.json` and managed on the Data page.

## Explorer (the linked hub) and Compare

- **Explorer** (`?page=explore&fm=…&fund=…&sector=…&stock=…`) has four linked, clickable tables: Managers, Funds, Sectors and Stocks.
  - Clicking a row narrows the other three to what's connected; clicking it again clears it.
  - Columns are colour-coded: ▲ green = buying, beating or PL rating Buy; ▼ red = selling, lagging or PL rating Sell.
  - Above the tables: a verdict card (return, vs benchmark, net buying, the call) with a ₹100 chart, and a flow diagram (manager → fund → sector → stock, band width = weight, colour = buying or selling).
- **Compare** puts two managers, funds, sectors or stocks side by side on one shared ₹100 scale.
- **Layout rules:**
  - Every row of cards is a CSS grid with equal columns and equal heights.
  - Charts carry no free-floating text labels (hover and legends instead), so nothing overlaps.
  - Streamlit's own header is removed because it covered the tab buttons.

## Call sheet, portfolio maps and live prices

- **Call sheet** (Explorer, X-Ray, Deep-Dive): every PL-rated name in his book or his index, grouped by sector, with his weight vs the index, the PL rating, what to ask, and the one-liner of facts.
  - The ask follows fixed rules in `signals.ask_for` (PL rating × his position vs the index). Nothing is generated.
- **Portfolio map** (Explorer, X-Ray; the Market Map on the Command Centre):
  - Map or Table view, for all his funds or any single one.
  - Clicking a sector zooms in. Clicking a stock opens a panel below the map showing which of his funds hold it, how much, the PL rating, the ask, and the live price.
- **Live prices:** controlled by the "Live Market Sync" switch in the sidebar.
  - `assets/nse_symbols.csv` maps BB codes to NSE symbols. It was built once from Yahoo Finance search, keeping only listings whose name matches; edit it to add or fix a symbol.
  - Quotes come from Yahoo Finance (may lag the exchange), are cached for 60 seconds, and fall back to an OFFLINE badge.
  - "Upside at today's price" = target ÷ live price − 1.

## Broker update: aliases, benchmarks, Financials, talking points, Call Sheet, result season

**Tabs:** Command → **Call Sheet** → Compare → Explorer → X-Ray → Deep-Dive → Valuation → Data.

**Names and aliases (`assets/aliases.csv`).** Columns `kind, primary, aliases`; aliases are separated by `|` or `/`.
Every stock is automatically searchable by its name, short name, BB code, ticker and NSE symbol; your rows add more
(e.g. `stock, HDFC Bank Ltd., HDFC Bank | HDFCB IN | HDFC`). An alias that fits two companies is never guessed: it is
listed on the Data tab until a row picks the winner. When the index file and the fund file spell one company two
ways, the name the funds hold most recently wins. Sector rows pool sectors when the data loads.

**Financials.** Bank, Finance and Insurance are pooled into one sector, *Financials*, judged against Nifty Financial
Services. Active share is computed stock by stock, so it does not change. The P/E median in the talking points stays at
The ratings sheet's own sub-sector (Banks, Insurance, NBFC), so a bank is never compared with an insurer.

**Benchmarks.** Each fund is measured only against its own mandated index. The sidebar's *Benchmark* picker allows a
custom comparison; a gold banner then shows on every page. Benchmarks appear on the X-Ray header, the Who-to-call
cards, the Explorer fund table, the per-stock call table, Compare, the Call Sheet and the Data tab.

**Five talking points** (Deep-Dive and Call Sheet) are fixed f-strings over `pl_coverage.csv` and the holdings:
rating and target, P/E (FY26) vs the sub-sector median, ROE (FY27E), 1-month return (from the PL ratings sheet), and
over/underweight vs benchmark. A missing number says "not in the PL ratings".

**Call Sheet.** Left: a manager's AUM (disclosed funds only), funds and benchmarks, recent top buy and sell. Right: a
stock (search by any alias), live price, PL rating and target, the five points and the fund-by-fund
over/under. Below: **THE ASK**, one fixed sentence per rule (increase / build a position / reinforce / cut / no ask).
Link format: `?page=callsheet&manager=Jitendra%20Arora&stock=HDFCBANK`.

**Result season.** Drop `earnings_calendar.csv` (columns `Ticker, Date, Quarter`) in this folder or upload it on the
Data tab. Tickers may be BB codes, NSE symbols or names; dates `2026-12-15` or day-first `15/12/2026`. The Command
Centre lists results due in the next 3 / 7 / 14 days with the funds more than 0.5pp over or under, the PL rating, and
CALL TODAY (today/tomorrow), CALL THIS WEEK (≤3 days) or PREP. Rows that do not match are listed on the Data tab.

## Light theme, Company reports, and Call Sheet extras

**Theme.** The dashboard is light: `#F5F6FA` page, white cards, navy text, deep-gold accents. Colours live in
`ui/theme.py` (CSS + Plotly) and `.streamlit/config.toml` (Streamlit's own widgets and tables).

**Company reports → talking points.** Put company reports (PDF) in `reports/`, or upload them on the Data tab
under *Company reports*. Page 1 is read by fixed patterns (no AI) to pre-fill company, rating, target, CMP, date and
the headline (the largest-font line). You check and correct the form, then save; nothing is saved without that step.
Notes go to `assets/research_notes.csv` (newest per company wins; editable on the Data tab). When the sidebar switch
*Advanced → Use saved company reports* is on, a stock's Point 1, its PL rating card and THE ASK use the report's rating and
target, labelled with the report date, and a sixth line quotes the headline verbatim. Off = PL ratings sheet only.

**Call Sheet extras.** *Best asks for <manager>* (PL Buy/Accumulate names furthest under the index × upside; one click
loads a name), *Valuation vs sector peers* (P/E, P/B, ROE, upside against the largest names in the same sub-sector, with
the sub-sector median), and *Download call note* (a plain-text note of the five points and THE ASK).

## Live desk, number checks and the editorial redesign (14 Dec 2026)

**Always live.** There is no Live switch any more. The dashboard runs live from the moment it opens: the parts below refresh on their own, without a page reload.

| Part | Where | Refresh |
|---|---|---|
| Market tape: NIFTY 50, BANK NIFTY, SENSEX, Midcap, India VIX, USD/INR, US 10Y, Dollar index, Brent, Gold, Silver, S&P 500, NASDAQ | every page, under the tabs | 60 s |
| Market pulse: India, overnight, macro boards, NSE sector bars, one plain line on the open | Command Centre 01 | 60 s |
| The wire: headlines from the last 2 hours, plus overnight since the 15:30 close, tagged to themes and to the companies ICICI owns | Command Centre 02 | 2 min |
| Live in the book: today's biggest movers among ICICI's top holdings; alerts for 52-week extremes and names through the target | Command Centre 04 | 60 s |
| Live quote: CMP, day move, 52-week range, Sheet CMP and TP, upside at the live price | stock Deep-Dive, Call Sheet | 60 s |
| In the news now: headlines that name the stock or its sector | stock and sector Deep-Dive, Call Sheet | 5 min |

- **Sources.** Prices come from Yahoo Finance and may lag up to 15 minutes. After the close the quote reads LAST CLOSE.
- **Feeds.** News comes from the RSS feeds listed on the Data tab, where you can add, remove or reset them. They are saved to `assets/feeds.json`, and to GitHub when configured.
- **Defaults.** Mint, ET Markets, Business Standard, and two Google News searches (markets and policy; geopolitics, crude and the Fed).
- **Fallback.** Every network call is wrapped. If the internet is down, the ratings still show and each live panel says it is offline.

**Valuation labels.** Every multiple says which year it is and whether it is reported or estimated: "Trailing P/E (FY26A)" (actual reported), "Forward P/E (FY27E)" (ratings sheet estimate), and the same for P/B, EV/EBITDA, ROE, ROCE and EPS growth.
- A year counts as A(ctual) once results are out, 60 days after 31 March. The years are read from the coverage sheet, not hard-coded.
- When the ratings sheet forecasts a loss, the forward P/E reads "loss", not n/a, and the talking points say so (HPCL and BPCL for FY27E today).

**5 Things to Say on the Call.** This sits first on every stock page and Call Sheet, built from fixed templates over the sheet's numbers.
1. Rating, TP, upside and CMP.
2. Trailing P/E vs the sub-sector median, plus the forward P/E.
3. ROE, ROCE and EPS growth. ROCE is left out for banks, insurers, AMCs and financial services, where the sheet's near-zero ROCE would read as an error.
4. The 1-month return as of the PL ratings sheet date.
5. ICICI's positioning vs its own benchmarks.

A missing item says "not in the PL ratings".

**Number checks (Data tab).** These run on every load and list each problem rather than fixing it silently.
- Bloomberg codes are matched to their company. 10 wrong codes on the Vedanta demerger names and Clean Science were found and cleared.
- Sector spellings are checked.
- Fund weights are checked to sum to 95–101%.
- Stale disclosures are flagged. Multi Cap Growth last disclosed in Aug 2026.
- Benchmark sums are checked.
- Upside is checked against TP / CMP.
- Buy or Accumulate names priced above target are listed (27 today).
- Names forecast at a loss are listed.
- Duplicate rows are flagged.
- Live prices more than 15% away from the sheet's CMP are flagged.

**Look.** The design is an editorial ledger: ivory paper, charcoal ink, navy, bronze, emerald and crimson; Fraunces headlines, Plus Jakarta text, IBM Plex Mono numbers.
- Sections are numbered 01, 02 …
- A live dot appears only on data that is actually live.
- The Command Centre reads like a front page: the masthead, market pulse, the wire, who to call (with the Call of the Day), live in the book, result season, the skill matrix, and the market map (unchanged).

**Running it all day.** `Start dashboard.bat` starts the dashboard on this PC. It stays live while that window is open. To have it running without a PC on, host it on Streamlit Community Cloud from a GitHub repo.

## Top 5 asks, sources, macro alerts, corporate actions, motion (14 Dec 2026, evening)

**Top 5 to buy and to sell** (X-Ray, for one fund or all of a manager's funds via the Scope switch):
- **Buy** lists PL Buy/Accumulate names where they sit under their benchmark, ranked by gap (capped at 3pp) × upside.
- **Sell** lists PL Reduce/Sell names they hold, ranked by weight × downside. If there are fewer than five, overweight names trading past the target fill the list as **TRIM**.
- ICICI promoter-group names never appear.
- Every reason is tagged with its source:
  - **PL ratings sheet**: as published.
  - **Holdings**: ICICI's disclosures vs the fund's own benchmark.
  - **Our calc**: worked out here, e.g. the sub-sector median P/E.

**Cheaper or dearer is our comparison.** The sub-sector median is the median trailing P/E of every PL-rated name in the same sub-sector. Values within 2% of the median read "in line with". The Valuation Matrix and the 5 Things box both say this.

**Urgency score (0–100).**
- The score is 45% how much they traded, 20% new or exited names, and 35% the size of the Pitch (upside × gap on their top 5 PL-rated ideas).
- Each part is a rank among the managers.
- The Call of the Day card shows the three parts as bars, so the number can be checked.

**Skill matrix.** Each quadrant carries its name and what to pitch:
- **Stars**: above-median active share and beating the benchmark. Bring ideas that fit the bets already working.
- **Quiet Winners**: pitch higher-conviction ideas.
- **Stubborn**: challenge the biggest losing positions.
- **Passive & Lagging**: bring fresh ideas.

The dotted line is the fund house's median active share.

**Symbols and labels.** A sidebar panel explains every symbol and label: ▲ ▼ ◆, the diamonds, the four groups, urgency, active share, pp, FY A/E, TRIM, RESTRICTED, LAST CLOSE, and the three source tags.

**Macro alerts.**
- Headlines from the last 18 hours on RBI and rates, the Fed, crude, war and geopolitics, tariffs, the rupee, inflation and growth, policy and flows, metals, gold and the monsoon. They are linked to sectors by fixed keyword rules (`webdata.THEMES`).
- Each alert shows ICICI's average weight in those sectors vs the benchmarks, and the top three holdings there, PL rated or not.
- **Major** means the headline has a strong-move word (hike, cut, surge, crash, war, sanctions, record…). Major alerts appear as a banner on every page; the Command Centre lists all of them.
- Nothing is labelled good or bad.
- Google News items show the real publisher (Reuters, Bloomberg…), not news.google.com.

**Corporate actions** (stock Deep-Dive, Call Sheet):
- Dividends and splits/bonus issues for the last 3 years come from exchange records republished by Yahoo Finance. A bonus shows as a split ratio, new : old shares.
- Deal, demerger, buyback, IPO and results headlines that name the company are tagged from the feeds.

**Speed.**
- Fund positions, flow summaries, sector picks and the Explorer columns are cached per window. `datastore.save()` clears every cache, so an edit never shows stale numbers.
- The Data tab fetches its feeds in parallel.
- Most tabs now switch in under a second once warm.

**Motion** (`ui/fx.js`, CSS in `ui/theme.py` §13): a sliding tab indicator, pages that slide in from the side of the tab clicked, numbers that count up the first time they appear, a pointer spotlight and lift on cards, magnetic primary buttons, and a press feedback on buttons. All of it is interruptible transitions, and it is all off under the system's reduce-motion setting.

## NSE data: results dates, announced corporate actions, IPOs

Three NSE feeds are read every 3 hours (`webdata.nse_results`, `nse_corp_actions` and `nse_ipos`). Each falls back quietly if NSE refuses or is offline. BSE blocks automated requests, so it is not used.

- **Result Season** fills itself from NSE's board-meeting calendar: every upcoming "Financial Results" meeting for a company ICICI holds. Each row is marked NSE or calendar file. `earnings_calendar.csv` still works as an addition or backup; when both list the same company and date, the file's row is kept. The window can now go to 30 or 45 days, because results meetings are usually announced weeks ahead.
- **Corporate actions** on stock pages and the Call Sheet add NSE's announced actions (dividend, split, bonus, buyback, rights) with ex-date and record date, above the past dividends and splits from Yahoo.
- **IPOs** on the Command Centre list issues open now and coming up, with dates, price band and main board vs SME. No view is given on any issue.

## Why switching tabs no longer waits on the internet

Every live fetch goes through `webdata.live()`: prices, news, NSE data, corporate events and logos. It works as stale-while-revalidate:
- A fresh value comes back at once.
- A stale value also comes back at once, while one background thread fetches the new one.
- Only the very first fetch after a server start waits, and for at most 2.5–4 s.

The store is shared by every browser tab and session on the server, so ten open tabs cost one fetch, not ten. `webdata.prewarm()` starts every fetch when the app opens. Logos download in the background, with a monogram until they arrive. Headline-to-company matching is cached per set of headlines.

Measured in Chrome, switching through all 8 tabs:

| State | Slowest tab |
|---|---|
| Cold | 4.6 s |
| Warm | 3.0 s |
| After the prices expire | 2.2 s |

Before this change, a page could wait 30–40 s behind expired price and news fetches.

## November 2026 data, data fixes, method page

- **Nov 2026 holdings** came from `ICICI Pru Nov 2026.xlsx`. All 24 funds were loaded, 3,107 rows dated 30-11-2026.
  - Each sheet was matched to its fund by holdings overlap with October (92–95% each, one-to-one), and each fund's total matches the sheet's "Total" line.
  - Six sheets in the workbook are old 2020 snapshots and were skipped: "Pension RICH Fund ", "Maximiser Fund V", "Flexi Growth Fund IV", "Flexi Growth Fund", "Health Flexi Growth Fund ", "Pension Dynamic P E Fund".
- **Nov benchmark:** the workbook has no index weights, so Nov active weights use the 30 Oct 2026 index snapshot. Number checks lists this.
- **Nov stock returns** (used to tell trades from price moves) come from Yahoo adjusted closes, 30 Oct → 30 Nov, saved in `assets/price_returns.csv`. 287 of 295 names are priced. NIFTY rose 13.4% that month, so raw weight changes would have looked like heavy buying.
- **Fixed: Multi Cap Growth Fund, Oct 2026.** Its 179 rows carried running dates (31-10-2026, 01-11-2026 … 27-04-2027) and were re-dated 30-10-2026.
- **Fixed: dates in mixed formats.** The file mixes `30-10-2026`, `30-Sep-2025` and `30-Oct-26`, and a single inferred format had silently dropped 1,575 benchmark rows. The lost rows included NIFTY 500 for Oct 2026 and NIFTY 50 / Midcap 100 / NIFTY100 ESG / BSE 100 for mid-2025. Every date is now read in its own format, in the engine, the upload pipeline and the Data tab.
- **Still missing from the source:** Jan 2026 and Sep 2026 for every fund, and Jun 2026 for Flexi Growth Fund IV. Number checks shows these.
- **Data tab → How every number is worked out** lists every metric with its formula, source and thresholds.
- **Macro watch** appears under every PL rating (stock pages, Call Sheet) and as a chip on the Top 5 cards. It covers macro headlines from the last 48h tied to the stock's sector or naming it, and flags those newer than the PL ratings file. It gives no view on whether a headline helps or hurts.
- **Corporate actions** are now titled with the company and BB code. Each row shows the date, company and tickers, action, detail and source. The block re-checks every 15s while NSE or Yahoo is still loading. An action with no ex-date yet is shown, not dropped. Headlines carry their publish time.

## December 2026 additions

**Units.** Every gap and difference is in basis points (bps). 100 bps = 1 percentage point.

**Every chart has a table.** Each chart has Chart and Table tabs. The table reads straight off the chart's own data, and each one has a CSV download.

**Manager X-Ray → Over time.** This is per fund and never averaged across funds. Pick one fund, or "Every fund side by side".

| View | What it shows |
|---|---|
| Sectors over time | Heatmap of sector gap vs the fund's benchmark (bps) for each month. Lines for the six biggest bets. Trend table: first, latest, change, lowest, highest, months over and under, and building / cutting / steady. |
| Stocks over time | Heatmap for the 25 biggest stock bets. A picker shows any one stock's fund weight against index weight. |
| What each bet earned | Active contribution = (fund wt − index wt at the start of the month) × (stock return − benchmark return). Shown by sector per month, and as best and worst stocks. |
| Fund vs benchmark | Monthly holdings-based return of the fund and its benchmark, the excess in bps, and active share. |
| Every fund | Excess bps heatmap per fund, active-share lines, and each fund's sector gaps for the latest month. |

Months missing from the ICICI files (Jan 2026, Sep 2026) are bridged by one two-month period. November 2026 prices come from `assets/price_returns.csv` (Yahoo adjusted close, 373 of 598 names; the unpriced ones are 0.7% of an average book).

**ICICI factsheet.** These come from the workbook's Summary sheet and each fund's own sheet:
- AUM (₹ mn), equity and debt % this month and last, and the benchmark name as ICICI writes it, in `assets/fund_factsheet.csv`.
- The fund's Top 10 sectors (NIC classes), in `assets/fund_top_sectors.csv`.

They appear on the X-Ray, and on the Data tab for every fund.

**Market map.** The default colour is over or underweight vs the index, in bps, and every tile is labelled.

**Mid-cap mandate.** A fund whose benchmark is a midcap index is pitched only names that are mid cap or in that index. A buy outside that range is shown as "Outside mandate" and left out of the top 5 and the pitch ideas. Sells and trims on names it already holds stay. Smallcap mandates work the same way.

**Stock Deep-Dive.**
- *Numbers, every year.* FY24A to FY29E for every per-year column in `pl_coverage.csv`: revenue, EBITDA, PAT, EPS, EPS growth, BV, ROE, ROCE, P/E, P/BV, EV/EBITDA, EV/Sales, EV and market cap. It also shows the 1/3/6/12-month absolute and relative returns.
- *News, week by week.* Google News search over 1, 3, 6 or 12 months, grouped Monday to Sunday, oldest week first (switchable).

**Valuation Matrix → Every year, every name.** Pick one metric to see FY24 to FY29 for all companies. You can download the whole PL ratings sheet with all columns.

**Rating updates.**
- "＋ Add rating update" sits at the top of the sidebar, on every stock page and on the Data tab.
- Updates are saved to `assets/research_notes.csv` and replace the coverage sheet's call until a newer sheet is loaded.

**Result season.**
- Upcoming dates come from BSE's forthcoming-results list first, with NSE's board-meeting calendar filling in. Each row is tagged with its exchange.
- "Last year's result season" lists the held names that reported in the same weeks a year earlier (NSE event calendar).
- Every exchange call is wrapped. Offline means an empty list, never a crash.

**The whole BSE 500.** All 500 constituents are included, whether or not any fund holds them and whether or not PL rated them. They come from the workbook's latest `S&P Bse 500` weights (31 Aug 2026).
- *Valuation Matrix → The whole BSE 500.* A map sized by index weight and coloured by status (held and covered / held only / PL rated only / neither), with a filterable table and a jump to any name.
- *Deep-Dive.* The picker covers every BSE 500 name, every ICICI holding and PL ratings (559 companies). A name no fund holds is marked as such.

## Every listed company and search everywhere

**Every NSE-listed company (`assets/universe.csv`, built by `py build_universe.py`).** 2,651 companies, each from three sources:
- NSE's equity list: symbol, name, ISIN, listing date.
- niftyindices.com: NSE's industry and index membership (Total Market, Microcap 250, NIFTY 500).
- Yahoo Finance's company profile: industry and the first two sentences of the business description.

A company the dashboard already knows keeps its dashboard sector. Any other company gets the dashboard sector that most companies in its industry already sit in. Rerun the script to refresh; it keeps what it already has.

**Search.**
- The search under the tabs covers every sector and every listed company and jumps straight to its page.
- The Deep-Dive pickers search everything.
- The market map's sector and stock pickers are type-to-search.
- Every chart table with more than 12 rows has its own search box.

**Every listed company in a sector.** Shown on each sector page, and below the market map when you click a sector. It is searchable, with filters (held by ICICI / PL rated / neither) and a short description of each company. A company no ICICI file or PL ratings sheet carries gets its own page: what it is, its price, news by week, and its peers.

**Result season.** Fully automatic: BSE → NSE event calendar → NSE board-meeting filings → Yahoo Finance → last year's date, refreshed in the background, each row labelled with its source.

## Over time (Manager X-Ray)

One control bar drives all five tabs for the fund picked in the pills:

- **Period:** 1M, 3M, 6M, 1Y, all on file, or Custom (any from → to month-end). This is the section's own period, separate from the sidebar timeline.
- **Find sectors or stocks:** a type-ahead box. Matches drop down as you type, and you can pick several. What you pick moves to the top of every heatmap and stays bright while everything else fades. It is also drawn as connected month-by-month lines.
- **Key:** what the benchmark is, what gap means, and what green/red mean (overweight/underweight on the gap charts, profit/loss on the earned charts).
- **How it did over time:** ₹100 at the start of the period in each searched stock and its sector (index-weighted inside the benchmark), the fund, the benchmark, and the manager's funds on average. Missing prices show as gaps, never guesses.

Tabs:
- **Sectors over time / Stocks over time:** every sector and every stock, gap vs benchmark per month.
- **Did the bets pay off?** Each bet's average gap (x) against its profit/loss (y). Searched names get their month-by-month path, plus a running profit/loss line.
- **What each bet earned:** profit/loss per month for every sector and every stock.
- **Fund vs benchmark:** ₹100 growth, and a bar for each month's profit or loss.

Every chart says how it is measured:
- **gap** = fund weight − benchmark weight, at month-end, in bps;
- **profit/loss** = Σ over months of the gap at the month's start × (stock return − benchmark return that month);
- returns are rebuilt from the disclosed holdings: before fees, no trading within a month.

The **portfolio search** under the X-Ray pickers (and in the Explorer once a manager is picked) opens any sector or stock in that manager's funds in place.

## Find on this chart, whole-pool market map

- **Find on this chart:** every chart with six or more rows, lines or labelled points has a type-ahead box on its Chart side. Pick names and they stay bright while the rest fade (heatmap rows, bars, lines, scatter points). The Table side keeps its own search.
- **Every line:** the month-by-month line charts in X-Ray → Over time draw every sector and every stock, biggest bet at the end of the period first, not the top few. Past twelve lines the legend becomes a scrolling column.
- **Market map → Show** (Command Centre, Explorer, X-Ray; whole house or any one fund):
  - *What they hold*;
  - *+ rest of the benchmark*: every company in the funds' benchmarks they don't hold, tile = index weight;
  - *+ every listed company*: also every NSE-listed company in each sector, held by nobody and in no benchmark, as small grey tiles. Click one to open its page.

  The map's finder searches everything on the map. Tiles coloured by over/underweight are now captioned that way (the caption used to say bought/sold).

## SBI Life (multi-provider extension, Dec 2026)

Source: SBI Life's monthly ULIP newsletters, linked from the download centre on sbilife.co.in.
Nothing is estimated. A figure a newsletter does not print is stored as null and logged.

### Refresh

    py scripts/refresh.py --provider sbi              # monthly: newest newsletter only
    py scripts/refresh.py --provider sbi --backfill   # every month in the archive (skips months already parsed)
    py scripts/refresh.py --provider sbi --reparse    # re-read PDFs on disk after a parser change, no network
    py scripts/refresh.py --provider icici            # ICICI fund universe -> data/icici/fund_universe.json

Running any of these twice gives the same data. A month is parsed again only when its PDF hash changes.
Newsletter URLs are not hard-coded. The crawler starts at the newsletter link on SBI Life's home page,
reads the financial-year selector on that page and lists every year. When a month has a "revised"
upload, that copy wins. Offline, it falls back to the last saved list.

### Where things live

    providers/sbi_life.py          discovery, PDF parsing (three layouts), checks, SQLite writer
    providers/icici_pru.py         ICICI fund universe (site refuses automated access; logged, not bypassed)
    sbi_view.py                    landing page + SBI Life view (session keys sbi_*, cache keyed on the DB file)
    scripts/refresh.py             the refresh / backfill command
    data/sbi/sources.json          every PDF found: URL, year, kind, confidence
    data/sbi/<YYYY-MM>/raw/        the newsletter PDF (git-ignored: *.pdf)
    data/sbi/<YYYY-MM>/normalized.json   one record per fund + the product -> fund matrix
    data/sbi/warnings/<YYYY-MM>.log      every null, NA, mismatch and flag for that month
    data/sbi/timeseries.sqlite     all months: fund_month, asset_mix, returns, holdings, sectors, managers, products
                                   (git-ignored; built from the normalized JSON on first run or by any refresh)
    tests/test_providers.py        golden Nov 2026 Equity Fund fixture + parser, flags, storage, cap-curve tests
    tests/test_app_providers.py    landing / SBI / ICICI render checks

### What each newsletter era publishes

| Issues | Per fund |
| --- | --- |
| 2010 to 2016 | mandate min/max, actual asset mix (2010-11: mandate only), returns (FY to date, 1-5Y, since launch), benchmark, launch date. No holdings, managers, NAV or per-fund AUM. Before Aug 2013 no SFIN is printed: those funds are joined to their later SFIN by exact name (`sfin_source = matched by name`). |
| 2017 to 2018 | adds fund managers, AUM, NAV, launch date, risk profile, modified duration |
| 2019 on | adds top 10 holdings per asset class + Others, top 10 sectors + Others, product matrix |

### Definitions shown in the app

- **Top 10 disclosed; Others aggregated.** Only the ten largest holdings per asset class are named.
  There is no full portfolio, so the app never shows an over/underweight against an index.
- **Month-on-month change:** this month's disclosed weight minus last month's, in pp. A name entering or
  leaving the top 10 is marked as such, with no number.
- **Mandate position:** actual allocation against the fund's own min-max band. A value outside the band is flagged.
- **Top-10 concentration:** the ten named equity weights (SBI Group equity excluded) as a share of equity.
- **Excess return:** fund minus benchmark, as printed (1Y and under absolute, longer periods CAGR).
- **Classification:** decided by mandate, not by name. Pure Equity: equity minimum 60% or more. Hybrid: equity
  allowed up to 20% or more, minimum under 60%. Money Market, Debt, Other (discontinued-policy funds),
  Unclassified (no mandate table). Default view: Pure Equity + Hybrid.
- **Status:** open when the fund is ticked under at least one product in the issue's product table.
  Closed (existing policies only) when it is not.
- **Managers:** every named manager is shown side by side. The newsletter never says how co-managers split
  a fund, so the app shows "co-managed; split not disclosed".
- **SBI Group flags:** SBI Group equity (State Bank of India, SBI Cards and so on) held by an SBI Group insurer
  is shown with a related-party flag, excluded from every calculation, and logged. SBI Group mutual funds or
  debt are flagged for information only.

### Cap curve fix (both providers)

`data.cap_curve` now always returns Large -> Mid -> Small -> Unlisted in that order, with 0 for a missing
bucket. It used to keep the input order and drop empty buckets. The X-Ray donut uses it. Unit test:
`CapCurve` in `tests/test_providers.py` (shuffled input, missing buckets, fewer than three buckets).

### Library note

The brief listed React libraries (react-query, zustand, Recharts, better-sqlite3, pdfjs, fuse.js). This app
is Python and Streamlit, so the same jobs use what is already in the stack: `st.cache_data` per provider
and database version, `st.session_state` keys scoped per provider, stdlib `sqlite3` with indexes,
`pdfplumber`, Plotly, and Streamlit's type-ahead selectboxes for search.

## The desk on the home screen (22 Dec 2026)

Everything added by hand each week now sits on the home screen, under the two house cards (`landing.py`, logic in `desk.py`).

- **PL ratings this week.** Add a Buy / Accumulate / Hold / Reduce / Sell with target, date and a line on why. Saved to
  `assets/calls_log.csv` and also to `assets/research_notes.csv`, so every page of both houses uses it. The same call
  twice is kept once. A changed call for the same company on the same day replaces the old one.
- **Pitch today?** Every PL rating, on the home screen and on every stock page and Call Sheet, carries a live verdict,
  re-checked every minute with its reasons: ✓ pitch today, ◆ with care, ✕ hold off today. Fixed rules
  (`desk.pitch_check`). For a Buy/Accumulate call it says hold off on a major macro headline in the last 24h
  on the stock or its sector, the stock down 3%+, NIFTY down 1.5%+ or VIX up 8%+. It says with care on any other macro
  headline on the sector, the stock down 1.5–3%, its sector index down 1.5%+, NIFTY down 0.8%+, or the price already past the target.
  For Reduce/Sell it reads the other way.
- **Equity reports.** Upload a PDF and you get 5 points to pitch. Each point opens to show what to say, web and Google
  News links, and the latest related headlines right there. With `ANTHROPIC_API_KEY` in `.streamlit/secrets.toml` the
  points come from Claude (`ANTHROPIC_MODEL` overrides the model). Without it, the five sentences with the most figures
  and pitch words are picked, word for word. The same file uploaded twice is kept once (matched by content). Stored in
  `assets/equity_reports.json` and `reports/desk/`.
- **What was updated.** For each house: its months on file and when each was added. Below that, an activity feed of every
  month, call and report added (`assets/update_log.csv`). A month that is due but missing gets flagged.

**Holdings months**
- **ICICI**: upload on the ICICI Data page (or via "Add an ICICI month →" on the home screen). iciciprulife.com
  refuses automated downloads (HTTP 403), so ICICI months, quarter-ends included, are uploaded.
- **SBI**: never uploaded. "Fetch SBI Life months now" (home screen or SBI Data page) runs the existing pipeline in the
  background: newsletter, then the per-fund portfolio PDFs not on disk, then a rebuild of `sbi_data.csv`.
- **Column titles that differ** ("Fund Name", "% to AUM", "Bloomberg Code", a title row above the table, typos) are matched
  by `engine.align_headers`, and every non-exact match is listed before you save.
- **The same month twice**: an identical upload is skipped (kept once). An upload with different numbers for a month
  already on file replaces that month's rows for those funds; the old rows stay in `backups/`.
- **Each house saves only to its own file.** `datastore` writes `icici_data.csv` or `sbi_data.csv` for the house you are
  in. Before this change the Data page always wrote `icici_data.csv`.

**Clock.** Every time shown on screen ticks in the browser each second, so it never sits at the time of the last redraw.
The live panels refresh themselves as before, so you never need to reload (and lose a half-filled form).

## Invesco Mutual Fund, the third house (22 Dec 2026)

`?provider=invesco`. Same app, same engine and the same pages as ICICI Pru Life and SBI Life, on its own files:
`invesco_data.csv` (pure equity schemes, the default) and `invesco_hybrid.csv` (adds the hybrid schemes' equity sleeves;
the sidebar's "Include hybrid schemes" toggle switches to it, with its own cache key). Arbitrage, debt, liquid, index funds,
ETFs and fund-of-funds are never included.

Sources, all from invescomutualfund.com's public content API (`/api/default/...`), stored under `data/invesco/<YYYY-MM>/raw/`:
* the full monthly portfolio of every scheme (every holding with ISIN and % of net assets): the holdings
* the month's factsheet PDF: every fund manager (joint and co-managers, role, managing since), AUM, AAUM, benchmark,
  expense ratios, riskometer, and the 3 links under "Additional Information pertaining to Portfolio of the scheme"

`normalized.json` per month joins the two. `py -m providers.invesco --start 2025-04` fetches what is not on disk (files
already there are skipped, a re-published file replaces the old one); `py -m providers.invesco_holdings` rebuilds the
csv files plus `data/invesco/fund_factsheet.csv`, `fund_managers.csv`, `portfolio_links.csv`, `fund_benchmark.json`,
`data_gaps.csv` (months before a scheme's launch are not gaps) and `warnings/holdings_build.log`. The Data page and the
home screen have a "Fetch Invesco months" button that does both in the background; SBI's and Invesco's fetch jobs are separate.

Known limit: Invesco's archive links equity portfolios to a month only from January 2026. The 2025 equity files exist on
the site under undated names; they are not guessed into months. 2025 carries the hybrid schemes only.

ICICI Pru Life direct fetch: iciciprulife.com and icicilife.com answer every automated request, robots.txt included,
with HTTP 403. The dashboard does not work around that; ICICI stays on monthly workbook upload.

### Fund manager names

Names come from AMFI's scheme summary documents. `assets/manager_history.csv` covers what those miss: past managers, a fund's
earlier name, and schemes whose AMFI file is blank. Every row has its months and a source URL. A month nobody publishes a name for
stays "manager not parsed"; five ICICI Pension schemes are in that state. `data/<id>/amfi_roster.csv` lists the managers of houses
whose holdings are not in yet.

## Every other mutual fund: one standard adapter (22 Dec 2026)

SEBI makes every AMC publish a monthly portfolio of every scheme in the same layout (instrument, ISIN, industry,
quantity, market value, % to NAV). AMFI lists each AMC's disclosure page; that list is saved in
`data/amfi/amc_disclosure_pages.json` (59 AMCs). So one adapter, `providers/amc.py`, reads them all:

1. resolve the AMC's monthly-portfolio page from AMFI's list (robots.txt read first)
2. find the monthly workbook links on it; a link's month comes from its file name (`30-Nov-26`, `November 2026`,
   `december-31-2023`, `31122013`). When a month has no file named as a portfolio, scheme-named workbooks
   (`Helios-Flexi-Cap-Fund-28th-February-2026.xlsx`) are taken; performance, AUM, dashboard, voting, overlap and daily
   files never are
3. read every sheet: scheme name, as-on date, Indian equity rows (ISIN `IN…`), weights (fractions become %).
   Foreign equity blocks are left out of the Indian book. `$0.00%` rows (under 0.01%, usually hedged) are left out
4. classify: Equity | Hybrid | Passive | Arbitrage | Debt | International. A scheme named like equity whose benchmark
   is a debt index, or that holds no equity, is Debt; a "conservative hybrid" under 35% equity is Debt
5. store `data/<id>/<YYYY-MM>/raw/` + `normalized.json` + `warnings/`; `<id>_data.csv` (equity) and `<id>_hybrid.csv`
   (equity + hybrid) are built by the same builder as Invesco

A scheme renamed by SEBI recategorisation (Nippon "Growth Fund" became "Growth Mid Cap Fund") is found from its
holdings: a name that stops while a new one starts the next month with at least 60% of the same weight is one fund.

Fund managers are not in the portfolio workbooks, so these houses show `<fund> · manager not parsed` until each
house's factsheet is read. Nothing is guessed.

    py -m providers.amc --amc nippon --start 2025-04            # one house; files already on disk are skipped

| House | Since | Notes |
|---|---|---|
| Nippon India MF | Apr 2025 | one workbook, one sheet per scheme |
| DSP MF | May 2025 | zip per month; the Apr 2025 zip holds only debt and FoF files |
| PPFAS MF | Apr 2025 | one workbook per scheme; foreign equity left out |
| Union MF | Apr 2025 | one workbook per scheme |
| Groww MF | Apr 2025 | |
| Helios MF | Apr 2025 | |
| Old Bridge MF | Apr 2025 | no portfolio published for Aug 2025 or Jun 2026 |
| Shriram MF | Apr 2026 | the page lists only the last 8 months |

Adding a house is one entry in `providers/amc_registry.py`; the registry, home page, search, fetch button and Data
page pick it up once `<id>_data.csv` exists.

Twelve more houses were added on 22 Dec 2026 by reading each page's own public file list (`providers/amc_listers.py`).
Houses that still have no holdings are in the registry with the reason (`why`). None of the refusals is worked around.

### Houses added on 26 Dec 2026

| Houses | What they publish | Months |
|---|---|---|
| Edelweiss MF, TRUST MF, JM Financial MF, Navi MF | full monthly portfolio | up to 20 (Navi 17) |
| Kotak MF | full monthly portfolio, behind a captcha a person solves (`--with-me`) | from May 2026: its site's page of older files times out |
| SBI, HDFC, UTI and LIC pension funds | full monthly portfolio (UTI: `--with-me`) | up to 20 |
| Axis, DSP, Aditya Birla and Tata pension funds | full monthly portfolio | Axis and DSP 20, Aditya Birla 8, Tata 1 (its list of older files does not load) |
| Aditya Birla Sun Life Insurance, IndiaFirst Life | every share, in the annexure of a PDF factsheet | up to 20 |
| Mahindra Manulife MF | full monthly portfolio, opened by a person | from May 2026 |
| Bandhan Life | every share, in its monthly "Indepth" PDF (Public Disclosure, Investment Details), downloaded by a person and read with `providers/insurer_pdf.py` | from May 2026 |
| Bajaj Life, HDFC Life, Axis Max Life, PNB MetLife, Kotak Life, Canara HSBC Life, Aviva Life, Bharti AXA Life, Generali Central Life | the largest holdings of each fund, in a PDF factsheet (`providers/insurer_pdf.py`) | latest only |
| Alchemy PMS | the top 10 of seven strategies; like every PMS it stays on this computer | latest only |
| Abakkus PMS, Itus PMS | the top 10 of three strategies and of one, from the managers' own factsheets; stay on this computer | latest only |
| SVAN PMS | the top 5 of its Velocity strategy, from its own factsheet; stays on this computer | latest only |
| Quest AIF | every share of three AIFs, from its quarterly newsletters (its terms allow personal use only, so it stays on this computer) | quarter-ends since Sep 2025 (Jun 2025 was not published) |

**Largest holdings only.** Registry flag `partial`. A share missing from such a list may still be held, so the house keeps one month (no buys or
sells are inferred), its card and pages say so, and compliance with the mandate is not judged. A fund is left out unless its named shares and its
'Others' line add up to the equity total printed beside them. In four Generali funds a chart covers one or two weights: those shares are named in the
collector's log and their weight stays in 'not itemised'.

**IndiaFirst Life** puts about a tenth of its equity in bank ETFs, printed without an ISIN. They stay in 'not itemised'.

**Fund managers.** Mutual funds: AMFI's scheme summary documents. Insurers, Alchemy, Abakkus, Itus and Quest: the factsheet. SVAN: the principal officer in its SEBI disclosure document. Pension funds: `assets/manager_history.csv`, from each
fund's own scheme documents. Those name a manager for the newer schemes only; for the others the house's equity head or team is shown, and the Role
column says that no manager is published for the scheme. For Axis and Tata pension funds only the
chief investment officer is public, and is shown as that. The documents carry no start dates, so today's names stand against earlier months too.

**Still by hand.** Mahindra Manulife MF and Bandhan Life (robots.txt closes their listing pages, so each new month is opened by a person), Tata AIA (robots.txt forbids it), Kotak Pension (its page fails even after the captcha), and the PMS and
AIF managers who report holdings to their own investors only. Checked on 26 Dec 2026: Buoyant and Fyers name five shares without weights, SageOne and 3P
print only how concentrated they are, the rest show none. PMS AIF Club and Wealthnorth do list some, but their terms forbid collecting it. `py scripts/collect_blocked.py --open-manual` opens the pages; Add Excel takes the file.

`data/trust/reverse_api/api_client.py` is TRUST MF's public file list as a small client, made with Reverse API Engineer. The browser recording beside it stays local.

### Adding a sheet by hand

The home page lists every house with no data under "No data yet", on the same card, with **Add Excel sheet**. It takes the
monthly portfolio workbook as downloaded, or the sample table (Fund, Month, Company, Weight %; ISIN, Industry and
Manager optional). `providers/upload.py` checks the whole file first and refuses it with the reason if anything is
unclear; a failed import leaves the house as it was. Files go to `inbox/<id>/` and stay on that computer. PMS and AIF
output is in `.gitignore`, because those holdings are private.

## Mandates: what each scheme may be asked about

`mandates.py` holds the rules and has no Streamlit in it. `scripts/mandates.py` writes, per house, `mandates.json` (one
profile per scheme), `ratings.csv` (one row per scheme per month) and `manager_ratings.csv` (one row per manager per
mandate, never blended). They are reworked in the background whenever a house's holdings change.

- every ask goes through `mandates.fit()`; in a view of several funds a stock is averaged only over the funds that may
  own it. A held stock no fund may own is under "Drift / review" with the reason, never an ask
- caps come from AMFI's list (`py scripts/cap_list.py`), which AMFI publishes every six months, not monthly
- a cap or theme floor fails only when the disclosed book proves it; cash and futures are not in these files, so a gap
  they could cover is a warning
- themes are judged on the dashboard's sector tags. Defence, MNC, ESG and similar cannot be, so there only names already
  held or in the benchmark are asked about
- SEBI's cap floors do not bind ULIP funds; for insurers they are a yardstick, and the insurer's own group is never an ask

    py scripts/mandates.py              # every house; add ids for some

### Rendering, as houses are added

- `webdata.link_headline` matched every headline with one regex per alias per company: thousands of patterns, past
  Python's regex cache, so recompiled for each headline (~0.4 s each, growing with every house). It now builds an
  alias index once per name book and checks only word starts: same rule, same results on 207 test headlines,
  ~400x faster.
- `aliases.canon_sector` is memoized (273k calls on a cold start, a few dozen distinct values).
- The home page's "What was updated" reads each house's months once per file change (it read every csv on every
  rerun), draws them as light HTML tables instead of one data grid per house, and polls a house's fetch only while
  that fetch runs.
- Invesco factsheets up to Sep 2026 use an older layout; its managers are now read too (they were "Not disclosed").

## Benchmarks, prices, checks and the home page (23 Dec 2026)

### Which benchmark each fund is measured against

`benchmarks.py` reads the official (tier 1) benchmark of every scheme from AMFI's fund performance page
(`scripts/amfi_performance.py` saves it to `assets/amfi_performance.csv`). A sector or thematic fund is measured against its
own sector index. Where that page has nothing, the house's own monthly file is used, then the scheme document filed with AMFI
(`data/<house>/filed_benchmarks.json`). The page is overruled only when the other two agree with each other against it.
Each fund is one of four kinds, shown on its X-Ray page and in Data > Benchmarks with the reason and source:

| Kind | Meaning |
|---|---|
| exact | measured against the official index itself (a few, such as Multicap 50:25:25, put together from their published recipe) |
| near | the official index's own weights are not on file, so its closest twin is used |
| equity leg | a hybrid: the stock part of the official blend, scaled to its share |
| stand-in | the official index's weights are not published anywhere we can read, so a close one is used; no call is made from it |

Index weights come from index funds and ETFs, which must publish their whole portfolio every month
(`scripts/index_weights.py`; median across the funds that track one index). `assets/index_sources.csv` lists the funds behind each.

### Prices, valuations and checks

- `scripts/month_prices.py`: real month-end closes, adjusted for splits and dividends. A stock that *opens* more than 25% from its
  last close was split or demerged, and that day counts as no change (`assets/price_breaks.csv`). A crash during the day is kept.
- `scripts/forward_valuation.py`: consensus forward P/E for every listed company that has one. The ratings sheet's estimate wins where it has one.
- `scripts/verify.py`: compares a year of our index and fund returns with AMFI's official ones and checks that every book adds up.
  Results are in `assets/verification.csv` and on the Data page.
- The workbook reader reports an equity row it cannot identify instead of skipping it.
- A published list that stops early (`data/<house>/data_gaps.csv`) never produces a "new" or "exit" for a stock missing from it.
- A diversified fund is never asked to go above 10% in one stock.

### Home page

`landing.py` draws it, `who.py` does the cross-house arithmetic from `data/<house>/ratings_book.csv.gz` (written by
`scripts/mandates.py`). Views: Fund houses, Who to call (a stock or a sector: who is overweight and underweight, in rupees),
Managers, Result season, What changed, Markets, Ratings desk. Every house has the same two buttons: **Fetch months** and **Add Excel**.

### Result season, every house

`season.py`, on the home page. For the next 7 to 45 days: every held company that reports, who holds it against the benchmark, and
who to call first; the same house by house; and the dates on which the listed fund houses (or the listed company that owns them)
report themselves. The calendar is `webdata.results_calendar`, shared with the Result season block inside each house:

1. the company's own date from the exchange (BSE refuses scripts, so in practice NSE's two lists);
2. Yahoo Finance's date. It has one for about half the companies, and most are its own estimates;
3. the weekday the company reported on a year ago.

Only the first kind is shown as announced. Checked on 23 Dec 2026 against the dates NSE already had: Yahoo was a median of 1 day out
(21 companies), last year's date 2 days (33 companies). A Yahoo estimate more than 10 days from last year's date says so. A company that
has already reported in the same calendar quarter is not expected again, and a date in the first days of a quarter or past the filing
deadline is not used as last year's (a company that listed in December files its September quarter around New Year).

### One ticker, one company

ICICI's May 2026 workbook had rows out of step, which filed Restaurant Brands Asia as Vedanta Aluminium and Quess as Vedanta Power. The
code tables learned the wrong pairs, so every house's Vedanta Aluminium carried the PL rating on Restaurant Brands.
`engine.mend_source_rows` now puts such rows right from the row's own source name before anything reads them (it also brings back Flexi
Growth Fund IV's June 2026 book, whose company column is blank), and `tests/test_season.py` fails if a code ever belongs to two companies.

### One book, one name, one code (24 Dec 2026)

Every holding of the last three months was matched to its printed ISIN, and every fund-month was added up. What was wrong, and the rule now:

- **A book counted twice.** Half-yearly files print a scheme again under another spelling, and Samco's and Shriram's March 2026 books were
  added to themselves. `amc.one_book` keeps one portfolio per fund and month.
- **One company, two codes.** Files carry old codes (`LTIM IN`, `JSP IN`) and the PL ratings sheet the new ones, so the rating reached Jindal Steel,
  KPIL, PVR Inox, GE Vernova and Westlife in some houses and not in others. `scripts/company_names.py` now gives each company one code, the
  ratings sheet's own when it has one, and `engine.one_name` applies it whatever the file printed.
- **A code only for stocks the house had held.** A stock a house never owned had no BB code there, so it lost its PL rating and could not
  come up as "PL rating Buy, they own none". `data.company_bb` now also reads the index rows and the shared name table.
- **Companies NSE does not list** (NSE itself, REITs, InvITs) are joined by ISIN in `scripts/company_names.py`; they had up to four names.
- **A printed name that contradicts its ISIN** loses to the ISIN (`invesco_holdings.match`). HEG is the one exception: its old ISIN kept
  the old name until the October 2026 split.
- **Two funds with almost no stocks** (a dynamic term fund, a retirement "50s plan") were classed as equity and are now left out as debt.

`scripts/verify.py` reports any fund-month above 102%, and any under 5% that is not a new fund's first.

### Ten calls, my calls, big deals and the month log (24 Dec 2026)

- **Ten calls for today** (Who to call, `morning.py`): `who.best_calls` decides what a call is; this orders them by what happened. The reasons
  are dated facts: the PL rating changed in the last ten days, results within a week, a 3% move, a block deal by another institution, or the
  fund trading the other way last month. One call a house, a stock at most twice. A call logged in the last two weeks, or already answered
  by a block deal of at least half the ask, is left out.
- **My calls** (`calllog.py`): who was called, about what, what they said. The result comes from `data/<house>/ratings_trades.csv.gz`: that
  manager's funds' trades, price moves removed, in the first three month-ends after the call. No holdings yet reads "waiting", never "no".
  The log is private: `assets/call_log.csv` is gitignored, `datastore.save_private` asks GitHub whether the repository is private before every
  write and does not send it otherwise, and on Streamlit's servers only the owner's sign-in opens the page.
- **Block and bulk deals** (What changed, `deals.py`): NSE's list since the last portfolios, with the buyer and seller names NSE prints matched to the
  houses here. It shows only deals above 0.5% of a company or done in the block window, so no line is not proof of no trade.
- **Log** (small button on every house card): every month on file, how many funds and lines, when it was added and from where.

### Search on every page, and uploads that last (24 Dec 2026)

- **Search** sits under the tabs on every page and stays on screen. On the home pages (`search.bar`) a stock or sector opens who holds it in
  every house; a fund, manager or house opens that house. Inside a house (`app.search_box`) the same box opens that house's own page.
- **An added month is now saved for good.** Add Excel and Fetch months used to change only the server's disk, so on the live site a restart
  wiped them. `desk.publish` sends the house's files to GitHub as one commit (`datastore.commit_files`: all or nothing, never over somebody
  else's change, never a force push). It needs the `GITHUB_TOKEN` secret, which the ratings upload already uses. The card says "saved to
  GitHub", or says plainly that it was not and why.
- **PMS and AIF holdings are not public**, so they are sent only when GitHub says the repository is private. Otherwise the card says so.
- **A rebuild keeps months it has no parsed file for** (`invesco_holdings._stay`). The live server has the finished files but not the parsed
  months, so one fetch there used to cut a house to the three months it had just read.

### The vault: nothing added on the live app is lost

`vault.py` keeps a second, private repository (`<owner>/pl-dashboard-vault`, or the `VAULT_REPO` secret; key `VAULT_TOKEN`, else `GITHUB_TOKEN`).

- Every uploaded file is stored there as it came, before the app reads it (`originals/`). An import a restart cut off is finished at the next start.
- The call log and PMS/AIF holdings live there (`state/`) and are put back when the server starts. They still never go to this repository.
- A save GitHub refuses is tried again every minute. Until it works, every page says "Do not reboot yet".
- What cannot be kept is refused with the reason. Without the vault, PMS/AIF uploads and My calls are shut on the live app; public houses still save here.

### Updating by itself

`py scripts/monthly.py` fetches the month that is due for every house that lacks it, rebuilds, rates, checks against AMFI and runs every test.
With `--push` it also commits and pushes, only when all of that passed and `scripts/scan_staged.py` found nothing private. It never forces a
push and never starts with unsaved work in the folder.

`--daily --push` is the same for every day: it looks for the month just ended, publishes houses as they file, and stops early when nothing is
new. It resets to what GitHub has first, so it only runs in a separate copy of the repository marked with a `.auto-copy` file.

### Recalculating everything

```
py scripts/index_weights.py --scan     # index weights from the workbooks on disk
py -m providers.amc --amc hsbc --start 2026-11     # one house: fetch, read, rebuild
py scripts/month_prices.py             # month-end closes (--all to download every one again)
py scripts/mandates.py                 # ratings, mandates and the cross-house books
py scripts/verify.py                   # against AMFI; exits 1 if anything is outside tolerance
```

Houses whose site needs a real browser use `scripts/collect_blocked.py --house <id>`. A site that refuses scripts or whose
robots.txt forbids them is never worked around: download the file yourself and use Add Excel.

## Number of shares and number of stocks (25 Dec 2026)

Every weight now has its count beside it: a stock shows the number of shares held (and bought or sold), a sector or fund the number of stocks.

* `data/<house>/ratings_shares.csv.gz`: shares, value in Rs crore, ISIN and industry for each fund, month and company, from the Quantity and Market
  value columns of the house's own portfolio file. `data/<house>/ratings_rest.csv.gz`: the newest sheet's other rows (bonds, cash, futures, foreign
  shares, REITs) with rating, yield and maturity. Both are written by the normal build; `shares.py` reads them.
* Shares traded = this portfolio minus the one before, after scaling for a bonus or split. Rights, mergers and demergers are not adjusted.
* ICICI Pru Life and SBI Life publish weights only, so they show no count. Nothing is estimated. A stock held only through an ETF says so.

## News impact, calls calendar, credibility and the call brief (28 Dec 2026)

Four parts on the home page, taken from the equity research project. They show the house's rating and target and no other view, and name no broker.

* **News impact** (`impact.py`, its own tab): the macro headlines by subject, which way each says it moved (`newsrules.py`, fixed words), the rated stocks that feel it and the
  funds holding them. `assets/news_links.csv` says why, and whether that rests on a filed figure or a rule of thumb. Rules of thumb are untested and the page says so.
* **Result season, Results and calls** (`season.diary`): result dates and the analyst calls companies have told NSE about, in one list. A call has a day only when the notice's text gives one.
* **Management credibility** (`callnotes.py`): a closed line under a stock on the home page. Word counts of the newest call beside the company's own usual, and figures it may have stopped giving.
  Found by rules, not checked by a person. The research project's table of guidance against results is private and is not here.
* **One-page brief before a call** (`brief.py`, closed at the top of Managers & funds): works without a key. With `GEMINI_API_KEY` in the Secrets, an editor can have Gemini write it out.
  `gemini.py` sends the facts on the page (scheme names, weights, house ratings and targets; never a manager's name, never a PMS or AIF house) and drops every sentence whose figure,
  name or rating is not in them. With a free key Google may read what is sent.

* **Ask** (`ask.py`, its own tab): a typed question answered from this dashboard's own tables, with follow-ups. Without a key, or for a visitor, it shows the tables. For a signed-in editor
  Gemini words the answer from the same tables, and `gemini.guard` checks each sentence. It is sent the question and the tables, fund managers' published names included, never a PMS or AIF row.

The Gemini key: on this computer run `set_ai_key.cmd`, which writes `.env` in this folder (never published); on the live app put `GEMINI_API_KEY = "..."` in Settings, Secrets.

`py scripts/export_research.py <folder of the research project>` rebuilds the three files in `assets/`. It only reads that project.
