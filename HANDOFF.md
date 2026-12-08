# konsol / konsolidat — status and next steps

_Written 12 September 2026, refreshed that night, on 13 September, again for the role home (F7), for group 2 (13 Sep evening), for the group chart (13 Sep night), and for the declared fiscal calendar (14 Sep), for the deal layer and the one-customer-or-many audit (15 Sep), and for the default measure (17 Sep). Everything below was verified against the running stack._

## Pick up here

**Update (8 Dec 2026): K2.4, End holding, K2.8 and konsol#660 B1 are MERGED. None is deployed remotely.** Main CI is green in both repos after each merge. The choices marked "standing rule" below were made under the standing rule; they are NOT Deepak Pai's own picks.

- **K2.4: the equity method after a disposal** (konsolidat#437 494b9170 and konsol#761 49fff79c).
  - A stake kept at `equity` is consolidated by the equity method from the next period.
  - Its later exit reverses EQ_INVEST and line 106.
  - Entities below it step to equity as exits.
  - Refused:
    - a disposal of an equity holding;
    - a retained stake whose descendants are already held at equity;
    - a second path to the same entity;
    - an `equity` successor that moves to `none`.
  - Filed: konsolidat#435 (IC and dividends between an associate and its descendant) and konsolidat#436 (the `equity` → `none` remeasurement).
- **End holding** (konsol#762 option A, standing rule; konsol#763 58236b1b).
  - A Desk action ends a submitted, open-ended Ownership Period. It needs a date, a reason and the submit right.
  - Refused: the date falls in a closed period; a later period on the node would leave a gap; the period already has an end date.
  - It records a Comment and requests the consolidation and scenarios builds.
  - Option B (an associate disposal document) waits with konsolidat#436.
- **K2.8** (standing rule; konsolidat#438 822364c3). A WARN, `assert_retained_none_held`, names each stake kept at `none` (IFRS 9) while it is held. It is carried at the disposal-date fair value, and no remeasurement is posted.
- **konsol#660 B1** (B1 → B2 decided by Deepak Pai on 5 Dec 2026; choices inside B1 by standing rule; konsolidat#439 d93f4965 and konsol#764 6ddc8b16).
  - A disposal that keeps a stake now exits the entity from the consolidated budget, at book value with no proceeds: line 0, 105 (Pro-rate), 106 and 199.
  - Line 106 is the stake at fair value × the Closing rate of the Cycle's Rate Set, on `retained_interest_account`. It books once per (scenario, Cycle), in the `base` layer first, in every approved Cycle of the exit's year.
  - A blank account or an unrated currency blocks the exit in that Cycle, and an ERROR names it.
  - A later `equity` exit inside the same Cycle reverses line 106.
  - The associate's share of profit is not budgeted until B2.
  - The budget fingerprint goes to recipe v5: it hashes the disposal's retained-interest fields and `retained_interest_account`.
- **Evidence.**
  - Every change has a red commit before its fix. The commits are listed in each PR body.
  - Review rounds: K2.4 three rounds, B1 one round plus a re-review of the fix. All findings were fixed.
  - The live A/B on the local test sites passed for K2.4, End holding and B1. B1 covered cases A and D, the blocked case and the fingerprint. Existing consolidations and budgets showed 0 diffs.
- **Upgrade.**
  - Run `bench migrate`, then `reconcile_all`, then a build.
  - After the deploy, every Approved Budget stamped with recipe v4 reads stale once. Re-approve it: cancel and amend the Cycle, then the declaration.
- **Filed from the B1 live test** (both on main):
  - konsolidat#440: a disposal at exactly book value fails `assert_disposal_gain_loss_exists`, which skips the FCTB.
  - konsol#765: a script amend of a cancelled Business Disposal keeps `workflow_state` Cancelled.
- **Next:** konsol#660 B2 (the budget picks up an associate's share of profit). The open HMDs: konsol#660 Q1–Q5, konsolidat#310 "one balance", and konsol#762 option B with #436.

**Update (7 Dec 2026): a disposal that keeps a stake (konsolidat#310 Q2 B / Q3 B, K2) is MERGED. It is not deployed remotely.**

Merged as a pair: konsolidat#431 (47a3c78c) and konsol#759 (7c663df9). Main CI is green in both repos: konsolidat 47754099541 and konsol 47754115376.

Deepak Pai decided Q2 B and Q3 B on 22 Nov 2026. He settled the build questions on 5 Dec 2026, in konsolidat#310 comment 7435582334.

**What changed**

- **Business Disposal.** A disposal can now keep a stake, with these fields:
  - Retained Interest %
  - fair value
  - currency
  - method: `equity` or `none`
- **On approval** a successor Ownership Period is created from the day after the disposal. Cancelling the disposal cancels it again.
- **Disposal journal.** It derecognises the whole subsidiary, then books the stake at fair value × Closing. The stake goes to the root's declared `retained_interest_account` as line 106, for both methods. Line 199 takes the gain or loss.
- **Ownership window.** The disposal period keeps the predecessor's method. The next period follows the successor.
- **Refused:**
  - the share disposed plus the share kept does not equal the holding;
  - no account is declared;
  - the stake's currency has no rate;
  - under Pro-rate, a mid-period disposal of a partly owned subsidiary (until #347);
  - a stake kept at `equity` in an entity that holds other entities, until K2.4. This one is a standing rule, not Deepak's pick.
- **WARNs** (standing rule):
  - a fair value of 0;
  - a mid-period `equity` stake whose share of profit after the disposal is not picked up.
- **Fixture gate.** It runs in 8 shards: konsolidat#430, 5ba30625.

**Evidence**
- Red runs: 47698460388 and 47704797140. Green: 47737899435. The red evidence for each review round is in the commits.
- Three review rounds on konsolidat and one on konsol, all fixed.
- Live A/B on the local test sites passed, checks 1–9:
  - existing full disposals are unchanged (Mini example: journal, CTB and FCTB 0 diffs);
  - the hand figures hold for `equity` and for `none`;
  - the refusals, the workflow, and duplicate/amend/cancel behave as expected.

**Upgrade:** `bench migrate` (new columns), then `reconcile_all` and a build. No data changes.

**Next**
- K2.4: the equity method after the disposal. Today the next period splits the stake between the declared account and EQ_INVEST; K2.4 consolidates it. K2.4 also lifts the refusal for an entity that holds other entities.
- K2.6 and K2.7.
- Then konsol#660 B1.
- Filed konsolidat#432: hand-table tests run in site builds and fail on live test data that reuses a fixture's codes. It needs an HMD.

**Update (6 Dec 2026): allocation group view in review: the final stage of #269 option E** (konsolidat#426, konsol#757; merge the konsolidat PR first). Option E is Deepak Pai's (2 Dec 2026); option A for this stage, an overlay beside the consolidated P&L with the statutory consolidation untouched, was taken under the standing rule, not as his own pick (#269, comment 7445742050; plan in comment 7447532532).
- **Model** `gold_cost_allocation_group_pnl` (domain allocation): each entity's allocated P&L translated into the group's currency at the rate, and carried at the share, that `gold_consolidated_trial_balance` already applies to that entity and period, read back from the CTB's rows (the rate per account, else the entity-period Average or Closing rate by the account's declared method; 100% for full, the operator's share for proportional). Equity, none, unresolved chains and periods outside the ownership window have no row and are listed by name; an entity the ownership consolidates but the CTB lacks is an error. One row set per group that consolidates the entity. The actual scenario only; budget and forecast allocations are listed as not translated (a follow-up over the consolidated budget).
- **Tests**, each with a clean and a must-flag fixture: conserved (the translated allocated amounts sum to 0 per group slice within the materiality floor, the rates of the touched accounts named), booked ties to the CTB's `group_amount` per account, entity resolved (error), excluded named (warn), member on its own dimension column, and a hand table of two entities in two currencies, one full and one proportional.
- **konsol**: Dataset `allocated_group_pnl` (Group Currency) with the three P&L Measures, the entity slot bound to the Consolidation Group code, a patch, a Build Model row, the **Group Allocated Profit and Loss** report (Planning → Allocation; names the entities in the view with method, share and rate, and those left out with the reason; a user with assigned entities is refused), Handbook sections.
- **Red then green**: konsolidat d55df9c (tests, no model) then 22f2265; konsol 9771342d (tests, 96/131) then d2541014 (10564/10564 host tests).
- **Review round 1 (6 Dec 2026), fixed test-first in both PRs.** Mid-period deals (M1): the view now carries `period_fraction`, the fraction of a deal period the group held the entity, read from the deal journals' lines (the date and period `gold_acquisition_adjustments` / `gold_business_disposal_journal` posted, the one `partial_period_removed_fraction` macro); booked ties to CTB + pro-rating lines. Closing periods (M2): the view applies the core's year-end close rule to its own rows (`close_adjustment`), so the close row ties to the CTB and a department's booked P&L nets to 0 through P13, except in a year with a pro-rated deal period or a proportional share change, as in the core; the Closing-period exclusion in `booked_ties_to_ctb` is gone. Mixed translation methods (M3, IAS 21): a rule set in Declared Allocation Account mode whose pool accounts and allocation account carry different `fx_method`s (blank is closing) is refused when Active, and its run at approval from one FOR UPDATE chart read; a Balance Sheet allocation account is refused the same way (m5); a report-only patch names existing offenders. Report: exclusions per period with that period's reason, "consolidation not built for this period" for a consolidated entity the CTB lacks; System Manager dropped from `only_for` (Frappe refused it anyway: no report permission on the ref doctype); the Dataset patch guards its tables.
- **Review round 2 (6 Dec 2026), test-first in both PRs.** MAJOR 1: the view keyed the close on `fiscal_periods.period_type = 'Closing'` and so adjusted every P&L row of a Closing period, a P13 the entity uploaded itself included (which the CTB translates as activity: `close_pnl` fires only on `is_year_end_close = 1`); it now reads that mark from `gold_trial_balance_by_partner` at the (entity, year, period, account) grain, the fixture-only `year_end_close_nets_to_zero` keys on the same mark, and the new fixture `claimed_closing_period` (red on the old model: −2,400 against the CTB's −2,000) holds the claimed case. m-a/m-b: the fixture-only hand table gains the `disposal_pro_rate` block (allocated at 2/3: Sales 440, Ops 293.33) and the `year_end_close` block (the P13 row itself), expected when either input holds the block's rows, with two must_flag twins (journal lines dropped → 8; P13 dropped → 1). m-d: an Allocation Account at the historical `fx_method` is refused at the rule set's Active save and the run's approval and named by the report patch (no CTB row, no tranche: the view would drop its lines). m-c: "nets to zero through the close" is qualified everywhere as above.
- **Live test wanted on the local test site**: two entities in two currencies in one group, an approved run each, the group figures by hand against the model and the report; a rule set mixing average and blank `fx_method` refused; a mid-period disposal under Pro-rate by days carried at the fraction; YTD through P13 equal to 0.

**Update (5 Dec 2026, later): five items merged; #552 step 1 in review.** None of the konsol changes below is deployed to the remote example sites yet.
- **Copy Entries From a cancelled Budget Cycle** (konsol#527; konsol#633, 8b893970). Decided by Deepak Pai, 27 Nov 2026 (Q22 c).
  - A draft Cycle copies the entries of a cancelled Cycle of the same scenario and year. Entries with no lines are copied too.
  - The copy goes through the same intake checks as an upload.
  - A copy into itself is refused by name, and each refusal is listed once.
  - Live test on the local test site: 10/10 steps passed.
- **Period-end and YTD measures** (konsol#607; konsolidat#408, 2607da3d; konsol#634, 7e857be4). Decided by Deepak Pai, 27 Nov 2026.
  - The consolidated fact is now a dense table with `period_end_amount` and `ytd_amount` beside `movement`. The Consolidated Dataset exposes both as Measures.
  - A warn test checks that the P&L of a closed year is closed. The condition for an open P&L was taken under the standing rule.
  - Live A/B on the local v16 site: the movements had 0 differences, and the full build passed with no warnings.
- **Shifted pre-#287 add-in formulas** (konsol#400; konsol#651, f681a40d). Eight tests prove that the server refuses a formula whose arguments shifted. The `checkArity` comment is corrected.
- **CTA line** (konsol#654; konsol#655, 6b343ecf). Every row on the account `CTA` counts in the statement's CTA line, whatever its adjustment type, and the drill fetches those rows. Before this, such rows showed as "not in chart" and the CTA drill failed its total check.
- **Excel on the web** (konsolidat#406; 9dbf45d7). One add-in header snippet is imported by every site block of the web server, and it is deployed to the three example sites. Checking K.* in Excel on the web (konsol#626, option b) waits on a sign-in by Deepak Pai.
- **In review: konsol#552 step 1, the budget follows ownership at an exit** (konsol#661, konsolidat#412). Option C is Deepak Pai's (18 Nov 2026). The build questions Q1–Q8 were taken under the standing rule (5 Dec 2026, issue comment), not by him.
  - After a full review and a re-review, every finding is fixed. The live A/B is running.
  - After deploy, every Approved Budget stamped by an earlier fingerprint recipe reads stale once. To show it again, cancel and amend the Cycle, then the declaration.
  - Follow-ups: konsol#652, the actuals exit-period P&L (being built); konsol#660, a step to equity in the budget (needs a decision).
- **Open:**
  - konsol#607 deploy to the example sites waits on Deepak Pai's go.
  - konsol#632 and konsolidat#369 have HMDs being written.

**Update (6 Dec 2026): allocation reporting, option E complete: the group view is merged** (konsol#269; konsolidat#426, e804b444; konsol#757, dbc894ff). The group view is option A, chosen under the standing rule (5 Dec 2026), not Deepak Pai's pick.
- `gold_cost_allocation_group_pnl` holds each entity's allocated P&L in the group's currency. Rate, method, share, a deal period's fraction and the year-end close are all read back from the consolidated trial balance and its journals, so booked figures tie to the CTB. The year-end close adjusts only the close the system creates, not a P13 a site uploads itself. The report Group Allocated Profit and Loss names the entities in the view and each excluded entity with its reason.
- Rule sets and runs now refuse three cases: a pool and an allocation account at different translation methods; a Balance Sheet Allocation Account; a historical-rate Allocation Account. A report-only patch names existing rule sets that break this.
- Also merged: hierarchy-node reads of the allocated P&L (#657); currency on allocation lines (#754); intercompany pool accounts refused (#755); Dataset mirrors cleared and resynced (#658).
- Live test CA-GV passed items 1–7 on the local test site. Both local stacks run konsol d017da42 with konsolidat 654e43ef; the move to these merges is next.
- Follow-ups: #751, budget and forecast wildcard node reads sum currencies; konsolidat#427, budget and forecast in the group view; #628.

**Update (5 Dec 2026): allocation reporting, option E stages A–C merged: the allocated cost can now be seen** (konsol#269). Option E is Deepak Pai's (2 Dec 2026): a run report, then an allocated P&L, then an Excel measure, then a group view. D-only and A-only were rejected. Every stage passed a live test on the local test site, and both local stacks run konsol 37897bc4 with konsolidat 25ff2f3a.
- **A: Cost Allocation Result** (konsol#630, 9e36302a). A Desk report on one approved run, opened with the run's View Result button, with four views: By Department, By Account, Lines and Absorption. Booked + Sent + Received = After, and the Total row shows conservation. A run of an entity outside the reader's scope is refused without naming the entity.
- **B: Allocated P&L** (konsolidat#410, cf28e491; konsol#653, 68300254).
  - `gold_cost_allocation_pnl` has one row per scenario, entity, year, period, dimension, member and account, with booked, allocated and after amounts and the runs that touched the row. Every period the scenario TB holds for the year is included, so a year-to-date total never drops a period that had no run. Tests check conservation and the match with the lines, each with a planted fixture.
  - The "Allocated Profit and Loss" report shows member → account, with a profit-after-allocation line per member. Year to date names the periods that have no run.
  - A guard test now requires every report's scrubbed name to equal its folder name: the first name, "Allocated P&L", could not be loaded.
- **C: Excel** (konsolidat#411, 25ff2f3a; konsol#656, 37897bc4). Option A was taken under the standing HMD rule, not as Deepak Pai's own pick (#269, 5 Dec 2026).
  - The view `gold_cost_allocation_pnl_fact` has one column per budget dimension and the amount columns `booked_amount`, `allocated_amount` and `after_amount`. The Dataset `allocated_pnl` has those three Measures.
  - A Dataset Dimension marked **Required** is now enforced on every K.EPM read. Before this, the flag was stored but nothing checked it.
  - A read that names no scenarioId, on a Dataset that holds several scenarios and resolves none, is refused rather than adding the scenarios together.
  - To use it, a site adds its allocation dimension to `allocated_pnl` and ticks Required.
- **Merge order:** each pair needs the konsolidat PR merged first, and its state must show MERGED before the konsol PR is merged: `gh pr merge` can exit 0 on a conflict.
- **Open:** #657, hierarchy-node reads of the allocated P&L (needs a rollup table); #658, a Dataset's JSON mirror is not cleared when its last Dimension or Measure row is removed; #628, regenerate tags for missing models. Next is the group view; its prerequisites are a currency on the allocation lines, the department dimension at group level (#245), and refusing an intercompany pool account. Deployment to the remote example sites is not recorded here.

**Update (2 Dec 2026): budget & forecast round, the Excel add-in report templates and IC rounding merged; all three example sites on the same commits.** Decisions are Deepak Pai's, 27 Nov 2026 ("I like all your recommendations from 1-7", then per item as noted).
- **Excel add-in: per-site manifest and a Server field** (konsol#605; konsol#618, 940447a3; docs konsolidat#400). Both options, Deepak Pai: "cant we do both 2A and 2B".
  - Each site serves its own manifest from its `host_name`. A site without an https `host_name` refuses the download (409) and says how to set it.
  - The pane's Server field points a workbook at any site; one install reaches every site whose Close Settings → Excel Add-in Origins lists the install's origin (exact origins, System Manager only).
  - Pane buttons refresh the active sheet or the whole workbook.
- **Report templates applied in the workbook, v1** (konsol#548; konsol#626, e1acf5a0). Decisions Q1–Q4 by Deepak Pai, 27 Nov 2026.
  - Templates are files (`konsol/report_templates/*.json`), validated by a pure model. Parameters come from the site (entities, groups, years, Regular periods, scenarios, hierarchies, accounts), with the reader's permissions.
  - Period columns are the year's declared Regular periods (konsol#210 part 3). A year with none is refused by name.
  - New template: actual vs budget by month, with YTD and variance (Actual − Budget, in report sign).
  - Update in place only on the add-in's own sheets (sheet-scoped name plus document setting); a copied sheet or a sheet without the marker gets a new sheet; an update that would overwrite cells outside the report is refused, naming them; a different server is refused.
  - The two existing templates produce the same cells as before (golden fixtures). Live test on the local test site passed in round 2; round 1 found that the add-in token sign-in emptied a GET's query arguments (fixed, red 979cc6da, green 4fd5fe22).
- **Budget reads refuse what they cannot answer** (konsol#568, #423, #524; konsol#622, #623). A budget read is refused when the scenario has no approved Cycle for that entity and year; otherwise an unbudgeted grain reads 0. Variance checks only the approved Cycle, so an entity with no entries shows variance = actual. A wrong-case entity code is refused, naming the right one.
- **Forecast coverage counts approved Cycles only** (konsol#625; konsolidat#402, fa4b4e38). The latest estimate cuts a forecast round at the round's horizon.
- **Rate Sheet migration repairs** (konsol#620, 6ce27743): the retired Group Exchange Rate table gets its `rate_set` column through DDL, and every migrate ensures the Actual rate set exists.
- **IC coverage rounded to the group currency's minor unit** (konsolidat#395, option B, Deepak Pai 27 Nov 2026: "take B"; konsolidat#404, 8b3d4aab). Both sides of the 1B coverage test round to the currency's ISO minor unit through one macro shared by the model and its test, so the result no longer depends on Float64 summation order. A group whose currency has no minor unit is refused by name. Live check on the aquila-bike example: 9 rebuilds, the slice test passed every time, the fully consolidated TB identical and identical across rebuilds; against `expected.json` the only differences are the 2 known #316 journal-close cells.
- **Mini Group example declares Pro-rate by days** (konsolidat#401, Deepak Pai 27 Nov 2026).
- **Deployed** (Deepak Pai, 28 Nov and 2 Dec 2026): all three example sites run konsol e1acf5a0 with konsolidat 8b3d4aa on Frappe 16.61.0. Each build `PASS=455 ERROR=0`; consolidated and fully consolidated TB unchanged on each.
- **Open:**
  - Excel on the web does not register `K.*` on two example sites: their web server configuration lacks the add-in headers (konsolidat#406, fix in review). Until it lands, install from the first example site and use the Server field.
  - The configurator should set `host_name` on an https stack, so the add-in link works from the start (in progress).
  - Building now: konsol#527 (copy entries from a cancelled Cycle) and konsol#607 (period-end and YTD measures). Still decided and not built: konsol#552 step 1. konsolidat#369 waits on a timing decision.

**Update (28 Nov 2026): cost allocation phase 2b merged: driver sources and declared rates** (konsol#269). Q1–Q7 are Deepak Pai's (27 Nov 2026, all option A). The live test on the local test site passed. Nothing is deployed to the example sites.
- **2b-1, driver sources** (konsol#619, 93382043; konsolidat#403, f3d8bb3e).
  - A driver is an Uploaded Statistic, Fixed Weights or an Account Set.
  - Fixed Weights are dated windows that must cover the whole period.
  - An Account Set reads the scenario trial balance with a declared sign; a negative value is refused.
  - Derived weights are snapshotted at Compute and re-checked at approval. Drift is a warning.
- **2b-2, declared rates** (konsol#627, 2ce58c55; konsolidat#405, a2a188cd).
  - A rule's basis is Share of Pool or Declared Rate. Rates are dated rows on the Rule Set, one set per step.
  - A rate that changes inside the period is refused. A rate rule is refused in Sender's Own Accounts mode.
  - `gold_cost_allocation_absorption(_frozen)` gives each rate sender's pool + received − charged = variance.
  - Existing rules migrate to Share of Pool. Existing frozen rows read `basis = 'Share of Pool'`.
- **Deploy note:** after a 2b-2 build adds `basis` to `gold_cost_allocation_frozen`, a konsolidat checkout from before #405 fails every allocation build (`on_schema_change='fail'`). Move both repos together.
- **Open:** konsol#628 (the domain regenerate tags Build Models the project lacks); #93 entity scoping, not decided.

**Update (27 Nov 2026): old-bug sweep, five fixes merged.** Merge go by Deepak Pai, 27 Nov 2026. None is deployed yet.
- **Config export and diff need EPM Admin** (konsol#472; konsol#613, caf34da1). `export_config_api` and `diff_config_api` call `check_epm_admin()` first.
- **`trigger_pipeline` is POST only** (konsol#473; konsol#614, 99d5eea7). `test_close_api_contract.py` now refuses a GET-reachable method in the files that must never write.
- **Acquired balances stop before the acquisition period** (konsol#406; konsol#615, 98b9f93f). Get Balances from Trial Balance reads through the last period before the acquisition, matching the warehouse's strict cut-off. Live A/B on the local test site: the warehouse line diff against the new code was 0.
- **Sync failures show on the health check** (konsol#177 items 1–2; konsol#617, fd3ff123). A failed ClickHouse sync is recorded per table in the Redis cache and degrades `health()` until the next successful sync. A Guest sees only the status, table and error type. An unreachable cache reports degraded, not healthy. Item 3 stays open: it needs a design.
- **Cash-flow NCI test checks each line** (konsolidat#351; konsolidat#398, 81cfb3d5). A line that carries an NCI attribution and other entries no longer fails `assert_cash_flow_excludes_nci_attribution`.
- **Closed as already fixed elsewhere, each with evidence on the issue:** konsolidat#171, #252, #214, #256; konsol#282, #413, #499.
- **Filed:** konsol#616 (eight publish/unpublish methods still reachable by GET, and an ungated `get_run`), konsol#621 (a stale sync failure record can keep health degraded).
- **Waiting on Deepak Pai:** option tables posted on konsol#167, #470 and konsolidat#169/#170, #294, #302, #209. konsol#210 part 3 is decided on the issue (Regular periods only, 27 Nov 2026) and not built. konsolidat#269 needs a profiling run on live ClickHouse.

**Update (22 Nov 2026, night): Rate Sheets pair 1 merged; P1 round 2 deployed to two example sites; six small Desk fixes.**
- **Rate Sheet replaces Group Exchange Rate, pair 1** (konsol#592; konsol#595, b009d49c; konsolidat#394, 70083779). Decisions are Deepak Pai's, 22 Nov 2026: a Statutory sheet per period (Average and Closing), a Constant sheet per year (one rate per pair), budget and forecast translated at the year's Constant sheet (replaces BUD-3's per-cycle Rate Set), QA-1, QB-1, QC-1, P1-Q2 B (a Constant sheet locks at year close), P1-Q3 A+C, P1-Q4 A.
  - A correction supersedes the approved sheet; approving it cancels the old one in the same step. A plain cancel of an approved Statutory sheet is refused.
  - The migration replays every Group Exchange Rate row into sheets, writes an audit CSV of every row, and retires the old DocType. The warehouse table keeps its shape.
  - Live A/B on the local test site: 589 rows read, 21 Statutory sheets approved plus one correction chain, 0 rows dropped; rates, consolidated TB and fully consolidated TB diff 0 against the snapshot (a planted change counted 1 in each); sign-off state unchanged. The full workflow walk passed.
  - One live bug was fixed test first: a Constant sheet stored its period as None while the Int column reads 0, so every approver counted as a preparer (red 4e4aaa8a, green 54d5e478).
  - The onboarding loader writes Statutory Rate Sheets (konsolidat#394).
  - Next: pair 2 (dbt reads the basis; Rate Set and the historical-rate `rate_set` retire; the QC-1 sheet-year key), pair 3 (#585 comparison columns).
- **Deployed** (Deepak Pai, 22 Nov 2026): konsol b2da186d with konsolidat 6300961 (P1 round 2, including konsolidat#358 with konsol#532) on the Mini Group example site and the aquila-bike example site.
  - Mini Group: build `PASS=445 WARN=0 ERROR=0`; close checks 2025 P1 and P2 Green, 220/220.
  - aquila-bike: the fully consolidated TB against `examples/aquila-bike/model/expected.json` differs in 2 of 9,833 cells, both the new #316 journal-close rows (ABPT 2023 P13, ±201,924.45). Close checks 2024 P12 are Red 219/220 on `assert_ic_slice_to_date_eliminated`, which fails inside the full suite and passes alone on the same tables: konsolidat#395, undiagnosed.
  - The Mini Group (simple) third example site is not upgraded yet.
- **Desk fixes, each live-checked on the local test site:**
  - Pipeline Run: Fiscal Year, Fiscal Period and Scope are read-only and say what empty means (konsol#596). The fields stay: an orchestrator run uses them to narrow a build (Deepak Pai: "keep it, fix the display").
  - A history period reports no sign-off gaps, only its history note (konsol#597).
  - Dimension Values opens its list: the DocType-level `read_only` ("User Cannot Search") hid it from the Desk router (konsol#598). A guard test covers every sidebar-linked DocType.
  - Pipeline definitions are read-only; the stub `signoff` step that reported a sign-off that never happened is gone and refused by name; orchestrator writes are POST only (konsol#599, Deepak Pai: option A).
  - Waiting builds count in My Work and the home waiting count (konsol#600). Only EPM Admin may approve a build (the shipped workflow); whether System Manager should is open.
  - Assertion Run has no Add button: no role holds create, since Run checks is the only way to start a run (konsol#601).
- **Open:** konsolidat#395; System Manager and build approval; deploy the Rate Sheet merge and the six Desk fixes to the example sites (each deploy needs Deepak Pai's go); upgrade the third example site.

**Update (22 Nov 2026): konsolidat P1 round 2 merged: dimension layers, year-end journal close, ownership exit.** Merge go by Deepak Pai, 21 Nov 2026. Plan and log: `.claude/memory/active/tasks-p1-round2.md` and `tasks-p1-round2.log`. Nothing is deployed yet. konsolidat#358 and konsol#532 must deploy together: the exit journal reads `consolidation_groups.exit_gain_loss_account`, and a site's first build fails without it.
- **Dimension layers** (konsolidat#245; konsolidat#260, 4589d9f6). #245 Q1–Q3 are Deepak Pai's (21 Nov 2026, all option A):
  - The IC difference is blank on both legs.
  - Disposal line 105 (`post_disposal_pnl`) carries its slices.
  - The equity method stays blank.
- **Opening-period rate fixture** (konsolidat#366, 7a69b63b).
- **Year-end journal close** (konsolidat#316, option A, Deepak Pai 14 Nov 2026; konsolidat#357, b23ad59e):
  - A `journal_close` layer in `gold_fully_consolidated_tb` moves each closed year's journal-layer P&L into retained earnings in the Closing period, per slice. It follows the #259 entity close's year rule.
  - `entity` and `ic_elimination` are excluded.
  - It posts nothing unless the chart flags exactly one retained-earnings account.
  - The waterfall columns now come from one macro, `waterfall_buckets()`, with buckets for `nci_attribution` and `journal_close`.
- **Ownership exit** (konsolidat#335, option A, Deepak Pai 14 Nov 2026; konsolidat#358, fa40e1ca + konsol#532, d3695fbe):
  - An Ownership Period that ends with no Business Disposal derecognises the entity's carried balances in the period that contains its end date (Deepak Pai, 21 Nov 2026: "b) as built in March"). The net goes to the group's new Exit Gain/Loss Account.
  - The exit events are materialised once, in `gold_ownership_exits` (an actuals Build Model).
  - A re-entry starts a new stint: no retranslation on its first row.
  - The year-end close sweeps the exit gain or loss into retained earnings, and the exit sits in the acquisition-and-disposal waterfall bucket. Fixtures cover both.
- **Drill and worksheet labels** "Year-end close" and "Ownership exit" (konsol#538, d3176652).
- **Handbook:** intercompany is eliminated in full, plus a new page, "What konsol posts, what you post" (konsol#581; konsol#582, cd3b9e40).
- **CI:** the fixture shards now have 60 min (konsolidat#358). Shard 1 ran 44.6 min at 45. A 4th shard is the lasting fix; #370 B chose 3, so that is Deepak Pai's call.
- **Live tests** went through konsolidat-tester: every fixture gate passed. Closed: konsolidat#316 and #335.
- **Open, P1 and next:**
  - konsolidat#371: an acquisition's line (0) is never retranslated (predates #358; Deepak Pai: "fix #371 next").
  - konsolidat#387: verified on draft konsolidat#388, foreign goodwill and FVA stay at the acquisition rate (IAS 21.47). It should be designed with #371.
  - 2d, the last callers of the old period-date macro, closes #171 and #252.
- **Waiting on Deepak Pai's HMD picks:** konsolidat#382–#386 (impairment, deferred tax on consolidation adjustments, step acquisition remeasurement, intragroup dividends, the equity method beyond share of profit).
- **Follow-ups filed:**
  - konsolidat#390: the exit derecognises on the blank slice.
  - konsolidat#391: the year-end test checks per account, not per slice.
  - konsolidat#392: the closing-rate oracle restates the model.
  - konsolidat#393: re-entry gaps.

**Update (22 Nov 2026): Parent Entity help text, Entity Fiscal Calendar removed, Copy rates from previous period.**
- **Parent Entity help text** (konsol#576, 8a256cc): the field now says what it does. It places the entity in the access and navigation tree. Ownership and consolidated numbers come from Ownership Period; no dbt model reads `parent_entity`.
- **Entity Fiscal Calendar removed** (konsol#577; konsol#578, dad0186e + konsolidat#380, 9a15baaf). Deepak Pai, 21 Nov 2026. It had been dead since konsolidat#221; a site declares one fiscal calendar. A patch removes the doctype, its rows and site customisations, and the warehouse table.
- **Copy rates from previous period** (konsol#584; konsol#586, ae510efd). Deepak Pai, 22 Nov 2026. A Group Exchange Rate list button drafts the target period's rates from the previous regular period of one Rate Set:
  - It skips keys that already have a draft or an approved rate, and it locks the Rate Set so two copies cannot race.
  - It warns when a correction is pending on the source rate.
  - The source is recorded ("Copied from previous period", Copied From). Editing a copied rate makes it Manual.
  - Approval still applies. A silent carry-forward was rejected.
  - The live test passed on every step.
- **Follow-ups:**
  - konsol#587: a rate in P0 (Opening) cannot be approved; close_event refuses period 0.
  - konsol#588: `gold_ic_side_slices` has no Build Model, so it loses its domain tag and scoped builds skip it.
  - konsol#585: the constant-currency HMD waits on Deepak Pai's pick.

**Update (19 Nov 2026): three HMD decisions, two built; one waits on #358.** All three decisions are by Deepak Pai, 18 Nov 2026, and recorded on their issues.
- **konsol#562, decision E, plus an `on_budget` state** (konsolidat#377, dae26e03 + konsol#571, 8f40d17e):
  - On the profit and loss, favourability comes from the sign of the variance alone: above zero Favourable, below Unfavourable, zero On budget. This holds on the statement (headings and net result) and in `gold_variance_analysis` (every P&L account).
  - Main Account `normal_balance` no longer gates favourability. This amends the gate half of BUD-7-a.
  - `variance_favourability` now has four states. `not_applicable` means only a balance-sheet account or an account not in the chart. This supersedes the "three states" line in the S6 entry below.
  - The test was renamed `assert_variance_favourability_follows_sign`. The `heading_sides` payload was removed.
  - A P&L heading with no actual and no budget reads On budget, because budget zero meets actual zero.
  - Rejected: D (a mandatory side on every heading).
- **konsol#552, decision C** (`budget_exit_treatment` on the group root, no default; Follow ownership first, As approved + scope line refused until built):
  - Step 1 waits on konsolidat#358 and konsol#532, the ownership exit journal from another session.
  - Prerequisite built (konsol#572, 54192d9c): the Budget Cycle fingerprint hashes every submitted Ownership Period link. An exit recorded after Approve now reads as stale.
  - The recipe is v2, so Cycles approved before it read as stale until re-approved.
- **konsolidat#370, decision B** (3a553e2a):
  - The fixture gate runs as matrix shards (`fixture_gate.py --shard K/N`; N is the matrix length). A final job, `test fixtures, every shard ran every fixture`, fails unless the shards together ran every fixture exactly once. About 22 min instead of about 46.
  - The workflow already had its path filter.
- **Live tests** through konsolidat-tester: every step passed. On #562 the before/after diff changed exactly the 2 intended rows, and on #572 the main-versus-branch A/B was confirmed.

**Update (18 Nov 2026): budget S6 (forecast rounds, favourability, accuracy) merged; epic #348's planned stages are complete.** Plan and progress are in `.claude/memory/active/tasks-budget-s6.md`. S6-Q1 (b), a declared Current Forecast, is Deepak Pai's decision (#348 c6953756459), and so is "unbudgeted headings are budget zero" on the statement (c6956694095). S6-Q2 to S6-Q10 were taken under the standing rule. The round was built on Opus, after Fable hit its spend limit.

**Merged**
- **Pair A, forecast rounds** (konsol#557, 86a41dc9 + konsolidat#373, 4d912e85):
  - **Current Forecast** (new submittable doctype): one per scenario and year. It names the current round, is written through to `epm_staging.current_forecasts`, and `gold_forecast_current_round` reads it.
  - Every reader takes the declared round only: the scenario TB, K.EPM flat and hierarchy reads, and cost allocation. Rounds are never summed. A year with no declaration reads nothing, and a WARN names the year.
  - The interim one-approved-round rule is removed from both repos.
  - New: `gold_latest_estimate` (actuals to the as-of date, forecast after), the `latest_estimate` Dataset, and the Forecast Horizon Coverage report.
  - Budget reads refuse forecast ids.
  - CI fix on an all-empty warehouse: `cross join system.one` in the consolidation core stops the thread explosion (konsolidat#369).
- **Pair B, favourability, worksheet and entity budget** (konsol#558, 9a1cc0c7 + konsolidat#374, e737756a):
  - `variance_favourability` has three states (favourable / unfavourable / not_applicable), replacing the summable Bool. The `variance_favorable` Measure is retired by a patch, and Excel reading it now errors by name.
  - Consolidated Statement: a Favourability column, with a legend that gives the rule. An unbudgeted P&L heading is budget zero.
  - Worksheet: a Budget basis, with an Unbalanced budget column.
  - Entity basis: Budget columns in the entity's functional currency, read from the entity's top root group.
- **Pair C, Excel consolidated budget and forecast accuracy** (konsol#561, 368bafa0 + konsolidat#375, 5d9da46d):
  - `gold_consolidated_budget_fact` and the `consolidated_budget` Dataset. With no scenario named, the read takes the year's single budget scenario and refuses when there are several.
  - `gold_forecast_accuracy` (entity currency) and `gold_forecast_accuracy_group` (group currency, so FX movement is in the error). Every approved round is measured against closed periods, up to the round's longest horizon.
  - The Desk Forecast Accuracy report, scoped by entity. In Excel, the accuracy read takes only the declared round.
  - The error % is not an Excel measure. A patch retires `forecast_error_pct`; compute it in the sheet as `forecast_error / ABS(actual_amount)`.
  - A period Close, Lock or Reopen now requests a `scenarios` build. That build is high-risk, so an EPM Admin approves it.
- **Live tests**, through konsolidat-tester, on every pair: every step passes, and the actuals tables are identical before and after.

**Open**
- **Decisions for Deepak:** #562 (the statement reads n/a where a P&L heading has no normal balance, while the warehouse decides by the leaf) and #552 (an entity exiting mid-plan).
- **Bugs and gaps:**
  - #563: the `budget` Excel read sums budget scenarios.
  - #564: upper-case Budget Layer codes.
  - #565: an entity code in a group-keyed slot reads 0.
  - konsolidat#376: the latest estimate uses per-Cycle horizons.
  - #559: latest estimate gaps.
  - #555: cosmetic.
- **Follow-ups:**
  - #566: Forecast columns on the statement (S6-Q10 b).
  - #567: a consolidated hierarchy-node read.
  - #568: budget Datasets read 0 for no row.
  - #569: accuracy as at close.

**Update (17 Nov 2026, late): cost allocation phase 2a (Reciprocal) merged.** Issue #269; plan and progress are in `.claude/memory/active/tasks-cost-allocation-reciprocal.md`.

**Merged** (konsol#541, dd8a18aa + konsolidat#363, 1e4d24a7)
- **Reciprocal method** on the Rule Set and the Run. Departments that serve each other are solved exactly: a Gauss-Jordan solve over fractions, rounded to 12 places so each run still sums to zero. A closed loop with no exit to a final receiver is refused by name.
- **hop_kind** (`own` | `pass`) on coefficients and allocation lines. A sender is relieved of its own cost once (`own`); cost passing through it is `pass`. With a declared allocation account, `pass` lines post to that account.
- **Coefficient sync, per run after commit** (Deepak Pai, 17 Nov 2026, option B; the background resync job was rejected after it caused repeated snapshot bugs). Approve, cancel and delete each rewrite that run's warehouse rows and request the allocation build. A new read-only field, Coefficient Rows, stores each run's row count at approval.
- **Hourly check** (`check_coefficients_staging`): SQL only, compares stored counts with the warehouse, re-reads before it repairs, rebuilds the whole table when more than 20 runs are out of step, and corrects wrong stored counts. One Error Log line lists what it repaired.
- Handbook "Cost allocation" page: a reciprocal section with the IT and HR example.
- Live test: every step passes (reciprocal amounts, declared-account balance, sync after approve/cancel/delete, failed-write recovery, the hourly repairs and the threshold rebuild). Fixture gate 34/34.

**Open:** #534, #535, #536 (a governed build whose selection matches no model reports Completed).

**Next:** phase 2 remainder on #269: fixed and derived driver sources, declared rates.

**Update (17 Nov 2026, later): budget S5 (budget reports) merged.** Epic #348; plan and progress are in `.claude/memory/active/tasks-budget-s5.md`. The design picks are S5-Q1–Q7 on #348, all (a), taken under the standing rule.

**Merged** (konsol#554, 992d31c2 + konsolidat#372, 2e3d48c0)
- **Approved Budget** (new submittable doctype): it names one approved budget-type Cycle and its layers per group and fiscal year.
  - Submit is the approval and stamps Approved By and Approved On. Only one declaration is live per group and year.
  - It copies the Cycle's input fingerprint at submit.
  - A Budget Cycle cannot be cancelled while a submitted declaration names it (a locking read).
- **Consolidated Statement**, group basis: Budget (before eliminations), Variance to budget and Budget year to date.
  - The columns appear only while the budget state is ok. Otherwise the legend and the export note give the state, never a blank column (BUD-4-2). The states are: no approved budget, Cycle cancelled, inputs changed since approval, layer missing.
  - On the balance sheet the budget shows YTD movements (S5-Q4 a), so there is no variance there.
  - The budget's UNBALANCED plug is its own line. Budget-only lines are shown.
  - Every budget read binds group, scenario, Cycle and layer.
- **Statement Drill** has a Budget basis showing the declared method, rate and Rate Set per entity. **xlsx** has the budget columns and a "Budget drill" sheet; the Close Event records the Cycle.
- The Year strip marks years that have a submitted Approved Budget. New Handbook page: "Budget against actuals".
- `pytest.ini` at the repo root stops `konsol/.pytest_cache` from appearing and breaking the dimension scan.
- Live test: every step passes. The actuals export is identical with no declaration, and the budget cells match the warehouse by hand.

**Open:**
- #555 (cosmetic).
- #552 (undecided).
- An Entity Accountant needs EPM User to open any statement drill (unchanged from main).

**Next:** S6. It covers:
- the forecast latest-estimate read, which removes the interim one-approved-round rule;
- forecast accuracy;
- favourability (BUD-7-a);
- worksheet budget columns.

**Update (17 Nov 2026): budget S4 (consolidated budget) merged.** Epic #348; plan and progress are in `.claude/memory/active/tasks-budget-s4.md`.

**Merged**
- **S4a** (konsolidat#365, 6afeea92 + konsol#546, 5a8b9edd): Rate Sets (S4-Q1 c).
  - Each Budget Cycle names the Rate Set it translates at; one set is the actuals set.
  - The CTB core is a shared macro, `macros/consolidation_core.sql`. The actuals CTB is unchanged by A/B.
- **S4b** (konsolidat#368, 705f718 + konsol#550, 4bee1d1): three new gold models in the `scenarios` domain.
  - `gold_budget_entity_ownership`: ownership on the budget's own period spine.
  - `gold_consolidated_budget_tb`: the translated and consolidated budget, per scenario, Cycle and layer, at each Cycle's Rate Set.
  - `gold_fully_consolidated_budget`: adds the CTA, UNBALANCED and NCI attribution layers.
  - A budget key with no usable rate in its set stops that build by name (`budget_rate_guard`).
  - The budget is before eliminations (#427); deal journals and topside are absent (#425).
  - Live: CTB and FCTB are identical by multiset diff, and every budget fixture passes.
- **konsolidat#369**: on a warehouse where every table is empty, ClickHouse 24.8 sets no `max_threads` cap, and stacked window steps multiplied threads (CANNOT_SCHEDULE_TASK on CI).
  - Fix: the core anchors its plan on `system.one`; the budget's partner is `materialize('')`.
  - Pinned by `tests/test_consolidation_core_thread_cap.py`. It was bisected on CI's throwaway ClickHouse.

**Open:**
- #552 (undecided): a budget's treatment of an entity that exits the group mid-plan.
- #547, #549, #551.

**Next:** S5, the budget reports (budget columns, drill, xlsx, a "no approved budget" state). The S5 notes are in the S4 task file.

**Update (15 Nov 2026): #189 PR3 and budget S3 merged; #525 fixed.** Epic #348; plan and progress are in `.claude/memory/active/tasks-budget-s3.md`. This round was built on Fable at Deepak Pai's request.

**Merged**
- **#189 PR3** (konsolidat#360, a389808a): the warehouse dates everything from the declared fiscal periods. The month macro is gone, and the ERP GL branch and `silver_fiscal_periods` are deleted (the first konsolidat#221 removal).
  - Live A/B: every gold table identical.
  - FY2023 Closing rows in `silver_gl_entries` take their declared date.
- **Budget S3** (konsol#540, 6c0d9afb + konsolidat#362, 1299f46e):
  - forecast rounds on Budget Cycle (`as_of_date`, `horizon_periods`; Q23-a, Q24-a);
  - every forecast write names its round (CSV, REST, `EPMSAVE` 13th argument; add-in 2.0.4.0);
  - Annual Input belongs to a Cycle;
  - the budget fact carries `cycle` and `currency`;
  - variance compares like currency with like;
  - favourability follows the account's normal balance, so more revenue is favourable again;
  - no budget model reads an ERP model.
  - Live test: every step passes.
- **Interim rule until S6:** a forecast scenario-year holds at most one **approved** round. konsol refuses the second approval, and a warehouse ERROR test backs it up. Four readers still sum rounds (#348 comment 6892322044).
- **#525** (konsol#533 + konsolidat#359): an unknown spread profile is refused at entry, with a warehouse ERROR test behind it.
- **konsolidat#364**: `assert_staging_not_stale` counts `epm_raw` tables. Before this, every build failed once a budget line was approved.

**Decisions** (#348, taken under the standing rule): Q21–Q24 and QA1–QB10 (comments 6875869375, 6884621529, 6884763697). Q18-b, keep the Connector write-back parts, is Deepak Pai's own decision.

**Testing:** live tests on the local stacks go only through the session **konsolidat-tester**; send it requests.

**Open**
- The local stack's dbt project checkout is 14 commits behind main, so a Desk build fails on `gold_spread_budget` until it moves. This waits on Deepak.
- konsolidat#361: ClickHouse `EXCEPT` returned 0 over real differences; re-check earlier A/B proofs.
- #527 (copy entries into an amended Cycle), #529 (workflows never reach their cancelled state), #530 (stale default workspace).
- Next for the epic: S4 (translated and consolidated budget, BUD-12 rate set), then S5 (reports) and S6 (forecast reads, accuracy).

**Update (14 Nov 2026, late night): cost allocation phase 1 merged. konsol#523 (2a13dbe) and konsolidat#354 (76bc77f) merged together.** Issue #269; task file `.claude/memory/active/tasks-cost-allocation.md`.

**What landed**
- **Report-only, driver-based allocation inside one entity.** It never posts to the ERP or the TB.
- **Decisions on #269** (Deepak Pai, 13–14 Nov):
  - option B (report-only);
  - Q3 3B (declared drivers);
  - Q5 5B (share of the sender's cost now, declared rate in phase 2);
  - receiver account chosen per rule set;
  - Amounts After Approval: Follow Latest Data or Freeze at Approval;
  - one run per period, plus a draft preview;
  - the closed-period gate applies to actual scenarios only, for run submit, run cancel and statistic cancel.
- **Engine.** `konsol/cost_allocation_model.py` is pure Python with no frappe and no ClickHouse. It computes exact `Fraction` weights and direct and step-down coefficients, rounded to 12 dp by largest remainder, so money is conserved exactly with no plug. dbt applies the coefficients to `gold_scenario_trial_balance` in `gold_cost_allocation` (enforced contract, `pool_account`) and `gold_cost_allocation_frozen`, which is incremental with `full_refresh=false`.
- **Doctypes**, in Planning → Allocation:
  - Cost Allocation Driver;
  - Statistic, submittable, with a CSV load;
  - Rule Set;
  - Run, submittable, with Compute Weights and Preview Sender Pools.
- **Build isolation.** Build Scope gains `isolated`, and every other build excludes `tag:domain:allocation`, so allocation can never fail a close. A completed close build requests an allocation build when a submitted run exists.

**Evidence**
- Host suite 8449/8449.
- konsolidat fixture gate 21/21.
- CI green on both PRs.
- Opus review, fixes and re-review. The serious findings fixed before merge:
  - a silent Decimal overflow above about 1.7M per hop;
  - declared-account pass-through over-relieving the pool account;
  - weights approved for another period;
  - the 20-row cap on virtual Dimension Value reads;
  - an analyst unable to save a Statistic.
- Live check on the local test stack: all checks pass. Conservation is exact for actual, budget and declared runs. A frozen run holds while a Follow Latest run moves, and drift warns. The analyst saves with the 25th member.

**Upgrade path**
No existing site has the frozen table. A later column change to `gold_cost_allocation_frozen` fails loudly; it needs a manual DROP, which discards the frozen amounts.

**Phase 2** (not started): the reciprocal method (exact linear solve in the pure module), fixed and derived driver sources, declared rates with over- and under-recovery.

**Follow-ups**
- #534: retire `Dimension.allocation_role`.
- #535: `format:{#####}` autonames share one series (Trial Balance Upload).
- #536: a governed build whose selector matches nothing reports Completed.

**Update (14 Nov 2026, night): budget S2-C merged, konsol#528 (0063ded9).** The S2 stage of epic #348 is complete. Task file `.claude/memory/active/tasks-budget.md`.

**What landed**
- **Budget Cycle workflow** (BUD-9-3): Draft → Pending Approval → Approved; Reject goes back to Draft.
  - A Pending Approval Cycle refuses every budget write (Q17-b). The first state is read from the installed workflow, so renamed states still work.
  - Cancel is refused once every period of the year is closed.
- **Amending** (#524): a cancelled Cycle can be amended. Every Cycle, amendments included, takes the first free `<digest>-N` name.
  - An amendment starts empty (Q22-a, chosen under the standing rule). An explicit copy action is #527.
- **Retired:**
  - Budget Sheet and Budget Line. Their patch refuses to drop the tables while rows remain.
  - `epm_gold.budget_monthly_input`.
  - The D365 budget write-back and its EPM Settings fields (Q9-a).
- **Budget* roles** (Q7-c): every holder gains Entity Accountant and keeps the old role. The Manager and Approver holders are named in the migrate log. A role is deleted only when nothing holds or names it.
- **Connector:** keeps its write-back parts (**Q18-b, Deepak Pai**). Z4c is closed.

**Evidence**
- Host suite 8214/8214; CI green.
- Live walk on the local test site: all 9 workflow checks pass, the migrate exits 0, and ZZ data is cleaned up.
- The live migrate found that `retire_budget_roles` saved Users: a stale link stopped it. Fixed before the merge.

**Before deploying #528 to a hosted example site**
Check that Budget Sheet/Line hold 0 rows. Otherwise the migrate stops and names the counts.

**Open follow-ups**
- #525: an unknown spread profile is dropped silently.
- #527: copy entries into an amended Cycle.
- #529: no workflow reaches its docstatus-2 state.
- #530: users still point at a deleted default workspace.

**Update (14 Nov 2026): budget S2 merged. konsol#522 (d9c6e64d) and konsolidat#356 (bd11e230) merged together.** Epic #348; task file `.claude/memory/active/tasks-budget.md`.

**What landed**
- Budget intake runs on the trial-balance contract, through one entry point (`budget_intake.plan`). It feeds Budget Entry / Budget Entry Line, Budget Upload (CSV), the Excel/REST saves and Annual Input. Budget Layers are declared.
- `epm_raw.budget_entries` is the one raw budget table, and `budget_monthly_input` has left the warehouse contract. `gold_spread_budget` reads every layer.
- Year-to-date lines become movements, using the rule the TB uses (`macros/period_movements.sql`).
- Decisions on #348:
  - Q15-c: one amount basis per (cycle, entity, layer).
  - Q16-c: one writer per grain, so the spread is a plain UNION.
  - Q19-b: a cancelled Cycle does not block a new one.
  - Q20-b: an Annual Input needs its Cycle.
  - Q21-a: a YTD slice states every period from 1 to its last (comment 6875869375).
  - All of these were taken under the standing rule.
- Concurrency: writers lock the Cycle row first, and each locking read has a composite `budget_lock` index, added on migrate.

**Evidence**
- Host suite 8164/8164; fixture gate 70/70; CI green on both repos.
- Live on the local test site, 20/20 checks:
  - the locking reads move from a full scan on main to an index lookup;
  - a NOWAIT delete against a held lock fails in 0.001s;
  - YTD 100/250/450 lands as movements 100, 150, 200;
  - ZZ data cleaned up.

**Next**
- **S2-C:** the Budget Cycle workflow (BUD-9-3, Q17-b); retire Budget Sheet/Line, which still write `epm_gold.budget_monthly_input`, kept in `_REFERENCE_TABLE_DDL` until then; the Budget* roles; the D365 budget write-back (Q9-a).
- **Bugs:** #524 (a cancelled Cycle's (scenario, year) cannot get a new Cycle) and #525 (an unknown `spread_profile_id` is dropped silently).
- **Waiting on Deepak:** Z4c (Connector write-back removal) waits for Q18-a.

**Update (11 Nov 2026): konsolidat P1 bugs, and #171 (period dates and partial-period P&L) merged.** Triage of 9 Nov labelled konsolidat P1: #171+#252, #316, #335, #336, #245. Plan approved by Deepak Pai, 9 Nov. Task files: `.claude/memory/active/tasks-konsolidat-p1.md`, `tasks-171-2c.md`.
- **Merged:** konsolidat#343 (#336: unrealised profit only for full/proportional buyers; seller side filed as #344), #342 (#295: same-currency pairs need no historical rate), #346 + konsol#507 (`partial_period_treatment` on the group root: Whole period / Pro-rate by days / Stub trial balance, required once a Business Combination exists, no default; the column is LAST in the ClickHouse table so upgraded tables match fresh ones), #345 (09e0b59, #171 2a+2b+2c), #350 (ac08ff4, fixture-gate timeout 45 to 75 min). Main CI green on ac08ff4.
- **#345 behaviour:** the ownership window is judged on the declared period's end date, not the first of the month; a TB period that is not declared is an ERROR. In a deal period, acquisition and disposal P&L follow the group's declared treatment: Whole period (unchanged), Pro-rate by days (inclusive days; acquisition removes the pre-acquisition share per P&L account, keeping partner and dimensions, balanced to retained earnings; disposal posts the post-disposal share as journal line 105, absorbed by the gain/loss), Stub trial balance (the uploaded TB is used as it is). A mid-period deal with no declared treatment is an ERROR (`assert_partial_period_treatment_declared`). Independent oracle: `assert_partial_period_pnl_matches_treatment`.
- **Decisions (Deepak Pai, 10 Nov, on #171):** Q1 A (#345 lands together with `partial_period_treatment`, no warning period); Q2 C (the disposal period is inside the window, P&L by the declared treatment). Memory `decision-171-q1a-q2c`.
- **Upgrade:** a site with a deal in the middle of a period fails its build until the group root declares a treatment. The Mini Group example (disposal 30 Dec 2025) declares Whole period in its workbook; a live site loaded before #346 must set it on the root group. The example hosts are not yet deployed with #345.
- **Follow-ups filed:** konsolidat#347 (NCI attribution ignores the treatment), #348 (pro-rating a step acquisition; two deals for one entity in one period), #349 (P3: intercompany elimination also removes pre-acquisition trade under Pro-rate by days; profit right, lines wrong).
- **CI:** the fixture gate has 186 fixtures since #345 and takes 30 to 45 min (about 26 before). Sharding or running them in parallel is a later change.
- **Next:** #171 2d (remaining `build_date_from_year_period` callers, delete the macro, a CI grep), #245 (revive PR #260), #316 and #335 (wait on Deepak: #316 journal-close layer (a) vs per model (b); #335 reverse carried balances (a) vs a joint-operation disposal journal (b)).

**Update (10 Nov 2026): #494, #495/#496, #497 built as small-task loops; #271 finished. All merged the same evening.** Decisions by Deepak Pai on 9 Nov (on #494–#497): worksheet side by side; Basis: Entity on Consolidated Statement; governed workbook with every download recorded as a Close Event (option A, Access Log and a new doctype rejected); home tabs option (d). Task files: `.claude/memory/active/tasks-494.md`, `tasks-495-496.md`, `tasks-497.md`, `tasks-271.md` (rows, red/green SHAs, review rounds, live evidence).
- **PRs and merge order:** konsolidat#271 (TB at Decimal(38,4), rebased, CI green) together with konsol#503 (acquired balances keep 4 places); konsol#500 (Consolidation Worksheet, #494); konsol#504 (entity statement + Excel download as a Close Event, #495/#496); konsol#501 (Konsol home tabs, #497) LAST: its Numbers tab links to #500's and #504's reports. Each PR: every row red then green, one Opus review, fixes re-reviewed, one live check on the example site.
- **Bugs that only the live/browser checks found:** #497's blank home (`frappe.ui.Tabs` `$el` is jQuery; the test stub made it a node); filtered links losing their query string; a CSS hide rule outranked by Frappe's; #504's export refusing a chosen group (Desk sends the Link document name); report links on the entity basis losing filters (a Basis `on_change` refreshing during Frappe's route-filter application threw "Filter missing" and stopped `run_serially`). Lesson: stubs of Frappe UI classes must behave like Frappe (tests now load Frappe 16.55.2's own tabs.js); browser-check every report link.
- **Follow-ups filed:** konsol#499 (statement reports open on an undeclared period), konsol#502 (Business Combination FVA/totals/Desk precision still at the cent), konsolidat#341 (goodwill amortisation at 2 places). Open for Deepak: the #494 worksheet layout questions (on #494), #497 cards 2 per row and how much more of #484 to absorb, whether an entity workbook's sign-off label should be the entity's own (now the group's), #260 (after #271).
- **#500 merged (06398cd6, 10 Nov) and deployed to the main example site** (Deepak Pai asked for the merge and the deploy; konsol only, chosen over also shipping konsolidat #342/#343, which stay for the next konsolidat deploy). Site backup and a rollback image tag first; `deploy.sh` exit 0; migrate clean; dbt `PASS=347 WARN=1 ERROR=0`; the Consolidation Worksheet runs for the root group's latest period (FY2025 P13: 68 lines, 45 columns, every row and column foots); about 10 s of 502s; Frappe's port still closed to the public.
- **Local example site:** branches were hot-installed for review; bring it back to main.
- **Merged 10 Nov (Deepak Pai: "merge them all, then deploy"):** konsolidat#271, konsol#503, #504, #501, #514, plus #508 earlier (worksheet period windows computed once per run: FY2025 P13 4.55 s to 0.58 s, output identical). konsol#514 adds Year (1980–2045) and Period (1–13, Open greyed until konsol#513) strips and per-user remembered filters to the worksheet, statement and drill (decision: Deepak Pai, 10 Nov; one combined strip rejected).
- **Merge lessons:** #500 and #504 each passed CI alone but broke main together (the worksheet API test's `entity_permissions` stub lacked #504's `assert_entity_access`; fixed by konsol#515). #504 and #514 merged as text with two `onload` keys in the statement and drill, where the second silently replaces the first; `test_period_report_wiring` caught it, and one onload now awaits the strips' setup and then runs `sync_required`. After merging one PR, merge main into the next and run the full suite before merging it.
- **Deployed 10 Nov late to the main example site** (Deepak Pai: "merge them all, then deploy"): konsol 475ada60 and konsolidat 204da7a (#271, plus #342, #343 and #346, which were on konsolidat main). Site backup and a rollback image first. dbt `PASS=348 WARN=0 ERROR=0`; 66 amount columns widened to Decimal(38, 4) by #271's pre-hook, row counts unchanged; the FY2025 P13 statement identical to the cent before and after; worksheet 0.7 s; period-strip bundle served; about 8 s of 502s. The other two example sites stay on 9 Nov main (konsol b8e9a25): deploy them only when asked.
- **Local example site back on main (11 Nov):** konsol main copied into the backend and worker, migrate clean. `bench build --app konsol` builds the Desk bundles but its Close-app `yarn build` step can be OOM-killed (exit 137) when the second local stack is running; the committed Close build is used.
- **Next:** konsolidat#260 (after #271, now merged); konsol#513 (P0 "Open" on the strip); follow-ups konsol#499, #502, konsolidat#341. On the main example site the statement's residual is the CTA and current-year result accounts not yet declared in Close Settings (site set-up, not a code change).

**Pick up here (9 Nov 2026, evening):** everything of 9 Nov is recorded: #117 pairs 1–3 on all three example sites (entries below), #117 Q1 B / Q2 A recorded not built, the public-text rule applied to files, PR bodies and comments, konsolidat#340 filed. One operational item is held in private notes, not here. Next build per #424: #428.

**Update (9 Nov 2026): open items closed out, and decided one by one.** Deepak Pai, 9 Nov, item by item:
- **Both local test stacks: upgraded to main** (konsol 828b9389, konsolidat a90626f). The older one's code had been behind its database since the #484 rollback (60 main files missing). Each stack: site backup and an app tarball first, then main's konsol tree copied in, migrate (clean), dbt `PASS=347 WARN=1 ERROR=0`, `reconcile_all`. Backend, worker and scheduler: 980/980 files identical to main.
- **konsolidat#321 (Mini Group example): reviewed and merged** (282d354). The loader's `acquirer_entity` / `disposer_entity` resolve to `acquirer_node` / `disposer_node` (konsol main has both). Unknown codes are named and not posted. No findings. Main merged in; the binary template was regenerated, not picked. Onboarding suite: 61 OK. The calendar now passes konsol's fiscal-structure validators (Activity ends on the year end; Closing is that one day).
- **konsolidat#339: merged (a90626f) and deployed.** A new site refuses an unset `ADMIN_PASSWORD`, `admin123` or a `not-stored-here` placeholder, and `init.sh` no longer prints the password. `deploy.sh` accepts `FRAPPE_PORT=host:port` (`scripts/frappe-url.sh`). Red 7/7, then green 7/7. Deployed with a full `deploy.sh` on the main example site (backup first), which also shipped #117 pair 3 and #321 there: done 9 Nov 2026 at about 18:35 UTC: konsol b8e9a256 and konsolidat 282d354, `deploy.sh` exited cleanly, the start-up check passed at once with the application port bound to the host only, and dbt `PASS=347 WARN=1 ERROR=0`. Afterwards all three example sites answered `ping` over HTTPS, and Frappe's port stayed closed to the public.
- **Hosted server hardening (8 Nov, approved):** the application port is no longer reachable from outside the host (only the reverse proxy reaches it), and remote login is key-only.
- **Left as decided:** the trial site's demo mode stays on with its hourly reset off ("leave it like that"); #484 (dashboard trial) stays open.
- **Next session:** the open questions on #494 (TB view), #495 (entity P&L from the TB), #496 (reports and Excel; `statement_api.export_statement` exists but has no Desk button) and #497 (tabbed home: `frappe.ui.Tabs` in a Custom HTML Block, spike first). Then konsolidat#271 (TB amounts at Decimal(38, 4)): its rebase onto main is local and unverified, in `docker/worktrees/k256`. Then #260 (#245 option D, dbt half).
- **Housekeeping left:** the local worktree `mini2` and the merged remote branches `example/mini-start-activity-close` and `mini` (the permission check refused the deletion). #183 is closed: it documented the abandoned konsol-exec.

**Update (9 Nov 2026): the main example site runs #117 pairs 1–3 (konsolidat 282d354 + konsol b8e9a25).** Deepak Pai approved the deploy ("2. Ok"). Two deploys ran in sequence: first konsolidat 1260dd14 + konsol 828b9389 (state and site backup saved first, previous image kept under a dated rollback tag, cache cleared before migrate, migrate clean, unscoped build PASS=347 WARN=1 ERROR=0, `has_partial_full_link = 1` → 0 rows, ~9 s of 502s), then a second session's deploy to the current mains (migrate clean, PASS=347 WARN=1 ERROR=0); Deepak Pai accepted the second as authoritative. All three example sites answer 200. The aquila-bike and Mini Group sites followed the same evening (previous images kept under dated rollback tags): aquila-bike migrate clean, `dbt build --full-refresh` PASS=347 WARN=1 ERROR=0, FCTB vs `model/expected.json` 1,469 cells 0 diffs ≥ 0.01, golden copy retaken, ~15 s downtime; Mini Group (own image rebuilt, release includes #487 so its hot-patch is gone) migrate clean, PASS=347 WARN=1 ERROR=0, cash at Close 2,330,000 and owners' equity 3,440,000 unchanged, ~21 s downtime. `has_partial_full_link = 1` flags ABSE's 14 rows on aquila-bike (a 70% full subsidiary: the column marks any full link below 100%; the refusal test only fires for a proportional entity, and passed) and 0 rows elsewhere. Two operating lessons (private notes): never move the dbt project folder while the stack runs (the backend keeps the old mount); after a git checkout, chown the dbt project before migrating. Found: `demo.sh on/off` exits with an error while reloading web workers on the v16 image (the switch still takes effect; `on` then skips the reload and timer steps): konsolidat issue filed. Decisions of the day on #117 (Q1 B, Q2 A) are in the register below.

**Update (8 Nov 2026, night): #117 pair 3 merged — `proportional` is an IFRS 11 joint operation.** konsolidat#330 (1260dd14, squash of the `k117-pair3` integration branch: #326 #327 #328 #329 #332 #333 #334 + 46896a29) and konsol#490 (c5fd050e). Design §7 option A, chosen under the 5 Nov standing rule; Deepak Pai, 8 Nov: "build pair 3 now". Task file `.claude/memory/active/tasks-117-pair3.md` (plan, three review rounds, lessons).
- **Computed:** layer 1 carries a `proportional` entity at the operator's share (`group_amount = translated × eff`, IFRS 11.20) with `nci_amount = 0`; the CTA plug follows at share; NCI attribution and schedule post nothing for it; IC pairs with a joint operation eliminated at `least(share_a, share_b)` on matched, difference and unrealised-profit legs (IFRS 11.B34–B37); loader, template and the offline aquila replica accept and mirror it. konsol: the #432 guard and the Method Declaration refusal are lifted (konsol#429 closed by this).
- **Refused by name (until built):** a joint operation reached through a `full` link below 100% (`has_partial_full_link` on `gold_entity_ownership`, `assert_joint_operation_path_has_no_partial_full_link`; konsolidat#331 is the build); a Business Combination into / Business Disposal of a joint operation, incl. a step from one that ended in the previous non-Closing fiscal period, from a submitted or draft period, or from a proportional Method Declaration on the group or any ancestor root (konsol `joint_operation_model.py`; dbt `assert_acquisition_accounts_declared` / `assert_disposal_accounts_declared` are the backstop); an ownership step or method change on a joint operation (`assert_no_ownership_step_on_partial_full_subsidiary`, adjacency = continuous ownership, not TB presence).
- **Review:** three Opus rounds (A–I, J–Q, R–X), 24 findings, all fixed except O (mixed-group fixture numbers asserted only via its eight tests), Q (konsolidat#336), X (a declared joint operation acquired before its first TB is seen by konsol, not by dbt until a TB arrives). Fixes introduced two highs (J, K) and two more highs in their fix (R, S): re-review every fix round.
- **Live proof (full local build, same data):** control build PASS=344 ERROR=0 vs branch PASS=347 ERROR=0, two-way EXCEPT 0 rows in all seven gold tables (4467 CTB, 5750 FCTB, 579 IC, 576 recon, 121 FX, 121 ownership, 0 attribution). Zero `proportional` rows in the data tested: no number changes.
- **Follow-ups filed:** konsolidat#331 (JO through a partly owned sub), #335 (an ending link does not derecognise; a JO has no exit journal: today "end the Ownership Period" leaves its balances in the history), #336 (unrealised profit for a `none` buyer, pre-existing).
- **Upgrade:** deploy konsolidat then konsol; first build after deploy unscoped with `--full-refresh` (new column on `gold_entity_ownership`); pre-check `count(proportional ownership_periods) = 0` (true everywhere today). The example hosts are still on pairs 1–2.
- **Lessons:** a fixture that builds only `+<model>` lets an unexpected existing test fail silently (the gate judges `expect` lines only): build through the FCTB where the model feeds it (that is how PRD-15's 100% test was caught). Concurrent fixture gates collide on `zzg_*` (one spurious pass seen): serialise or retry.
- **Decided 9 Nov (Deepak Pai):** #117 Q1 → B (historical-rate key drops the group), Q2 → A (compute konsolidat#331); recorded on #117, neither scheduled. Still open: merge konsolidat#321.

**Update (8 Nov 2026, late): Close dashboard trial (#484) rolled back on the main example site; the PR stays open, do not merge.** Deepak Pai asked for a screenshot-style Close home on a branch, tried on the main example site. Built as a standard Page `konsol-dashboard` (branch `home-dashboard`, head 26ef1685). Live, the head selectors reloaded the page in a loop (~12 `get_home` calls/s per tab, backend ~160% CPU), and browsers kept the old script in `localStorage["_page:konsol-dashboard"]` through `clear-cache` and `reset_metadata_version`. Deepak Pai: "instead of fixing.. lets go back". The site was restored from a snapshot (code + DB), then `reconcile_all`. The issues comment ([#484 comment](https://github.com/grynn-in/konsol/pull/484#issuecomment-6724440099)) lists the seven issues: the loop (fixed on the branch), the page-script cache (needs a design answer), links not opening (undiagnosed), a covered link, the margin (fixed), Dashboard/Home overlap (Deepak's call), and the IC tile cost. Memory: `project-home-dashboard-trial`.
- **The main example site is not on a branch:** `apps/konsol` is git HEAD `v16-migration` plus ~262 uncommitted hot-patched files, ~60 files behind main.

**Update (8 Nov 2026, evening): the example hosts redeployed for #117 pairs 1–2; the aquila-bike example's live site reloaded from a fresh site.** Deepak Pai: "2 - redeploy, 3 - Yes" (konsolidat#321 is his to merge).
- **Main example site:** `deploy.sh` with konsol main c98596f4 + konsolidat main 499ffaf; migrate clean (cache cleared first, konsol#470); the deploy's unscoped `dbt build`: `PASS=344 WARN=1 ERROR=0`, `gold_nci_attribution_journal` and `gold_fully_consolidated_tb` created; `regenerate_vars` left the vars block unchanged; `reconcile_all` run once (konsol#487); FCTB nets to zero per (group, period) over 47,307 rows. A local edit on the deploy checkout (`dbt_project.yml`: the `gold_disposal_adjustments` tag) was re-applied after the pull.
- **aquila-bike example's live site:** FRESH site, `dbt_project` = main's copy, the regenerated aquila-bike workbook + 13 TB files loaded headless (138 entity-periods, 0 not ready), `regenerate_vars` + `regenerate_model_domains`, both Build Approvals Completed, one `dbt build --full-refresh`: `PASS=344 WARN=1 ERROR=0`. **FCTB vs `model/expected.json`: 1,469 cells, 0 differences ≥ 0.01** (comparison script in the session scratchpad: group by period, account, adjustment_type). Demo user recreated (System User, EPM Analyst + Entity Accountant).
- **Defect found by the reload, fixed in konsolidat#325 (3fbc9bd):** the onboarding template had no `to_currency` column for `Historical_Equity_Rates`, which konsol requires since konsol#374 (b); all eight rates were refused ("To Currency is required"). The sheet gains the required column, the generators write the group's reporting currency, the sheet key now includes `to_currency` and `rate_date` (konsol names a rate by them; the review found the old key would have skipped a second currency or tranche silently), help text follows konsol's rule, three master workbooks regenerated. Test first (`tests/test_historical_rate_to_currency.py`, red then green), suite 44 OK. **No CI workflow covers `excel/onboarding`** (path filters): the local suite is the only gate; worth a workflow. Follow-up: a determinism test for `examples/aquila/Aquila_Group_Master_Data.xlsx`, which had silently fallen behind the generator since #280.
- **Not redeployed:** the Mini Group example's live site (already on main + the #487 hot-patch).
- **Open for Deepak:** merge konsolidat#321; #117 pair 3 (`proportional`); the historical-rate join question on #117.

**Update (8 Nov 2026, afternoon, later): the Mini Group example's live site rebuilt with the extended Mini Group; a pair-1 defect fixed.** Deepak Pai asked for two more companies under Mini Holding AG (Services, Parts) and Mini Holding as acquirer/disposer. konsolidat PR #321 (still open, Deepak's to merge) now has five entities: HOLD (holding company with its own books, no revenue) owns SVC Mini Services B.V., PRT Mini Parts GmbH, DSP (sold 30 Dec) and ACQ (bought 1 Feb) through ownership links (`owner_entity = HOLD`); the template and loader gained `acquirer_entity` / `disposer_entity`. DSP is a real sale of the entity (100% of the shares), not a carve-out. The site was rebuilt from scratch (konsol main f15b09e incl. #485, site recreated). Live: every subsidiary 100% `full` on one path MINI → HOLD → entity; PASS=225 WARN=1 ERROR=0; group cash at Close 2,330,000, owners' equity 3,440,000 = the README.
- **Pair-1 defect, fixed in konsol#487 (cfd6de9a):** submitting an Ownership Period did not rebuild the path closure (`consolidation_ancestry`); only the group's `on_update` did. A link whose owner is another entity (HOLD) therefore left every path on the tree parent, every subsidiary resolved to 0% / method `none`, `assert_ownership_chain_complete` failed and the FCTB was never built, until `reconcile_all` ran. Pair 1's live proof could not see it (every live link equals the tree). Now `on_submit`/`on_cancel` queue the same rebuild under the group's dedupe key; live A/B on the local test site in the PR comment. **Upgrade:** a site that has links owned by entities should run `konsol.clickhouse.reconcile_all()` once after deploying #487. The Mini Group example's live site is hot-patched with the file.
- Other: konsolidat#323 merged (macros default `var('dimensions', [])`); konsol#485 merged (vars always carry `dimensions`).

**Update (8 Nov 2026, afternoon): the Mini Group example has its own live site.** Deepak Pai asked for another live site with the simpler example; demo mode OFF.
- **Build:** fresh clone of konsolidat main (0b7b61b) + konsol main (e6bd203), its OWN image built from them, so it runs #117 pairs 1 and 2 while the other example hosts still run this morning's build (pre-pair-1).
- **Data:** konsolidat PR #321 (Mini Group: HOLD, ACQ bought 1 Feb 2025 for 1.2m + 50k costs, DSP sold 30 Dec 2025 for 1.0m; EUR only; three periods). Loaded with `konsol_load.py` headless. Both Build Approvals Completed; `dbt build`: PASS=344 WARN=1 ERROR=0. Warehouse = README arithmetic: goodwill 200,000, FVA 100,000, costs 50,000 expensed, disposal gain 160,000, consolidated cash at Close 2,060,000, owners' equity 2,940,000. **#321 is still open for Deepak to merge** (the classifier refused an unrequested merge); its calendar was fixed on the branch (Activity ends 31 Dec: konsol requires the last Regular period to end on the year end, the Closing period is that one day).
- **Found and fixed on the way:** (1) a site with no Dimension got a vars block without `dimensions` and `dbt parse` failed (`'NoneType' object is not iterable`): konsol#485 (merged, 4be6e39e) always writes `dimensions: []`; konsolidat#323 defaults the macros. (2) A fresh clone's `dbt_project` is root-owned; dbt (uid 1000) exits 2 silently: `chown -R 1000:1000`. (3) The repo's committed vars block carries three EXAMPLE dimensions; a new site's first governed build fails on `gold_spread_budget` until `konsol.dbt_config.regenerate_vars` runs, then the bronze incremental tables need one `--full-refresh`. (4) `assert_declared_historical_has_a_rate` warns for same-currency entities → konsolidat#324.
- **Open:** DSP is still listed in the Closing period by `gold_entity_ownership` (window tested on the period's date, 1 Dec for P13); harmless here (its Close file nets to zero on the balance sheet), noted on #321. Journal-layer P&L (gain, costs) stays open at year end (konsolidat#316).

**Update (8 Nov 2026, midday): #117 pair 2 merged — subsidiaries at 100% with an NCI line, eliminations in full, the aquila joint venture.** konsolidat#322 (0b7b61bf, squash of the `k117-pair2` integration branch: #297 #298 #307 #308 #314 #315 #317 #319 #320) and konsol#479 (93933303). Decisions by Deepak Pai on konsol#117: 7 Nov option A; 8 Nov: konsolidat#204 → **(a)**, which **supersedes decision 12** of 13 Sep 2026 (intragroup balances eliminated in full, IFRS 10.B86(c)); the aquila example is demo data, verified live on the aquila-bike example's live site; konsolidat#279 defect 3 included. Task file `.claude/memory/active/tasks-117-pair2.md` (plan, review notes, CI gotchas). Agents ran on Sonnet, the review on Opus (Deepak Pai, 8 Nov: "use a lower class model if the plan is well built").
- **Warehouse rules now:** layer 1 `group_amount = translated_amount` for every consolidated row; `nci_amount = translated × (1 − eff)`; new FCTB layer `nci_attribution` (`gold_nci_attribution_journal`: Dr retained earnings for the minority's result with year-end close rows excluded, Dr CTA for its CTA movement, Cr the group's `nci_account`); IC eliminations in full (one view, kinds matched/difference; `ic_elimination_nci` retired); the equity method ignores year-end close rows; the NCI schedule's `share_of_profit` excludes the close and `nci_closing_balance` is cumulative over non-equity balance-sheet rows; partial-share ACQUISITIONS accepted; refused by name: disposal of a partly owned subsidiary / partial disposal / retained interest (konsolidat#310), an ownership step on a controlled subsidiary (#318), an unmarked year-end close on a partly owned subsidiary.
- **Tests:** `assert_group_equals_translated_for_full`, `assert_nci_equals_translated_times_minority`, `assert_nci_attribution_equals_minority_result` (per line), `assert_nci_account_declared_for_partial_subs` (error: a group with a partial `full` sub must declare `nci_account`; the chart must flag a retained-earnings account), `assert_closing_period_activity_on_partial_subsidiary`, `assert_no_ownership_step_on_partial_full_subsidiary`, `assert_ic_eliminated_in_full`, `assert_cash_flow_excludes_nci_attribution`, `assert_equity_method_ignores_close_rows`. Retired: `assert_nci_plus_group_equals_translated`, `assert_group_amount_formula`, `assert_ic_nci_line_nets_zero`, `assert_ic_nci_leg_entity`. The IC integration suite (`tests/integration/ic_decisions_expectations.py`) proves eliminations in full.
- **Onboarding:** `Ownership_Periods.owner_entity` (blank = the owned node's tree parent), new `Method_Declarations` sheet; the loader keys periods on the owner node, merges declarations onto the group node, keys journals by a `[journal_ref]` description prefix (konsol#481 asks for a real field). aquila-bike: ABJV (NL, EUR) held 30% ABDE + 30% ABFR, equity, declared at AQBIKE (IFRS 11.7); ABSE at 100% with the NCI line; NCI at 2024-12 = 2,752,660.58 = 30% of ABSE's net assets; twelve-line P&L net result 33,869 at 100%, attributable to NCI 807; replica deterministic. **The aquila-bike example's live site has NOT been reloaded yet** (see below).
- **Live proof (local test site, PR #322 comment):** the branch changes nothing on this site (every link is 100%): branch vs a control build of the merge-base on the same data → 0 differing rows in the consolidated TB, the fully consolidated TB and the NCI schedule; `gold_nci_attribution_journal` created with 0 rows; `Done. PASS=344 WARN=1 ERROR=0` (the WARN is the pre-existing `assert_declared_historical_has_a_rate`, 16 rows). The site's warehouse was stale before the run (4 CTB rows and 4 acquisition rows of drift, all data); it is now built on main's models. ClickHouse `EXCEPT` gave false zeros on these wide tables: compare with `sipHash64(toString(tuple(cols)))`.
- **Upgrade, in this order (the example hosts run konsol through #465 and konsolidat 10ad6b4, i.e. BEFORE pair 1 and pair 2):** (1) pre-checks on each site: every group with a `full` entity below 100% declares `nci_account` on its root; `silver_main_accounts` has an `is_retained_earnings = 1` account; `SELECT count() FROM epm_staging.ownership_periods WHERE consolidation_method = 'proportional'` = 0. (2) Deploy konsolidat then konsol (pair 1's upgrade order applies first: migrate → owner patch → reconcile → ALTERs → re-sync, before the dbt build). (3) ONE unscoped `dbt build` before any scoped Close Run (the CTB pre_hook rewrites every slice; `gold_nci_attribution_journal`, `gold_ic_eliminations`, `gold_fully_consolidated_tb` rebuild); require `OK created … gold_nci_attribution_journal`, ERROR=0, FCTB Σ = 0 per (group, period). (4) aquila-bike example: load the regenerated aquila workbook into a FRESH site (the opening journal and the ABDE/ABFR trial balances changed; a re-upload of a submitted period is skipped), build, compare with `expected.json`.
- **Follow-ups filed:** konsolidat#309 (schedule vs `nci_account` under full goodwill), #310 (partial disposals / retained interests), #311 (minority's share of equity movements, proration), #312 (unrealised profit to NCI), #313 (fixture-gate twin of the IC integration proof), #316 (journal-layer P&L never closed to retained earnings at year end — exposed by #279's fix; ABPT's FY2023 pickup sits in open P&L), #318 (ownership step rebalance); konsol#481 (journal reference field). Pre-existing: `tests/test_materiality_literal.py` fails on main (`assert_hierarchy_node_as_of.sql`).
- **Next per #424:** pair 3 (`proportional` for IFRS 11 joint operations: layer-1 branch `group = translated × eff`, `nci = 0`, deals into a joint operation refused, the #432 guard lifted), then #428, #111 with #255, #348 S1 onward. Open for Deepak on #117: may the historical-rate join drop the owning group.

**Update (8 Nov 2026, morning): #117 pair 1, the ownership graph, merged.** konsolidat#291 (f728d593) then konsol#449 (7f3e6bd2); design in [#117 issuecomment-6712396812](https://github.com/grynn-in/konsol/issues/117#issuecomment-6712396812), decision A by Deepak Pai, 7 Nov. Task file `.claude/memory/active/tasks-117-pair1.md`.
- **Model:** Ownership Period is the link (`owner_node` → owned node; `owner_group`, `owner_data_area_id`, `owner_label` derived). A node no submitted link names is owned by its tree parent. `konsol/ownership_graph_model.py` is the ONE edge rule, read by `ConsolidationGroup.build_rows` (closure, one path per `path_id`) and by the link's cycle check. Only a node that defines its own group code starts a path (live closure 1003 rows, one per pair; starting from same-code nodes double-counted, #452).
- **Refusals by sentence:** owner = owned, different root, total issued > 100% over overlapping windows (submitted holders + this document only), a link that closes a ring (walked over submitted links plus drafts, under the `tabDocType` lock and one locking read of the links), `proportional` (#432). New rows are named `OP-{owner}-{owned}-{ISO date}`; the 329 old names stay.
- **Method:** `Consolidation Method Declaration` child table on a group node (`method_declaration_model.py`); dbt macro `ownership_resolution` sums Π link pct over paths, `DECLARATION_TRIGGER_PCT = 50`, `gold_entity_ownership` gains `path_count`, `direct_owner_count`, `method_source` ('link' | 'declared' | 'undeclared'); an undeclared multi-path entity resolves to method `none` and `assert_method_declared_for_multi_path` fails. Tests `assert_effective_ownership_is_path_sum`, `assert_ownership_paths_acyclic`, `assert_tree_node_reached_by_links`.
- **Deals and Desk:** Business Combination `acquirer_node`, Business Disposal `disposer_node`; the Desk ownership change lists one holding per (entity, group, owner) and carries `owner_node`. It cannot add a second owner yet (#467).
- **Live proof (local test site, before/after, in #449 and #291):** 329 periods, 1003 closure rows, 122 ownership rows at 1.0, 4471 consolidated TB rows, Σ group = Σ translated, NCI 0, two-way EXCEPT empty; full `dbt build` PASS=335 WARN=1 (pre-existing) ERROR=0.
- **Upgrade, in this order:** deploy both repos together; `bench migrate` (patch `add_owner_to_ownership_periods` fills every period's owner from its tree parent, or stops naming the period; a cancelled period it cannot fill is skipped and logged → `after_migrate` reconcile → `ensure_reference_tables` issues the ALTERs: `ownership_periods` gains `owner_group`, `owner_data_area_id` appended to the sorting key, `consolidation_ancestry` gains `path_id`, `link_owner_group`, `link_owner_data_area_id`, new table `consolidation_method_declarations` → re-sync) **before** the next `dbt build`. A stale `ownership_periods` key refuses the sync by name (`SortingKeyStale`). The example hosts have not been updated.
- **Follow-ups filed:** konsol#467 (Desk: add a second owner), konsolidat#292 (WARN test for a declaration on a single-path entity), konsolidat#293 (fixture in the live same-code shape), konsolidat#294 (`assert_equity_rate_coverage` assumes one group currency, pre-existing). Open for Deepak on #117: may the historical-rate join drop the owning group (pair 1 kept it).
- **Next per #424:** pair 2 (konsolidat#204 (a) layer 1 at 100% + NCI line, aquila-bike ABJV; depends on konsolidat#279), pair 3 (`proportional` for IFRS 11 joint operations), then #428, #111 with #255, #348 S1 onward.

**Update (8 Nov 2026): worktree cleanup; the rest is for a new session.** Deepak Pai asked to remove the worktrees that are stale, committed, pushed or merged to main.
- **Removed:** 419 worktrees and 416 local branches (konsol 456 → 36 worktrees, konsolidat 18 → 6, both counts including the main checkout). A worktree was removed only if all of these held:
  1. it was clean, ignoring `__pycache__` and `.pytest_cache`;
  2. **either** `git merge-tree --write-tree origin/main HEAD` returned origin/main's own tree (merging it changes nothing, so squash merges count), **or** its HEAD is a merged PR's `headRefOid`, or an ancestor of one (`gh pr list --state merged --json headRefOid`);
  3. no running process had its cwd inside it (`lsof -d cwd`).

  Each was re-checked for changes just before `git worktree remove --force`, then `git branch -D`. Write such loops as **bash** scripts: in zsh a loop variable named `path` overwrites `PATH` (the first attempt failed that way and removed nothing).
- **Second pass, same day (Deepak Pai chose "Remove all", "Delete all 77", "Delete all 137"; the locked ones "Wait for it to end"):** every leftover was compared with origin/main before removal. Nothing removed was unique work:
  - The 24 dirty worktrees were residue (iCloud " 2" copies, generated `.d.ts`, `.venv`, `uv.lock`, a `zz_` script, trees with hundreds of files deleted, a stale copy of main's dbt files in konsolidat `v16-image`) or edits main already has: #305 A20 `period_items`, A38 `reader.line_num`, C22's re-read of the intercompany line at sign-off, A16b's zoned times.
  - The 7 unmerged-commit worktrees were superseded: #401 merged as #402 (its leftover `docs/excel-addin.md` was moved out by #395); #370 deleted the Approvals report; the first close period lives in Close Settings, not EPM Settings; main has both statement reports; #358 chose its own sort orders. One line was not carried: `close_event.reminders()` has no `order_by` (its callers do not depend on order).
  - Removed: 30 worktrees, 7 orphan `bench-15/wt-305-*` folders with no `.git`, the 2 session leftovers, 276 local branches (konsol 248, konsolidat 28: merged by the test above, or between 84% and 100% of their added lines in main (`t/189-*`), or closed as superseded (#349, #350, #352 and konsolidat #236), or abandoned (konsol-exec WIP, the Win98 wizard #294)), and 133 konsol remote branches whose head is a merged PR's head. Every deleted SHA was saved before deletion.
  - Kept: konsolidat `docs/site-update-sep13` (#183), `k245-dbt-layers` (#260), `k256-decimal-scale` (#271), all with open PRs.
- **Left:**
  - 7 konsol worktrees locked by Claude session pid 89630 (running since 4 Nov): `agent-a05fcccdc0c09c9db`, `-a08eb5846261cf653`, `-a64380ec115157be3`, `-a73c3f063ed7212cb`, `-aa4d739dd21481a3b`, `-aa8488fb20cbfc416`, `-aec9abcc4f3e9a9ee`. All are merged or superseded. Remove them with `git worktree remove` once that session has exited.
  - konsolidat remote branches `k117-pair1`, `k117-p2-k1`, `-k2`, `-k3` (PRs #291, #306, #308, #307, merged 8 Nov). The first delete failed and the auto-mode classifier refused the retry; delete them by hand.
  - `k117-p2-konsol` belongs to the pair-2 work in progress.

**Update (8 Nov 2026, morning): the example hosts deployed; K tile; Setup page; open items.**
- **Merged:**
  - #465: the K tile is #0C5C56 with rx 4, and its logo URL carries `?v=` (bump it with every logo edit).
  - #469: the Konsol Setup page is grouped (Needs you / Done folded), with collapsible rows, a progress bar and Expand all. Not yet on the example hosts.
- **Deployed (Deepak Pai, "Both stacks, demo first"):** konsol main through #465 plus konsolidat main 10ad6b4 on the main example site (deploy.sh) and the aquila-bike example's live site (migrate).
  - dbt PASS=331 WARN=1 on both. Aquila-bike matches expected.json (1,512 cells, 0 diffs).
  - Cube removed.
- **Upgrade gotcha (konsol#470), resolved upstream:** a release that adds a module needed `bench clear-cache` **before** `bench migrate`, or the new module's doctypes, sidebar and workspace were not imported (demo needed a second migrate). Frappe >= 16.60.0 rebuilds the map at migrate start (frappe/frappe#44902); konsol's floor is now 16.60.0 and a temporary `before_migrate` guard refuses the migrate on an older Frappe, naming the module and the fix (Deepak Pai, 27 Nov 2026: options A + D).
- **Open, for Deepak Pai:**
  - konsol#466: review of the approval and status patterns (Workflow vs Actions menu vs submit vs lifecycle; seven items).
  - Restyle the plain Planning, Structure and Data home pages and the Handbook block? (asked, not answered)
- **Filed:**
  - konsol#470 (module sync)
  - konsolidat#295 (the historical-rate test flags same-currency entities: 156 / 163 false warnings)
  - konsolidat#296 (`demo.sh on` leaves `/try` at a cached 404 until `clear-website-cache`)

**Update (8 Nov 2026, small hours): rail, Planning and Desk look, #454–#463.** Every item below was decided by Deepak Pai on 7 Nov 2026 (record: #443 comments; memory `decision-desk-ia-rail`) and checked live on the local test site.
- **Rail:** Close · Planning · Structure · Data · Info. "Handbook" is titled Info (#454).
- **Planning (#460, option B; rejected A two rail entries, C Forecast doctypes, D unfiltered duplicates):**
  - Budget is replaced by one Planning entry: Budget and Forecast sections filtered by a fetched read-only `scenario_type` on Budget Cycle, Sheet and Annual Input, plus a Shared section (Scenarios, Spread Profiles, All Cycles / Sheets / Annual Inputs).
  - `Scenario.validate` refuses a type change while it is referenced, using locking reads; the copy is taken under `LOCK IN SHARE MODE`.
  - `Budget Cycle.scenario_id` is `set_only_once`.
  - Accepted risk, documented in `scenario.py`: a cycle save and a concurrent type change can deadlock (1213, nothing stale).
  - Patches: `backfill_planning_scenario_type`, `delete_budget_rail`.
- **Sidebar look (#455, #456, #458, #461, #463):**
  - Section headings are a band in `--konsol-brand-strong` with white text and a white chevron (the `<use>` stroke too), 24px tall with 2px gaps.
  - `keep_closed` on every section; a user's own open/close state in localStorage wins.
  - Scoped by `.body-sidebar[data-title]` to the shipped titles (`test_konsol_sidebar_look.py`).
- **Whole Desk (#461):** `konsol_theme.bundle.css` sets Frappe's radius variables to 2px. `--radius-full` stays, so avatars and pills stay round. Rejected: konsol pages only.
- **My Work (#457):** each card is a `<details>` showing only its heading; Expand all / Collapse all in the top bar; 2px corners. This applies to all three columns.
- **CSS bundles (#462):** the three stylesheets are `konsol_*.bundle.css`, named bare in `app_include_css`, so each build gets a hashed URL and no hard refresh is needed. The image builds them in `bench get-app`.
  - Live hot-patch: `docker cp` the `.bundle.css`, then `bench build --app konsol` in the backend container (it also rebuilds close-ui), then `frappe.clear_cache()`. Frappe's manifest entries were checked unchanged.
- **Upgrade:** `bench migrate` (both patches, the sidebars, workspaces and Dock). Deploy rebuilds the image for the bundles.
- **Live site note:** the local test site's code is behind main. These changes were installed by targeted import, not a full migrate.

**Update (7 Nov 2026, late night): Desk IA (konsol#443) merged as #451 (5ec72b7d).** The rail no longer shows module names (Konsol / EPM / Pipeline, two of them computed sidebars), plus a stray Konsolidat workspace.
- **Decisions (Deepak Pai, 7 Nov, on #443):**
  - Rail Close / Budget / Structure / Data / Handbook. Rejected: Setup, Integration.
  - Ownership Periods under Structure. Handbook is its own rail entry.
  - The Dock returns, superseding the 5 Nov no-dock test.
  - Waiting shortcuts take the one doctype label, with no "waiting" suffix, up to 23 characters. This replaces #439's short nouns.
  - Mechanism from the Fable 5.1 review: a shipped Dock plus sidebars per module, not navigation-only modules with `code_only_modules`.
- **What ships:**
  - `konsol/dock/konsol/konsol.json`.
  - Sidebars Close (Consolidation), Budget (EPM), Structure (new module **Structure**, `konsol/structure/`, sidebar and page only) and Pipeline (rail row titled "Data", because Frappe owns the module name Data).
  - Landing workspaces Budget, Structure and Data.
  - `konsol/desk_labels.py`, one label per doctype, pinned by `test_desk_navigation.py` (each non-child doctype on exactly one sidebar; one sidebar per workspace module; `modules.txt` matches).
  - Patch `delete_konsolidat_workspace`. `after_migrate` no longer rebuilds Konsolidat; `dashboard.py` stays only for `retire_allocation`.
- **Why Structure is its own module:** the review found that a sidebar lists every workspace of its module, so with Close and Structure both in Consolidation the Structure page opened under Close.
- **Live (local test site):** I imported the navigation records only, because that site's code is behind main. `get_bootinfo` shows the five-row dock, each doctype in its shell, and each sidebar claiming only its own pages.
  - I deleted a site Custom Sidebar on that site only, at Deepak's choice. It reordered the old computed Pipeline list.
  - The site's Module Def "Structure" was created by hand for the check; migrate creates it elsewhere.
- **Upgrade:** `bench migrate`. It creates the Module Def, imports the Dock, sidebars and workspaces, and runs the patch. A site's own Custom Sidebar on the old Pipeline or EPM sidebar still applies on top of the shipped one; delete it if the order looks wrong.
- **Not verified:** `/desk/data` in a browser (the review traced `router.js` and found no misroute), and the install.py change under a real migrate.

**Update (7 Nov 2026, night): Konsol home look and feel, #438, merged as #439 (6dc91190).** Deepak Pai asked to "improve the look and feel of the home page". Presentation only, no data contract or policy change: `konsol/public/css/konsol_desk.css` (hooked by `app_include_css`, every rule scoped to `body[data-route="Workspaces/Konsol"]`, Frappe variables only) turns the six band pills into stat values and gives section headers a Brand Colour rule; the checklist block gets a progress bar and two columns above 720 px with its order unchanged; the workspace reads band → checklist → Waiting for approval → Monthly close → Close trends, the eight waiting shortcuts carry noun labels at three per row; three charts set `axisOptions` so x labels read "FY2025 P01" in full. `test_konsol_home_look.py` pins the scope, the order and the labels. Measured live after (1456 px): cards 104 px with a 17 px value, checklist 441 px (was ~600), no truncated shortcut title. Left as filed on #438: the page repeats the sidebar's Approvals and Monthly close lists (a content decision for Deepak Pai), and frappe-charts clips a legend of six or more series (no option). Upgrade: `bench migrate` re-imports the workspace, the charts and the block; nothing else.

**Update (7 Nov 2026, night): #424 wave 2 merged: #374 (b) and the Cube removal; #117 design posted.**
- **#374 (b):** konsolidat#287 (replaces #285) + konsol#436 (8d3d77bc). Historical Equity Rate stores a required `to_currency`; its name carries it; the warehouse joins a rate on (owning group, entity, account, `to_currency` = the consolidating group's reporting currency); `assert_declared_historical_has_a_rate` names the missing (group, currency) pair. Review round: seven findings fixed (a stale ClickHouse sorting key now refuses the sync by name, `SortingKeyStale`, visible in `check_health`). Live: 37/37 rates filled and renamed; `gold_consolidated_trial_balance` identical before and after (4471 rows, EXCEPT empty both ways).
  - **Upgrade, in this order:** deploy both repos together; `bench migrate` (patch `fill_historical_rate_to_currency` → `after_migrate` reconcile → `ensure_reference_tables` issues the one `ALTER TABLE … ADD COLUMN to_currency, MODIFY ORDER BY (…, to_currency)` → re-sync) **before** the next `dbt build`. A build before the migrate fails loudly with `Unknown identifier to_currency`. If the ALTER did not land, the rates table is refused by name at every sync until fixed by hand.
- **Cube removed:** konsolidat#284 (dddb7802), decision konsol#232. Upgrade: redeploy with orphan removal (no volume; `CUBEJS_*` lines in `.env` inert). The example hosts have not been updated yet.
- **#117 design comment** posted ([issuecomment-6712396812](https://github.com/grynn-in/konsol/issues/117#issuecomment-6712396812)): Ownership Period gains `owner_node`; Method Declaration child table on the group node; eff = Σ over paths of Π link pct; cycles refused by name; seven fixture shapes; aquila-bike gains ABJV. Two picks under the 5 Nov standing rule, open to overrule before their pairs: konsolidat#204 → (a) layer 1 at 100% + NCI line; `proportional` → implement for IFRS 11 joint operations. **Open for Deepak:** may pair 1 drop the owning group from the historical-rate join (narrows #374's recorded key). Next: pair 1 (the graph), then pair 2 (#204 + ABJV), pair 3 (proportional); #428, #111, #348 S1 follow per #424.

**Update (7 Nov 2026, late): #424 build wave 1 is merged.** #431 (#107 item 1, entity TB relabel), #432 (#429, `OwnershipPeriod.validate` refuses `proportional` by name), #433 (#106, seeded `forecast_input` Dataset; flat and hierarchy forecast reads agree), #434 (#169, a dimension Custom Field whose column is missing is repaired in the sync, or reported by name). Each PR body holds its red/green run and live A/B. Upgrade: `bench migrate` (seeds the Dataset); nothing else. Next: #374 (b) stored `to_currency` (task file `.claude/memory/active/tasks-374-to-currency.md`), konsolidat#283 Cube removal, then the #117 design comment.

**Update (7 Nov 2026): decision round #424 — nine decisions recorded; build starts.** Deepak Pai decided konsol#106, #107, #113, #117, #374, #348, #232, #111 and #169 on 7 Nov; each record is an issue comment, listed in the decisions register below. konsol#424 indexes the round and holds the build order: #169 column guard, #106 forecast Dataset, #107 relabel and #429 refuse `proportional` first (small, independent); then #374 (b) before #117; konsolidat#283 Cube removal; the #117 design comment; #428; #111 with #255; #348 S1 onward. Both running stacks report Frappe 16.55.2 / Python 3.14.7 (measured 7 Nov): the "live is still v15" notes were stale.

**Update (7 Nov 2026): demo mode, branch `demo-mode` (PR pending, live verification pending).** Deepak Pai decided (7 Nov): a public trial of a shared, hourly-reset site, built on main behind a site_config key, with demo user roles **EPM Analyst + Entity Accountant**. Rejected: a demo-only branch (a fork to maintain; the aquila-bike example's live site runs the main image) and a read-only demo user.
- **Built in konsol:** `konsol/demo_mode_model.py` (the pure rule `decide`: refused when the key is unset, the user is missing, disabled or not a System User, or holds Administrator / System Manager / EPM Admin); `konsol/demo_mode.py` (`try_demo`, a Guest GET that logs in as the demo user through Frappe's login manager and redirects to `/desk`, a bare 404 on refusal with the reason in the konsol log; `end_sessions` for the off switch); `/try` (`konsol/www/try.py` + `try.html`: one button while on, Frappe's 404 while off). Nothing else in konsol reads the key; `test_demo_mode_endpoint.py` pins that.
- **Switch:** `bench --site <site> set-config demo_user <email>` turns it on; `bench execute konsol.demo_mode.switch_off` (user disabled, every session ended) and then `set-config demo_user ""` turns it off. INSTALL.md, "Demo mode".
- **Tests:** `test_demo_mode_model.py`, `test_demo_mode_endpoint.py` (stub `frappe`), `test_try_www.py`: red before the implementation (0/25), green after.
- **Review of PR #421 (9 findings), all applied on the branch:** the rule is an allow-list (`DEMO_ROLES` + `FRAMEWORK_ROLES`; Script/Website/Report Manager and any other role refused and named); `decision()` returns the User row's canonical name, which `get_roles` and `login_as` receive; `try_demo` is `frappe.rate_limiter.rate_limit`ed to 10 per 60 s per IP, sets `frappe.local.flags.commit = True` after `login_as` (the Activity Log row would otherwise roll back with the GET), logs nothing when off and `.error()` when the key names a refused user (INFO never shows at the default level); `end_sessions` loops past `clear_sessions`' 100-per-call limit and returns the number removed; `switch_off` (disable the User, then end its sessions) / `switch_on` exist because v16 caches site_config per worker for 60 s, so the off order is `switch_off` then unset the key; the two tests that could not fail now raise in `else`; the key sweep is `\bdemo_user\b` over every source file. INSTALL.md carries the 60 s window, the commands, the rate limit, the log behaviour and that a v15 stack has no `/desk`.
- **Pending:** live verification on the aquila-bike example's live site: with the key unset, `/try` and `try_demo` answer 404; with the key, `/try` is 200 with the button and `try_demo` is 302 to `/desk` as the demo user; `end_sessions` logs the demo user out. The deployment side (konsolidat `docker/demo/`: `demo.sh on|off|snapshot|reset|status`, the hourly systemd timer, the maintenance page) is a separate PR.

**Update (5 Nov 2026, night): approvals in the record's Actions menu; the Desk can upload trial balances (#370, merged 69be0ad6).** Deepak Pai asked for approvals to work the way they do in the compliance app (5 Nov).
- **Approvals:** a reviewer opens the sidebar's **Approvals** section (lists filtered to what is waiting, Builds included), opens the record, and picks **Actions → Approve / Reject**.
  - The form asks `approval_api.approve_mode` (GET) whether a self-approval reason is needed.
  - The Approvals Script Report is gone; the patch `delete_approvals_report` deletes it.
  - Rejected: Frappe Workflows on the rate doctypes. Code creates and submits Ownership Periods and rates directly, and a workflow refuses new documents in any state but its first.
- **Trial Balance Upload** in the Desk now has **Check file** (`tb_bulk.check_upload`), **Load**, and **Resume load**. Before #370 the Desk form loaded nothing.
- **Found by a recorded browser walk (rrweb) on the v16 copy, not by host tests:**
  - `frappe.xcall` defaults to POST, so a GET-only endpoint answers 403.
  - A workspace shortcut `stats_filter` whose first filter has five elements is dropped whole by `frappe.utils.cleanup_filters`.
- **Upgrade:** `bench migrate`. It runs the patch and re-imports the sidebar and workspace.
- **Follow-ups:** #371 (server-side refusal of a sent-back draft on every submit path; the sign-off dialog should list the warnings it acknowledges; developer text on screen) and #369.


**Update (4 Nov): Frappe v16 (konsol#358).** Deepak Pai asked for konsol on Frappe v16 (4 Nov) and chose to verify it on a side-by-side stack; upgrading live in place was rejected.
- **Branches:** konsol `v16-migration`, konsolidat `v16-image` (worktree `repo/docker/worktrees/v16-image`).
- **Verified on the side-by-side v16 site** (restored from a 4 Nov backup of the local test site):
  - `bench migrate` exits 0.
  - `reconcile_all` gives 43/43 synced `epm_staging` tables identical to live v15.
  - dbt runs on Python 3.14: PASS=326 ERROR=0. A full-refresh `epm_gold` is identical to the same dbt code run under Python 3.11 (56/56 tables).
  - All 23 Close/REST/Desk requests return 200, the same as live.
  - A ZZ Entity insert/update/delete syncs to ClickHouse and back.
- **Upgrade, in this order, for an existing stack:**
  1. Take a site backup: `bench --site <site> backup --with-files`. The v16 migrate cannot be undone.
  2. In the stack's `.env`, delete the `FRAPPE_BRANCH` line or set it to `version-16`. Live's `.env` pins `version-15`; `deploy.sh` refuses to run until it is changed (konsolidat#272).
  3. Rebuild the image and run the configurator. It runs `bench migrate`.
  4. Desk links move to `/desk`; old `/app/...` URLs redirect.

**Update (12 Oct): konsol#305 D2 follow-ups on branch close-d2fu (PR pending).** Decisions by Deepak Pai: budget out of D2 (9 Oct, #305; epic konsol#348); #332-2 upload counts derived on read (9 Oct) and #332-2-D1 Desk status (12 Oct); #312-3 rate correction supersedes on approval (9 Oct) narrowed by #312-3b no undo by cancel (12 Oct); #317 warning only (9 Oct).
- **What ships:**
  - S14: a period counts as signed only when its latest run is signed. S9: the grid TB cell carries `status`. S17: deadline `text` only when undeclared. U14: Approvals detail re-reads on reload.
  - #311/F13: the rate gate and the Rates screen name an entity with no functional currency. #317: a TB partner on an allow_ic 0 account is a warning (single and bulk upload). #290: a Consolidation Group node named by an Ownership Period cannot be deleted or re-keyed. #332: a resumed upload never reloads a cancelled TB; counts and status derived on read ("Cancelled" when all were cancelled; Desk list column "Job status").
  - #312: correct an approved group rate in the close app (Correct / Edit / Delete, old → new on the cell and in Approvals, "replaces / replaced by" in the audit trail). Approval cancels the replaced rate in the same transaction; a correction cannot be cancelled — fix it with another correction.
- **Upgrade:** migrate (Group Exchange Rate `supersedes`; Trial Balance Upload virtual `loaded_count` and "Job status" label). The approver of a correction needs Cancel on Group Exchange Rate as well as Submit (EPM Admin and System Manager have it today). The old stored `loaded_count` column stays, unread (`bench trim-tables` removes it).
- **Open (Deepak):** #312-S3 — may an approved rate still be plain-cancelled in Desk (leaving the key with no rate)? Recommended ★ refuse every plain cancel. First close period: live says FY2024 P12, #303's note said FY2025 P7 — not traced to a decision.
- **Not covered:** the close app's own TB check shows no warnings (the new #317 warning appears on upload, not there).
- **Local test stack:** backend and worker run close-d2fu (54b8828a); Group Exchange Rate, Trial Balance Upload and Consolidation Group reloaded.

**Update (7 Oct): konsol#305 Delivery 2 wave 5b is on branch close-d2w5b (PR pending).** Decisions by Deepak Pai on #305: S8-1, 1.5-1, 2.4-1, 4.2-1 (6 Oct); Q1-1, Q2-1, Q5-1 and the 4.2 wireframe (7 Oct); R52-1..4 (7 Oct, issuecomment-6038773696). Claude's engineering calls are logged in archive/konsol-305-d2/tasks.md and r52-fix-plan.md.
- **What ships:**
  - **S8:** a draft IC Balance that has a matching rule blocks sign-off ("approve, or delete the draft"); each IC Balance row carries `pending_rule`.
  - **1.5 Remind:** an in-app Alert to users with a User Permission directly on the entity, plus a `reminder_sent` Close Event; refused with a sentence when nobody is named. IC reminders only for pairs over tolerance (server flag per side). Shown on the TB list, grid, My work and Intercompany.
  - **2.4 deadlines:** Close Settings → Deadlines: effective-dated rules (declared working week, per-step working-day offsets, reason); holidays are declared per year in Close Holiday Calendar, and a year nobody declared reads "Holidays not declared for <year>: add a Close Holiday Calendar for <year>." instead of a due date. **Upgrade (#509):** migrate moves existing Close Settings holidays into per-year calendars; a site with deadline rules must then create a calendar (or tick No Holidays This Year) for every year its due dates reach, or those dates stay blank. If migrate prints that a year ticks No Holidays This Year, untick it and rerun `bench --site <site> execute konsol.patches.move_holidays_to_calendars.execute`. Due/overdue on the TB list, grid strip (TB, IC, journals, sign-off) and My work. Show-only; undeclared reads "No due date declared".
  - **4.2 ownership change:** Rates → Ownership "Change ownership" form (Analyst/Admin drafts, Close Lead approves). Approval ends the predecessor the day before; cancel restores it. Structural effect only (no amounts), shown in the form, Rates pending and Approvals, with "(signed … by …)" for periods that will need re-signing. Drafts are editable until approved.
  - The EPM Admin may draft IC Balances (R52-1-1). Times read day-first ("6 Oct, 10:00").
- **Upgrade, in this order:**
  1. **Migrate straight after deploy.** It adds the Close Event kind `reminder_sent`, the Close Deadline Rule and Close Holiday tables and the Close Settings Policies/Deadlines tabs, and the Ownership Period `supersedes` / `superseded_end_date` fields (blank on existing rows). Between deploy and migrate the TB list, grid, My work, Rates pending and Approvals fail.
  2. **Declare deadlines** in Close Settings → Deadlines when wanted; nothing shows a date until then.
  3. **Name people for Remind:** a System Manager gives users a User Permission on each Entity; until then every Remind is refused with a sentence.
- **Known, not fixed (HANDOFF lines from the R52 review):**
  - S9: the grid TB cell decides overdue from its label; carry `status` on the cell the next time `_tb_cell` changes.
  - S14: `latest_signed_runs` may name an older signed run when a newer one is Re-sign Needed (predates the wave; shared with #338).
  - S17: the server still sends dated deadline `text` that no screen shows; send it only for the undeclared case next time.
  - U14: the Approvals ownership detail is a snapshot a quiet reload does not refresh; its screen tests are mostly greps.
  - The scheduler container still runs older code on the local stack.
- **Local test stack:** backend and worker run close-d2w5b (47edadd5 + comments), bundle included; L52 walk 29/29 pass (archive/konsol-305-d2/l52-walk.md).

**Update (6 Oct): konsol#305 Delivery 2 wave 5a is merged: konsol #345 (f3cbace).** Deepak decided W5-1..4 "All star" on #305. Claude's own engineering calls are on #305 (issuecomment-6024201083).
- **What shipped:**
  - **9.4 sign-off reject:** the Close Lead gives a reason. The run goes back to Not signed, a `signoff_rejected` Close Event is written, and the preparer gets a "Sent back" item in My work.
  - **8.4 commentary threshold:** set in Close Settings as an amount, a percentage, or both with a combine rule. No default. A heading over the threshold with no commentary makes the close Amber and needs an acknowledgement. An undeclared threshold is a setup gap.
  - **8.5 Excel export:** the Statement, Drill and Journals sheets, with every text cell stored as text, never as a formula.
  - **5.4 IC Balance screen:** gives two blocking gaps. One is a missing unrealised-profit rule. The other is an ambiguous pair, where two or more rules match. Zero-inventory balances are skipped.
  - **6.5:** auto-reversals are visible in the period they reverse into.
  - **10.2:** the audit trail can be filtered and exported as CSV.
  - Every period label now carries its year ("FY2025 P07"). One helper builds it in JS and one in Python.
- **Also merged on 6 Oct:**
  - #327: konsolidat#245 journal-line dimensions, the UI half.
  - #336 (#334): a TB change triggers a full build.
  - #339 (#337): a calendar change triggers a full build.
  - #341 (#338): a build voids a signature only when the period's fingerprinted numbers changed.
  - #342 (#340): freshness uses `calendar_changed_at`.
  - konsolidat #262/#263 (#257/#259): the balance sheet is translated at the closing rate, and the year-end close no longer moves CTA. The restatement has been built on the local stack.
  - konsolidat#254 data fix: FY2025 P8–P12 were cancelled on the local stack.
- **Upgrade, in this order:**
  1. **Migrate.** This adds the Close Settings threshold fields, the Close Event kind `signoff_rejected`, the Assertion Run fingerprint fields, and EPM Fiscal Year `calendar_changed_at`. Its patches stamp signed-run fingerprints and calendar_changed_at.
  2. **Declare the commentary threshold.** Until then, sign-off shows the setup gap.
  3. **Declare unrealised-profit rules** for any pair that has an IC Balance.
- **Local test stack:** runs close-d2w5 1a9dd93 code (≈ main f3cbace). Close Event and Close Settings were reloaded.
- **Open:**
  - **S8:** Deepak's call on whether a draft IC Balance that has a rule should block sign-off. Recommended ★ S8-1.
  - **#344:** freshness scope.
  - **Order-gate message:** reads "P12" without the year (`signoff_model.py:181`).
  - **Inline "FY%d P%02d":** still present in some server error messages.
  - **Wave 5b:** 4.2 ownership form, 1.5 Remind, 2.4 deadlines. Needs decisions and the 4.2 wireframe.
  - **8.6 budget:** its own epic.

**Update (4 Oct): konsol#305 Delivery 2 wave 4 (E8 Numbers & commentary) is merged as konsol #326 (249b10e). Post-wave-3 fixes merged as #325.** Deepak decided W4-1..8 plus three follow-ups, all ★, recorded on #305 (issuecomment-5978518120, -5978983396). Claude's own calls are recorded in `archive/konsol-305-d2/rows-w4.md` and `tasks.md`.
- **Numbers** (`…/numbers`): a consolidated P&L and BS for a period.
  - Signs: P&L shows income positive and costs in brackets; on the BS, assets, liabilities and equity all show positive. Each heading's side comes from Main Account `normal_balance`.
  - CTA and the current-year result appear as "of which" lines under their declared accounts. An "Unmatched residual" line shows if the BS does not balance.
  - A "not included" chip lists entities in scope that are missing from the warehouse.
  - A heading opens a drill: entity, IC elimination, CTA, top-side and deal rows, then accounts, then the source TB or journals. Totals are compared unrounded, and any difference shows as a visible rounding row.
  - Commentary is kept per heading per period (Statement Commentary doctype, versioned, cannot be deleted, writes a `commentary_saved` event). It is refused once a period is Closed. Sign-off lists the headings that have no commentary.
- **Re-sign (R2b widened, W4-4):**
  - Any approval, cancel or reversal of the 7 approval doctypes after sign-off voids that period's signature and every later signed one.
  - Later period rows record "Balance carried from…", so a stale check run there cannot be signed.
  - TB Submission and TB Exception follow the same rule.
- **Before/after per heading** for unapproved journals, on Adjustments and in the Approvals detail.
- **Upgrade, in this order:**
  1. Migrate. Until then `get_signoff` returns 500 and the sign-off gate throws, because the new table and Close Settings fields do not exist yet.
  2. Set `normal_balance` on each BS heading: Debit for assets, Credit for liabilities and equity.
  3. Declare the CTA account and the current-year result account in Close Settings. Each must be a Published BS leaf under a heading.
  4. Expect voiding: Closed or Locked later periods need a reopen to re-sign, and a submit dated after the last declared period now fails.
- **Local test stack, 4 Oct.**
  - Deepak authorised (memory local-test-stack-authority): on this test site Claude may change almost anything.
  - What is now in place: merged code hot-copied, Statement Commentary table created, headings 1 Debit and 2/3 Credit, CTA 3300 and result 3100 declared, stray zz_* scripts and `konsol/close/close/` deleted.
  - Left in the containers (not ours): old bundle chunks, konsol_exec files, and the allocation doctype in the worker.
- **Data (konsolidat#254):**
  - FY2025 movements on live are not credible.
  - Every FY2010–2024 P13 is the exact negation of P12, so a cumulative BS resets each year.
  - 265 in-scope entities are missing from the warehouse entity layer.
- **Also pending:** konsolidat#245 option D is with konsol-50. My half (journal-line dimensions UI) is on branch `k245-journal-ui`; it must merge after konsol-50's `k245-journal-dimensions`, and D05 is still owed.
- **Next, not planned:** D2 P2 stories (1.5 Remind, 5.4 IC Balance screen, 6.5 auto-reversals, 8.6 budget) and D1 A39/A44.

**Update (3 Oct): konsol#305 Delivery 2, wave 3 (E5 intercompany, E6 adjustments and approvals), is merged: konsol #323 (062b421) and konsolidat #253 (bb0307e).** Deepak decided W3-1..8 on #305, all ★. Claude's own calls (W3-P1..P9, E5-P*, E6-P*, the A07 owner check, the A18 save block) are recorded on their rows in `archive/konsol-305-d2/tasks.md`.
- **Intercompany** (`…/intercompany`):
  - The screen shows pairs, a side panel and Send back, which writes an `ic_sent_back` Close Event.
  - The sign-off summary and the signature carry an Intercompany line. Over tolerance turns a Green close Amber, and signing it needs an acknowledgement. If the IC model is unbuilt or unreadable, sign-off is blocked.
  - My work gives the group roles the IC setup and tolerance gaps, and gives the Entity Accountant fix items.
  - Close Settings has `intercompany_declaration`. While it says "None in this group", publishing an Intercompany Account is refused.
  - Live today: 0 Published Intercompany Accounts, so every IC surface says "not configured".
- **Adjustments** (`…/adjustments`):
  - The Analyst drafts and edits journals: type, group, duration ("reverses in <period>" or "this period only"), the why, and the lines. Each journal shows its effect per statement heading.
  - Send for approval refuses until the journal workflow is installed. Migrate installs it.
- **Approvals** (`…/approvals`):
  - One queue covers the 7 approval doctypes. Approve and reject are gated by R2/R5. Business Combination and Business Disposal open in the Desk.
  - D2-8: a reject on a doctype without a workflow leaves the document a draft and records the reason.
  - My work gives the Close Lead "Approve N items" and gives preparers their sent-back items.
- **dbt (W3-5 C):** a cross-currency balance-sheet pair is judged against the tolerance instead of being called an fx difference.
- **Upgrade, in this order:**
  1. Declare each group's `ic_difference_tolerance` before publishing any Intercompany Account. A tolerance of 0 is undeclared and blocks sign-off (W3-6).
  2. Migrate right after deploy. Until `Close Settings.intercompany_declaration` exists, My work and sign-off throw.
  3. Migrate installs the Consolidation Journal workflow only if no journal workflow exists, inactive ones included.
  4. Deploy the dbt change (#253) with it.
- **Live stack (local), 3 Oct:**
  - The merged batch is hot-copied into the backend and worker containers, and Consolidation Group is reloaded. Not migrated.
  - Five stale bundle chunks are left on disk, unreferenced.
  - Stray scripts in `/home/frappe/frappe-bench/` (`zz_a21_check.py`, `zz_e405_check.py`, `zz_r31a_probe.py`) and the stray `konsol/close/close/` directory: delete with Deepak's OK.
- **W3-2 scope, decided by Deepak 3 Oct:** a scoped user deliberately sees each pair's `difference` (grid and `ic_sent_back` audit); hiding it was rejected (#305 issuecomment-5967445225).
- **Known, not fixed:**
  - S7: a reject on a doctype without a workflow doesn't stop a later approve from Desk.
  - The Approvals nav badge counts My work items, not queue entries.
  - An item's age differs by one day between Approvals and My work.
- Review findings: `archive/konsol-305-d2/review-w3.md`.
- **Next:** Delivery 2 P2 stories (1.5 Remind, 5.4 IC Balance screen, 6.5 auto-reversals) and Delivery 1 rows A39/A44 — not planned yet.

**Update (2 Oct): konsol#305 Delivery 2, wave 2 (E2 period grid, E4 rates and ownership, E10 audit trail), is built on konsol `close-d2`.** Decisions #305-W2-1..16 plus W2-P1/P2 are on #305. W2-16 (ownership overlap) was withdrawn; ownership must cover a period's first day, the same rule dbt uses.
- **Period** (`/close/<y>/<p>/period`): a readiness strip (open, first close, previous signed, policies, configuration, ownership, trial balances, rates, checks) and an entity grid (Ownership, Trial balance, Closing rate) with a problems filter.
  - #289 is fixed: a submitted TB for an entity with no ownership on the period's first day blocks sign-off, shows in the grid and My work, and the Entity Accountant sees "Not consolidated: no ownership for this period".
  - Live, 2 Oct: 306 entities in scope plus 2 unowned (their ownership starts 2025-12-16), so FY2025 P07–P12 sign-off is blocked until those TBs are cancelled or ownership is recorded.
- **Rates & ownership** (`…/rates`): the Analyst drafts Rate Sheets on the Desk (Pre-fill from ERP, Duplicate previous); the Close Lead approves through the Rate Sheet workflow. Pending historical equity rates and ownership periods; ownership gaps link to the Desk. No import from file.
- **Audit trail** (`…/audit-trail`): every approve, self-approve, reject, cancel, period/year close/lock/reopen, sign-off, sign-off void, TB submit/cancel and TB exception writes an append-only **Close Event** in the action's own transaction.
  - Nobody can change or delete a Close Event through the app, Administrator included. A script that catches the refusal and commits, or raw SQL, still can (W2-P2, declared).
  - Reads are scoped by entity for restricted users, through the trail API and through Desk/REST (`entity_permissions`).
- **W2-14 changes R5:** an approver who edited the draft — earlier, or in the submitting request itself — counts as a preparer, so approving it is a self-approval.
- **Upgrade, in this order:**
  1. Before migrate, run `bench --site <site> execute konsol.patches.backfill_close_events.dry_run`. Live, 2 Oct: 1,789 events would be written — 950 historic approvals as `self_approved` with `reason_not_recorded` (all were submitted by their preparer), 836 TB submits, 2 sign-offs, 1 cancel; 2 sign-off Versions of a deleted run counted as unplaced.
  2. Migrate. The patch `backfill_close_events` runs once, reloads every doctype it reads, and skips anything already recorded live.
  3. Declare Close Settings. **Live has all four undeclared** (first close 0/0, `rate_move_threshold` 0, `self_approval` blank): sign-off stays blocked, every self-approval is refused, and every rate with a previous rate needs a Reason for Change until they are set.
- **Known limits:**
  - One amount-basis change that spans several entities in a period voids the sign-off once; that event names the first entity in sort order.
  - The Close Lead's My work lists unowned entities unscoped (the existing group-persona convention).
- **Filed:** konsol#310 (BC/BD Desk reject has no reason), #311 (the rate gate skips an entity with no functional currency; 21 on live), #312 (correct an approved rate in the app); konsolidat#251 (consolidate from the acquisition date), #252 (dbt treats fiscal P as calendar month P).
- **Delivery 1 rows A39 and A44 are unblocked** (#288 merged 30 Sep); not yet built.
- **Next:** wave 3 (E5 intercompany, E6 adjustments). E5's "No intercompany accounts declared" gap must name Main Account → Allow Intercompany, in #293's wording (PR #314).
- Task file, prompt and plan: `bench-15/archive/konsol-305-d2/` (outside git).

**Update (27 Sep): konsol#305 Delivery 2, wave 1 (prerequisites), is built.** It is on konsol `close-d2` and konsolidat `k305-d2`. The decisions are on #305: D2-1..12, P21-1 and P25.
- **Consolidation Journal replaces Consolidation Adjustment** (#292, D2-1, D2-12). The journal is a header with lines. It must balance in total to the cent, and each line names its entity.
  - Only `konsol.close.approval_api.approve` and `reject` approve or reject it. A reject needs a reason.
  - The retirement patch `retire_consolidation_adjustment` refuses to run while any Consolidation Adjustment rows exist. Live has 0.
- **Reversals (#304, D2-2, D2-11, P25).** The journal names its reversal period. Approval checks that the period is declared, Regular, later than the journal's period, and Open. A cancel is refused unless the reversal period is still Open.
  - dbt posts the reversal in exactly that period.
  - Three tests guard it: the reversal exists, it lands in a declared Regular period, and it negates the original.
- **Approvals rebuild the numbers (#306, D2-10).** The six consolidation inputs, plus Business Combination and Business Disposal, request a `consolidation` build.
  - A Close Lead's approval auto-approves that build, and `Build Approval.auto_approve_reason` records why. Only konsol's trigger can set that field.
  - A reversal, or an approval absorbed into a build that is already pending, is never auto-approved.
- **R2 and R5 (D2-3).**
  - The Analyst can no longer submit Historical Equity Rate or IC Balance.
  - Close Settings has a new `self_approval` field (Blocked / Allowed with reason) with no default. One `before_submit` hook applies it to every approval doctype, with no Administrator exemption.
- **D2-9.** The 50% rate-move constant is gone. Close Settings `rate_move_threshold` replaces it, with no default.
- **Tests:** host 3181/3181 across 188 files, 60 skipped; `close-ui` 394/394. There was one batch review; its 4 should-fix findings were fixed test-first.
- **Deploy order:**
  - **On live, deploy konsolidat `k305-d2` (V01) before konsol.** Live already has the new reversal columns, and konsol's migrate drops `auto_reverse_period`, which the old dbt model still reads.
  - On a site without the new columns, deploy konsol first.
  - J05 deploys whole, so the old adjustment sync never runs beside the journal's.
- **Before the close works on live after migrate:**
  - Declare `self_approval` and `rate_move_threshold` in Close Settings. Until then sign-off stays blocked, every self-approval is refused, and every rate that moves needs a reason.
  - Check that the workspace link to Consolidation Adjustment is gone (it heals at after_migrate).
- **Open, not fixed (for Deepak):**
  - An Admin can edit an Analyst's pending journal and then approve it. The preparer is still the owner, so R5 never fires.
  - A rejected Build Approval does not undo its staging write, so the next auto-approved build picks that change up unreviewed.
  - Seven dbt tests may never fail: konsolidat#249.
- **Next:** wave 2 (E2 period grid, E10 audit trail, E4 rates and ownership), then wave 3 (E5, E6), then wave 4 (E8).
  - The wave-3 intercompany screens must show "not configured" separately from "reconciled". Live has 0 Intercompany Accounts, so `gold_ic_reconciliation` is empty by construction (konsol#293).
  - Task file, Ralph prompt and dbt gate: `bench-15/archive/konsol-305-d2/` (outside git).

**Update (26 Sep): the close app — konsol#305 Delivery 1 — is built on branch `close-d1`; the PR is next.** It replaces konsol-exec with a new SPA at `/close`: `close-ui/` is Vue 3 + frappe-ui + xstate, and the built bundle is committed at `konsol/public/close` with `build-manifest.json`. Operations happen there; configuration stays in the Desk.
- **Roles and screens:** My work, Trial balances, Checks and Sign-off.
  - Entity Accountant: upload, fix, re-upload and submit.
  - Analyst: run the checks.
  - Close Lead: sign off with a typed acknowledgement for Amber or an override for Red, close and reopen.
  - Viewer: read only.
- **Proven live** by four scripted browser walk-throughs, with no workaround. Evidence is in the session scratchpad `c1/run4/`. The scripts are `scripts/close_c1_setup.py` and `scripts/close_c1_cleanup.py`.
- **Tests:** host 3015/3015 across 181 files, 60 skipped; `cd close-ui && node --test src/` gives 394/394.
- **Removed:** konsol-exec, `home_api`, `home_model`, `control_api` and `scripts/hot-deploy-exec.sh`. The workspace tile is now "Close" → `/close`. Bulk TB upload remains in the Desk (Trial Balance Upload).
- **Doctypes touched:**
  - **Operational:** Assertion Run (sign-off, results, scope, log and title frozen outside their writers; deleting a finished run is refused), Trial Balance Submission (`uploaded_on_behalf`; row checks shared with the app), and the new TB Exception.
  - **Config:** the new Close Settings (first close period), `Entity.reporting_frequency`, and three read-only fields on EPM Fiscal Year Period (`data_changed_at`, `data_changed_by`, `data_change`).
- **Upgrade steps for an existing site after migrate:**
  1. Declare the first close period in Close Settings. Until you do, no Regular period can be closed or locked, and the error says so.
  2. Set a reporting frequency on every in-scope entity (328 on live). Sign-off stays blocked until they are set.
  - `/konsol-exec` bookmarks now return 404.
- **Decisions built in:** all are on konsol#305 and in memory.
  - #298-T1, the technology choice.
  - #303-3a: first close period, order and TB completeness.
  - #305-R2b-3: a signature covers only the data its run checked, recorded on the period row.
  - #305-R5a: the first close period is locked once used.
- **Open:**
  - A39 and A44 wait for konsol#255 / PR #288.
  - #306: staging-build scope, and a delete queues no build.
  - #304: auto-reversal.
  - konsolidat#248: check descriptions.
  - A run that finishes after a TB change does not prove the checks read that TB, because the TB reaches the warehouse only after its build runs. This is the freshness question, not yet filed.

**Update (25 Sep, later): konsol#255's reporting leg is PROVEN.**
- **Result:** on live intake (run by the worker), one account split across two dimension values reaches gold, and the hierarchy rolls it up: ZZALL 950 = ZZNORTH 700 + ZZSOUTH 250. The dbt branch `k255-dbt-dims` was built into scratch schema `epm_k255`.
- **Proof needed a fix:** the upload refused a split account until PR #302.
- **PR #296 fixes #295:** a Dimension that ends up Published gets its column, however it got there.
- **Both PRs** merge into `k255-tb-dimensions`.
- **Filed:** konsolidat#246, konsol#299, #300, #301.
- **Unexplained:** the scheduler container runs TB code that matches neither main nor the branch.
- **Detail:** `.claude/memory/active/k255-dimensions.md`, "READ FIRST".

**Update (25 Sep): konsol#255's reporting leg is open, reconnoitred, and NOT built.** Full detail in `.claude/memory/active/k255-dimensions.md`; read that before touching it. The headline is a blunt live check that reframes the work: **there is no dimension or hierarchy data on the live stack at all.** All 47,308 rows of `gold_trial_balance` carry `''` in every `dim_*` column; `epm_staging.reporting_hierarchies`, `gold_reporting_hierarchy`, its closure table, and `gold_tb_at_hierarchy_node` are all **zero rows**. The rollup has never produced a row on live for any dimension, TB-sourced or ERP-sourced. So the leg is not "deploy and look" — it needs ZZ data created through the real admin flow (a Dimension, a Reporting Hierarchy with members, a TB upload) before a dbt build can show anything.

Two facts found while tracing it. **The TB path has no separate gold fork:** a submission merges into the ledger at silver (`silver_gl_entries.sql:196`, marked `posting_type = 'Trial Balance Submission'`), so `gold_trial_balance` and everything downstream is the TB path. And **`var('dimensions')` is generated, not hand-maintained** — `Dimension.publish()` runs `dbt_config.regenerate_vars()`, which splices the managed block of `dbt_project.yml`; since `/home/frappe/dbt_project` is a bind mount of `konsolidat/repo/dbt_project`, publishing a dimension on the live stack edits the konsolidat repo working tree on the Mac.

**Correction to the 25 Sep record: the earlier live A/B probe was reported "fully cleaned" and was not.** `dim_zz_probe` was still in `dbt_project.yml` in the container and uncommitted in the repo — written there by the probe's own `publish()` through that bind mount. I had checked ClickHouse and the Frappe records but never the file the generator writes. Reverted 25 Sep; the next probe's cleanup must include it.

**Update (22 Sep, later): the two deploy-path defects are fixed and merged (konsolidat#242 as `a73e143`, closing #239 and #240).** `deploy.sh:395` now writes its dbt log to `mktemp "${TMPDIR:-/tmp}/konsolidat-dbt.XXXXXX"`, and `docker/frappe/Dockerfile` installs `file`. Two lines. Red-then-green measured on GNU coreutils 9.1, in a root container and as a normal user.

**Do not add `set -o pipefail` to `deploy.sh`.** konsolidat#239 suggested it and it would break step 5: the step reads `${PIPESTATUS[0]}` on purpose so `docker compose … | tee` reports dbt's status rather than `tee`'s, and then tells a compilation error (abort the deploy) from data-quality failures on demo data (tolerate). Under `pipefail` with `set -e` the script exits at the pipeline and that classification never runs — the bug konsolidat#139 was filed for. Three tests in `tests/test_deploy_portability.py` exist to keep it out.

**Two claims in those issues did not survive measurement, and both PRDs record it.** #239 said the deploy "still exits 0": it exits **1**, because `deploy.sh:14` sets `set -e` and line 395 is top level. It reads as 0 only through a pipe. #240 said the missing `file(1)` breaks `./deploy.sh restore --from <path>`: it does not — `deploy.sh:87-128` never calls bench, it pipes the dump into the `mariadb` client and `curl`s the ClickHouse natives. What it breaks is `bench restore`, which is what the 22 Sep rebuild actually needed.

**konsolidat#240 ships with no automated test, deliberately.** Three guards were written for it and all three were parsers that read the Dockerfile. The last one passed `RUN apt-get install -y curl && echo 'writing file' > /tmp/x` with the package absent, and failed a correct Dockerfile with a blank line inside a continuation — wrong in both directions. A guard that can pass while the bug is present is worse than none; it is the shape konsol#248 and konsolidat#227 were filed for, and #240 is itself an instance of it. The only honest check is to build the image and look, and nothing in CI builds it: **konsolidat#244**. Until then `file(1)` on the demo stays a hand-install that the next image rebuild discards and restores.

**The lesson, because it cost five review rounds and 31 findings — every one in the guard tests, none in the two fixes.** Three separate times the guard contained a worse bug than the one it watched, the worst being a capture that would have executed `$(mktemp -d && chmod 777 /tmp/x)` on the CI runner. **When a guard cannot understand a line, refuse loudly; do not parse harder.** An annoying red is cheap; a green on a broken line is what this project keeps filing issues about. The rule is written into the test module.

**Filed along the way, all open:** konsolidat#241 (a restore smoke test — back up a seeded site, restore it, assert a row count), **#243** (nine shell scripts have no portability guard; do it with shellcheck, not another hand-written parser), **#244** (the Frappe image is never built in CI, so nothing can guard what it contains).

**Two live findings recorded 22 Sep. Five issues came out of them, all open.**

*Budget and forecast.* Every budget table on the live site is empty — `budget_annual_input`, `budget_monthly_input`, `gold_spread_budget`, `gold_budget_at_hierarchy_node`, `silver_budget_entries`, all 0 rows. `gold_variance_analysis` holds 47,308 rows (the trial-balance count) with `budget_amount` NULL in all of them. **That is correct output, not a defect (Deepak, 22 Sep): no budget means budget zero, so unbudgetted actuals are an adverse variance.** What is undecided is the other side: konsol *refuses* such a read (`"No active budget scenario belongs to FY{year}"`) while Cube, Excel ODBC and any direct ClickHouse reader see the correct adverse variance. Same data, two answers by door. Also: **there is no budget intake** — no upload, no `budget_bulk.py`; budget arrives cell-by-cell through the Excel add-in or hand-typed in the Desk. And **forecast is not a thing to build**: no doctype, no model, no table, no Dataset with `scenario_key: "forecast"`, so a flat forecast read is refused; `HIERARCHY_SCENARIO_CONFIG["forecast"]` is byte-identical to `["budget"]`. konsol#106 is a decision, not a build.

*konsol-exec.* A full task inventory was taken from the code. **What it does that the Frappe Desk cannot is three things:** set a build's stage range (`from_stage`/`to_stage` are enqueue arguments, not fields on `Pipeline Run`), the live step rail with per-step Retry/Resume, and the one-file-many-entities TB loader. Everything else has a Desk equivalent, and much of the app *is* the Desk — every month-queue action is `window.open('/app/…')`. Of ~30 xstate states across its five machines (not six), **five** reflect server state; `closeMachine` (338 lines) has none. Defects found and not yet filed: five writes reachable by GET (`send_reminder`, `start_run`, `retry_step`, `resume_run`, `cancel_run` — three of which defeat the rollback with an explicit commit); three reads with no role guard at all (`get_snapshot`, `get_run_detail`, `get_run` — any authenticated user can read run console logs and every process's blockers); a green toast saying "Reminder sent" when `send_reminder` only writes a log line; the closed-period guard is dead because the app sends neither `fiscal_year` nor `fiscal_period`; two buttons labelled "Build" that create materially different runs; `runExecMachine` and `runDetailMachine` have zero tests.

**Filed 22 Sep, from reading the demo rather than the code.** Opening
`/konsol-exec/2025/0` beside `/konsol-exec/2025/1` showed two byte-identical
pages, and pulling that thread produced five issues, two of which outrank most
of what is on konsol#216's triage:

- **konsol#289 — a valid trial balance for an entity with no ownership period is
  accepted, then silently dropped.** Measured on the demo: 20 submitted, Valid
  trial balances across `CA_OVIVO` (FY2025 P07-P12), `US_OVIVO` (same) and
  `US_CHAMP` (FY2013-FY2020 P12). The close reports `41 of 306 in` for Jul 2025
  while two of those entities submitted for that exact month — they are in
  **neither the numerator nor the denominator**, because every count is scoped to
  `in_close = leaves & covered` (`home_api.py:253`). The only trace is a queue
  row reading "Ownership missing", which looks like a setup chore. This is data
  loss with no signal, in accounting software.
- **konsolidat#245 — nine of `gold_fully_consolidated_tb`'s ten layers hardcode
  blank dimensions.** One `dim_select`, nine `dim_empty_strings`: IC eliminations
  (both legs), CTA, top-side, equity method and all four deal journals. So
  slicing the consolidated TB by any dimension returns **entity balances only**,
  and every adjustment falls in the `''` bucket. Separately,
  `gold_tb_at_hierarchy_node` reads `gold_trial_balance` — the entity-level fact —
  so a management hierarchy never meets an elimination at all. **This is a
  decision, not a defect**: three candidate policies are on the issue, and it must
  be settled before konsol#292's child table is built.
- **konsol#290** — `Ownership Period.consolidation_group` is required,
  unvalidated free text, and part of the document name. A typo creates submitted
  ownership that covers nothing, so the queue keeps saying "ownership missing"
  while the record plainly exists.
- **konsol#291** — the close queue renders one configuration gap as N recurring
  monthly tasks. All 30 items on the demo are period-invariant (23 entities with
  no ownership period at all, 5 date-anchored rates, 2 placeholders), and every
  fix is a `window.open` into the Desk with no refetch.
- **konsol#292** — `Consolidation Adjustment` is a journal line, not a journal:
  one account with both a debit and a credit, and a two-sided entry is two
  documents sharing a free-text `journal_id`. Nothing checks the journal balances
  until a dbt test after the build, and the demo shows `Assertions: Not run`.
  Submit approves one leg. Zero rows exist on either site, so the restructure is
  free today and the warehouse contract does not change.

**The demo's numbers, for whoever looks next.** 329 active non-group entities,
306 with ownership covering the month, 23 without. At most 41 of the 306 have
ever delivered a trial balance (FY2024 P12 and FY2025 P07-P12); every other
period reads `0 of 306 in`. So the close is permanently red for reasons that are
mostly data, not code.


## Decisions register

Every decision the user has made, newest first, with where the full record
lives. **This table is the index; the issue comment named in the last column is
the record.** A decision not in this table has not been made — do not infer one
from code, and never attribute a decision to the user that is not recorded here.

The project memory under `.claude/memory/` is git-ignored and is **not** visible
to anyone else, so nothing is considered recorded until it is in an issue
comment and listed here.

| date | decision | record |
|---|---|---|
| 7 Nov | **Decision round of 7 Nov 2026** (nine decisions below) is indexed by konsol#424, which also holds the build order. | konsol#424 |
| 7 Nov | **Forecast is its own scenario word**, answered by a seeded create-if-missing `forecast` Dataset on `gold_spread_budget` (`has_layer`, `has_scenario_id`, default measure `period_amount`). Dropping the word in favour of budget + forecast Scenario id (the proposal) was rejected. | konsol#106 (issuecomment-6711033817) |
| 7 Nov | **Snapshot decisions: option B.** Relabel the entity TB template now; decision 2 is a subset of konsolidat#221; the Consolidated TB and entity TB become spilling `K.CTB` / `K.TB` (currency mandatory), retiring the snapshot, `build_snapshot`, the 10,000-row cap and #108 → konsol#428. A, C, D rejected. | konsol#107 (issuecomment-6711034000) |
| 7 Nov | **The management TB is superseded**: one TB, dimensions are columns (#255), division is a declared Dimension; "division required on P&L only" moves to #111. Closed. | konsol#113 (issuecomment-6711041406) |
| 9 Nov | **Historical-rate key drops the group** (#117 Q1 → B): entity + account + target currency + date; A (keep the node group) and C (key by the reading group) rejected. Recorded, not built. | konsol#117 (issuecomment-6748041711) |
| 9 Nov | **Joint operation through a partly owned subsidiary is to be computed** (#117 Q2 → A, konsolidat#331): line share, minority = line share − eff; keeping the refusal (B) and a declared share (C) rejected. Recorded, not built. | konsol#117 (issuecomment-6748041711), konsolidat#331 |
| 8 Nov | **`proportional` is an IFRS 11 joint operation** (#117 §7 option A under the 5 Nov standing rule; "build pair 3 now"): operator's share of each line, no NCI, IC at the operator's share; a joint operation through a partly owned subsidiary, deals into/out of one, and steps on one are refused by name (konsolidat#331, #335). | konsol#117 (pair 3: konsolidat#330, konsol#490) |
| 7 Nov | **Ownership is a graph**: ownership links with a path-sum, built directly. "Child table now, graph later" and a child table alone were rejected. Design comment precedes the first PR. | konsol#117 (issuecomment-6710853612) |
| 7 Nov | **A historical rate carries a stored, required `to_currency`**; the join is keyed by it; a patch fills the live rows from the virtual value. Lands before #117. (a) and (c) rejected. | konsol#374 (issuecomment-6711042052) |
| 7 Nov | **Budget BUD-1 to BUD-7, all as proposed**: CSV canonical with Excel writes; entity grain; translation policy per Cycle with a Budget rate type; a declared Approved Budget; target scenario with interim; any account; signed like actuals, favourability in three states. Later halves: #425, #426, #427. | konsol#348 (issuecomment-6710950019) |
| 7 Nov | **Do not wire Cube** is ratified, and Cube is removed from the stack (konsolidat#283). The `cube_type` field stays. | konsol#232 (issuecomment-6710994066) |
| 7 Nov | **Dimension `[None]`: option B.** An explicit Unassigned member in the hierarchy roll-up (built with the #255 reporting leg); `scope` is superseded by the `in_*` flags; **enforcement is report, not reject**, superseding the 11 Sep "reject at load". A, C, D rejected. | konsol#111 (issuecomment-6711042303) |
| 7 Nov | **A Custom Field whose column ALTER failed is guarded now** (`has_column` in the dimension Custom Field sync, all three doctypes), independent of #348. Closing it and folding it into the budget epic were rejected. | konsol#169 (issuecomment-6711053355) |
| 6 Oct | **An .xlsx number is read at Excel's 15 significant digits**; CSV stays exact (option #180-9). | konsol#180 |
| 6 Oct | **A TB line with more decimals than its currency allows is refused**, naming the line; amounts are never rounded at intake (option #180-5). | konsol#180 (issuecomment-6010973398) |
| 5 Oct | **A trial balance balances exactly** in its declared currency's minor unit; no tolerance. | konsol#180 |
| 5 Oct | **An Entity with no Functional Currency is refused at TB intake**; no ERP fallback. | konsol#252 (issuecomment-5988966288) |
| 18 Sep | **The DAG orchestrator is kept and layered on the governed build.** A multi-step close *requests* Build Approvals; Build Approval stays the only thing that invokes dbt. `Pipeline Run` splits into `Close Run`/`Close Step` (orchestration) and `Build Run`/`Build Step` (renamed). Deleting the DAG, making it primary, and running both in parallel were all rejected. | konsol#258 |
| 18 Sep | **Materiality floor is group-declared, defaulting to half the currency's minor unit.** Its own field on the group root, not an overload of `ic_difference_tolerance`. A flat 0.005 default was rejected. | konsolidat#209 |
| 18 Sep | **Partial-period treatment is declared per group** — `partial_period_treatment` = Whole period / Pro-rate by days / Stub trial balance, required once the group has a Business Combination, no default. Pro-rating for everyone was rejected: it assumes even accrual, invisibly. | konsolidat#171 |
| 18 Sep | **Every K.EPM read names its currency.** Mandatory argument, position five, no default and no omitted case. A selector (`"local"` or the group's reporting currency), never a converter. | konsol#253 |
| 18 Sep | **A trial balance declares its currency**; a mismatch with the Entity's `functional_currency` refuses the entity-period. | konsol#252 |
| 18 Sep | **The semantic model is site-owned.** Measure, Dataset, Scenario and Spread Profile are seeded create-if-missing, never force-reimported. Build Scope, Build Model, Pipeline and ISO Currency stay immutable. A per-row `owner` marker was rejected — "structural" is a dependency, not an ownership property. | konsol#230 |
| 17 Sep | **A fact's default measure lives on its Dataset** (`default_measure`), not in code or a per-scenario dict. | konsol#105 |
| 17 Sep | **The ERP staging tree is being removed.** Do not repair defects inside it. | konsolidat#221 |
| 17 Sep | **Principle: refuse what makes a number wrong, report what makes it unexplained, never let data create configuration.** | konsol#247 |
| 17 Sep | **konsol ships no Dimensions**; each site declares its own. | konsol#230 |
| 16 Sep | **Canonical intake only** — konsol does not map source codes. | konsol#218 |
| 16 Sep | **A fixed raw contract**; a configurable Source Profile was rejected. | konsol#218 |
| 15 Sep | **konsol translates, it does not remeasure.** IAS 21 step 2 only; step 1 happens in the subsidiary's own ledger. | konsol#222 |
| 15 Sep | **For multi-tenant, the dbt project moves into the Frappe app**, not ClickHouse. | see "One customer or many" below |
| 13 Sep | **FX rates have one source of truth, via konsol.** | see "Group 2" below |
| 13 Sep | **The group chart of accounts owes nothing to the ERP chart.** | konsol#182 |

### Context that changes how options are weighed

**There are zero customers as of 18 September 2026** (user, 18 Sep). Breaking
changes cost a find-and-replace inside these two repos, not a migration. Do not
down-rank an option for breaking backward compatibility, and do not propose a
version marker or a compatibility shim to protect callers that do not exist.
Prefer the correct shape now; say explicitly when a decision is cheap *because*
of this, because the cost rises with the first customer.

### Open, blocking work

| | question | blocks |
|---|---|---|
| konsol#246 | does the canonical contract need a version marker? Arguably moot at zero customers | nothing urgent |
| unfiled | the 55 `abs(a-b) > 0.01` tie-out tolerances across the assertion suite are **not** materiality and are absolute — the same defect as konsol#180 | not filed |

### Ready to build, no decision needed

**konsol#258 must land before any orchestrator work** — `definition=None` silently falls back to `plan.DEFAULT_DEFINITION`, and the `silver` and `gold` steps are the same bare `dbt_run`, so wiring `pipeline_definition` today ships a double full build.

**All of that is now done.** konsolidat#220 (it was 53 call sites across five macros in three
failure shapes, not 40 of 48), konsol#230, konsol#261, konsol#263's sibling konsol#264,
konsol#265 and konsolidat#223 have all landed. See the 21 Sep update below.

**The queue now starts at konsolidat#227** — the integration suite, which had never run, and
which reported 7 failed / 3 errored / 5 skipped the first time it was given a ClickHouse.


**Update (22 Sep): the demo was rebuilt on the canonical intake, and six defects came out of doing it.** The main example site had been six days and 53 commits behind, with three entities, one fiscal year and no chart of accounts — its data had arrived through the ERP/bronze path, which konsolidat#221 deletes. It now runs konsol `d05436b` and konsolidat `a8b552b` against 47,308 trial-balance rows and 45,928 consolidated, matching the development site exactly, on a green build (`PASS=320 WARN=1 ERROR=0 SKIP=0`). The one warning is the historical-rate gap that the development site also carries.

**The sequence, because the order mattered.** Code was pulled and `deploy.sh` run — about six minutes on a warm cache, not the ten to twenty the old note warned of. The site was then restored from a development backup, which immediately broke ClickHouse: **a cross-site restore carries `EPM Settings`, and with it the source site's ClickHouse password**, so every write-through failed with `AUTHENTICATION_FAILED` until the demo's own password was put back. `reconcile_all()` then took staging from ten entities to 329 and the chart from nothing to 87.

**The trial balances were reloaded through `tb_bulk`, not a script.** A restore brings the Frappe documents but not `epm_raw` — those rows are written once by `on_submit()`, and a restored document never submits again. Rather than call private methods, the six original `Trial Balance Upload` documents were reset and reloaded: 836 submissions, 0 failed, 36,483 raw rows, `amount_basis` = `Period-end balance` taken from the development site's claim control table rather than inferred. **The demo is therefore loaded the way a customer loads it**, and the uploads are visible in `/app/trial-balance-upload` with their reports. Two pieces of stale ClickHouse state had to be cleared first: the ERP source tables `epm_raw.general_journal_account_entry_bi_entities` and `..._entry_bi_entities`, which kept rebuilding the old demo's three entities into silver, and two orphaned rows in `epm_gold.budget_monthly_input` that no document backed.

**Six issues, every one found by running a path nobody had run.** **konsolidat#239** — `deploy.sh:395` uses `mktemp -t konsolidat-dbt`, which needs three trailing `X`s on GNU coreutils, so step 5 of 5 fails on every Linux host and `deploy.sh` still exits 0; the dbt build has never run on a server. **konsolidat#240** — `bench restore` shells out to `file(1)`, which the Dockerfile does not install, so `deploy.sh restore --from <path>` has never worked; the admin guide documents it as the recovery path. **konsol#281** — `Trial Balance Upload.loaded_count` is counted from the stored report JSON rather than from submissions that exist, so six uploads reported 836 successful loads having created nothing. **konsol#282** — `reconcile_all()` cannot clear `epm_gold.budget_monthly_input`, though it does clear `budget_annual_input`. **konsol#283** — there is no supported way to rebuild `epm_raw` from submitted trial balances. **konsol#285** — an entity cannot declare its dimension values.

**konsol#255 does not unblock management reporting on its own, and konsol#285 is the cheaper half.** A hierarchy leaf is a dimension value, and a row joins it only if the row carries that value; `gold_tb_at_hierarchy_node` filters on `where dim != ''`. If the value changes row by row — a cost centre, a department — it must be on the row, which is #255. If it is the same on every row of an entity — a business unit, a segment — then storing it once per entity and joining it on is enough, which is #285. Business unit is the second kind: all 44 entities carrying trial balances fall into one family each and never change family. **Therefore #255 alone leaves a management hierarchy empty.** #285 is also cheaper, because an entity attribute is constant per entity and never enters `silver_tb_movements` — the model #255 must widen, and the one place where a careless change leaves every amount wrong and still balanced. An implementation plan for #255 is on the issue; the join precedent for #285 is `silver_gl_entries` lines 68 and 186, which already join an entity-keyed table twice.

**Two things about the demo a later session must not assume.** `file(1)` is installed **by hand** in the running container, so konsolidat#240 re-breaks the moment the image is rebuilt. And the demo can no longer show management reporting: the previous demo could, only because its rows came through the ERP path, and moving to the supported intake traded that for working consolidation.

**Update (21 Sep): the signal phase is finished, and the install blocker with it.** Nine issues closed in three days and they were the ones everything else was waiting behind. **konsol#248** — the host runner counted a file that stopped importing as *skipped*, left it out of the denominator, and still printed `N/N passed`; its first CI run found that CI had been running **eighteen fewer test files than a laptop** (`2131/2131 across 141 files` against 159 locally), because CI had no pytest. Both now report `2360/2360 across 159`. **konsol#265** — a dbt `warn` is Amber and must be acknowledged, not reported as an error with its rows hidden; twenty of the 126 assertions are `warn`, so a sixth of the rules had been unreadable. **konsolidat#181** — CI now builds the whole warehouse on a throwaway ClickHouse. **konsolidat#178** — five singular tests had been running against stale models in a domain-selected build. **konsolidat#220** and **konsol#230** — a site with zero dimensions can build, and the semantic model is seeded create-if-missing instead of force-reimported, so a site can retire what it does not want. **konsol#261** — publishing or unpublishing a Dimension no longer empties the gold fact tables. **konsolidat#185** — the report takes its expense sub-sections from the chart's declaration rather than account-number prefixes. **konsolidat#226** and **konsol#264** — allocation and its leftover database are gone.

**What Phase 0 immediately produced: konsolidat#227.** `tests/integration` had never run — its fixture skipped the suite whenever ClickHouse was unreachable, and no job had ever supplied one. Given one, it reported **7 failed, 3 errored, 5 skipped**. Partially repaired in `81b468c`; the issue is still open and it is the last thing standing between this project and a test suite whose green means something. Do it before anything in the tiers below.

**Update (21 Sep): a full `dbt build` no longer skips the consolidation chain.** Measured on `main` (`435b968`), in a copy outside the bind mount, against the live ClickHouse: **PASS=319 WARN=2 ERROR=0 SKIP=0 in 19.85 seconds** (24s wall) across 5 incremental models, 64 table models, 9 view models and 241 data tests. `gold_consolidated_trial_balance` and `gold_fully_consolidated_tb` both built. The advice in `CLAUDE.md` to reach the chain with `dbt run --select +<model>+` was true when error-severity tests were failing and dbt skipped their children; it is not true now (konsol#276 corrects it). Scope a build to save time, not to reach the chain: **three deal-layer models are 53% of the run** — `gold_business_combination_journal` 5.5s, `gold_business_disposal_journal` 2.9s, `gold_ic_reconciliation` 2.1s — while the consolidated trial balance itself takes 0.21s.

**The two warnings that build raised are real and unaddressed.** `assert_declared_historical_has_a_rate` returned **773 rows** and `assert_equity_rate_coverage` **329**. The chart declares four accounts `fx_method = historical`; three of them carry trial-balance data, across **42 (entity, account) pairs**. Thirteen Historical Equity Rate drafts exist, all for account `3000`, and **all thirteen now validate** — konsol#240's fix (`is_group = 0` was the wrong membership test) unblocked them on 18 Sep. None is submitted, so `epm_staging.historical_equity_rates` holds **zero rows** and every one of those 42 pairs translates equity at the wrong rate. Submitting the thirteen leaves **29 pairs with no draft at all**. That is konsol#242 (derive the anchor date from the deal or the ownership start and propose drafts), which should move out of the deferred pile: without it someone hand-enters 29 rates and repeats the exercise at every acquisition.

**The ERP staging tree is half removed.** `models/staging` is down to five files from thirty; **`models/bronze` still holds sixteen models** and nothing tracks the second half. konsolidat#221 is a standing rule, not an issue with a scope. konsol#200 — build preflight still gating on Airbyte/connector status when the canonical source is the trial-balance upload — sits downstream of it.

**Update (18 Sep): the eight Business Combination drafts are no longer carrying goodwill equal to the whole consideration (konsol#260).** Three of them held a consideration and an empty Acquired Balance Sheet, so net assets were zero and goodwill had absorbed the entire payment — 13,596,000,000 across the three. Each was run through the product's own **Get Balances from Trial Balance** action (`get_balances_from_trial_balance`), nothing hand-written: net assets are now 8,606,658,301 and goodwill 4,989,341,699. All three validate cleanly and each carries a `balance_sheet_source` note naming the entity, the period derived through, the latest period with data, and the retained-earnings account the period's result was folded into. **Nothing was submitted** — submit is the approval and it is the owner's.

Three things a future session must not assume here. **The `validate()` guard already existed** and refuses an empty Acquired Balance Sheet by name, so these drafts were never submittable; the konsol#206 / konsol#207 fixes left stale *values*, not an open door, and konsol#260 needs no code change. **The five drafts with no consideration remain Draft and remain blocked**, correctly: none has a submitted trial balance at or before its acquisition period, so Get Balances cannot help them, and each needs a decision — a real deal awaiting data, or a stub to delete. Submitting one would create an Ownership Period. **The derived balances are at the acquisition period's end, not the acquisition date**; for the December deal that is the whole month's closing position, which is exactly what konsolidat#171 decided should become a declared `partial_period_treatment` policy. One of the three derives 95.7% goodwill against 26.7% and 33.7% for the others, because its entity's trial balance only begins in the acquisition year — worth a human eye before it is submitted.

**Update (18 Sep): a re-triage of every open issue, grouped by consequence, is on konsol#216** (cross-referenced from konsolidat#210). It replaces "what order should we work in" with "what does this stop": Tier 0 cannot install for a second customer, Tier 1 makes a number wrong or unreadable, Tier 2 is groups that cannot be modelled, Tier 3 cannot be operated safely. Read it before picking work — the tiers, not the issue numbers, are the point. **konsolidat#220 is the recommended start**: it needs no decision and it gates konsol#230, because removing the shipped Dimensions before the 40 trailing commas are fixed breaks every build.

**Filed 18 Sep.** **konsol#255** — a trial balance cannot carry declared dimensions while the budget path already can (`Dimension.in_budget` drives a Custom Field onto Budget Line; there is no equivalent for the TB intake), so every `dim_*` column downstream of the trial balance is structurally unfillable and any Reporting Hierarchy rolls up zero. **konsol#258** — the shipped `Group Close` pipeline's `silver` and `gold` steps are the same bare `dbt_run`, and the definition exists three times (`fixtures/pipeline.json`, `plan.DEFAULT_DEFINITION`, a mirror in `lineage.py`); not reachable today, but it must land before any orchestrator work. **konsol#260** — the drafts above.

**konsol#106 stays open and undecided, with the evidence now recorded on it.** `HIERARCHY_SCENARIO_CONFIG["forecast"]` is a byte-for-byte duplicate of `["budget"]` — same table, same measures, same flags — which argues for dropping `forecast` as a scenario rather than registering a second Dataset pointing at the same place. The issue body also claims ten Scenario records; there are three. There is no budget or forecast data on the site, so neither option can be validated. Out of scope for the consolidation track.

**Update (17 Sep): a fact's default measure lives on its Dataset (konsol#105 Decision 1, PR #249, `9903cbd`; closes konsol#104).** Dataset gains `default_measure`, a Link to Measure validated against that dataset's *own* `fact_measures` — and deliberately **not** skipped under the install/migrate/import flags, so a bad value in `fixtures/dataset.json` fails the migrate instead of installing quietly. The nine shipped datasets declare theirs. Both read paths now fill a blank measure *after* resolving the fact, through one helper each (`_measure_for` flat, `_hierarchy_measure` for the hierarchy branches of `epm_value` and `epm_batch`), so the measure that is validated is the measure that is queried — a fill confined to `_resolve_and_validate` validates one and queries a blank, which dies at the identifier check. Both hardcoded `period_net_amount` literals are gone (the string now occurs **0** times in `api.py`) and so is the whole per-scenario `default_measure` dict in `hierarchy_query.py`, which was unreachable dead code. `hierarchy_query` must not reach the registry on the request path: importing `konsol.api` there makes `test_hierarchy_query.py` stop importing on a host, which is how konsol#248 was found.

**Forecast is a scenario of its own, answered by the registry (konsol#106, decided A by Deepak Pai, 7 Nov 2026).** `konsol/defaults/dataset.json` seeds `forecast_input` (create-if-missing, konsol#230) on `gold_spread_budget`, so a flat and a hierarchy `"forecast"` read agree. Until then the registry could not answer it, deliberately: a forecast hierarchy read naming no measure errored naming the scenario, and nothing was to decide #106 by fixture. Option B, dropping the word (a forecast is a budget read filtered by a forecast Scenario id), was rejected; which Scenario ids count as forecast stays the Scenario record's business. Note #106's text is wrong on one fact: `fixtures/scenario.json` ships **three** Scenario rows (ACTUAL, BUDGET, FORECAST), not ten.

**Still split, filed as konsol#250:** the *default* now has one source of truth, but the *allowed set* does not. Flat reads validate against the Dataset's `fact_measures` ∩ Published Measures; hierarchy reads validate against the hand-written `HIERARCHY_SCENARIO_CONFIG[sc]["measures"]`. A customer declaring a legal default outside that hand-written set gets working flat reads and failing hierarchy reads.

**Four more filed this session, two of them live-data defects.** **konsol#248** — `scripts/run-host-tests.py` counts a file that fails to import as *skipped*, so the headline still reads `N/N passed` while whole files leave the run; it printed `2328/2328` with no failures while 15 hierarchy tests had silently gone. Only two files are in `MUST_RUN`. **Check the skipped list and compare totals; `N/N passed` alone is not evidence.** **konsol#251** — `_resolve_period` accepts 1–12 and `FY` expands to `(1…12)`, so fiscal period 13 is unreachable; that is the year-end close, which is *correct* to exclude for P&L but not for the balance sheet, where retained earnings' final balance lives only at period 13 (JP_ECL FY2024 account 3100: readable `2,886,469,851`, actual closing `−2,348,774,018`). **konsol#252** — a TB upload cannot declare its currency (the contract is six columns), so a USD file against a EUR entity translates at the EUR rate and trips nothing. **konsol#253** — `gold_trial_balance` has no currency column, so `K.EPM` returns unlabelled numbers across the 15 functional currencies the 44 loaded entities use.

**konsolidat#221 is a standing rule now: do not repair a defect whose only site is in the ERP staging tree — close it citing #221.** A corrective sweep already closed konsolidat#190, #173 and #206. One caveat recorded on konsol#189: two of #190's three `coalesce` sites are in `silver_gl_entries`, which #221 lists as **surviving**, and they read `entity_fiscal_calendars` — a konsol doctype synced by konsol, not ERP staging. Deleting the tree will not carry them away; PR3 is the right place to decide them.

**Update (16 Sep): the Assertion Run surface is role-gated (konsol#166, #165).** Starting a close run needs Close Lead (`EPM Admin`) or System Manager and is POST-only, because it writes: it inserts a run, commits and enqueues the suite. The launch form's options need the roles that launch pipelines, because they are read with `frappe.get_all`, which ignores permissions. Each failed step stores up to 20 offending rows from the dbt failure table, and about 30 of those tables carry an entity column while Assertion Run is not entity-scoped, so that field sits at permission level 1, granted to System Manager and EPM Admin only; the other roles keep the run, its steps and their counts. This is the app's first permission level, so it takes effect on migrate, and a test that reads the role matrix must filter permlevel rows out. A new whitelisted endpoint here needs its own `frappe.only_for`, and one that writes needs `methods=["POST"]`.

**Update (16 Sep): Excel reads and warehouse syncs (konsol#194, #231).** The Excel read helper sends its SQL in the POST body; as a URL parameter it passed ClickHouse's 128 KiB form-field limit, and every chunk of a dense sheet failed with "HTML Form Exception: Field value too long". Keep new read paths on that helper rather than building a second client. A warehouse sync no longer truncates the live table: it fills `<table>_sync_tmp` and swaps it in, so a failure part way leaves the previous rows. The temp table is dropped and rebuilt from the live one each sync, because the swap exchanges the two names and column changes only ever reach the live name. A sync forced by reconcile or a manual run now raises instead of returning quietly; a sync triggered by a document save stays best-effort, so a save never fails when ClickHouse is down. A batch read groups by fact, measure and dimensions but no longer by period: the period is selected and each row is matched back to the cell that asked for it, so a sheet of twelve months is one query, and a cell asking for a range still sums its own periods.

**Update (16 Sep): management trees are dated (konsol#220).** A Reporting Hierarchy Member has Effective From (required) and Effective To (blank = open). When a division is renamed, moves to another parent or ends, add a second row with the same Member Code; don't edit the old one. End the old row the day before the new one starts. konsol refuses overlapping rows of one code, a child whose dates its parent code does not cover, a parent cycle through dated rows, and a parent edit or delete that would leave a child without a parent. With the konsolidat change that ships alongside it, the warehouse rolls every trial-balance, budget and variance period up the tree as it stood in that period, with that period's labels. Without that change the warehouse ignores the dates, so deploy both together. The tree API takes `as_of`. Load the first customer tree with its dates; the site had no hierarchy when this landed, so nothing needed restating.

**Update (15 Sep, night): variance compares actuals with every declared budget, and konsol reads one budget at a time (konsolidat#206 + konsol#214). D365 is off by default (konsolidat#207).**

- **Variance (warehouse).** The warehouse variance models pick actuals and budgets by each scenario's declared `scenario_type` (active only), no longer by the codes `'ACTUAL'`/`'BUDGET'`. Budgets authored in konsol now reach variance. Each budget scenario keeps its own rows (`budget_scenario_id`), and actuals pair only with budget scenarios that budget that entity and year. Where a budget has no line, the budget amount is empty, not 0.
- **Variance (konsol).** konsol's variance readers (hierarchy query, `variance_analysis` Dataset, the Excel `epmVariance`) filter on one budget scenario:
  - The named one, which must be an active budget.
  - With none named, the active budget on the request year's Budget Cycle.
  - None or several are refused, with the reason stated.
- **ClickHouse errors.** A failed ClickHouse query shows only its error code and name. The full reply goes to the Error Log.
- **Deploy order.** Merge and build konsolidat first. The `budget_scenario_id` column exists only after that build. Then deploy this konsol change.
- **Also in konsolidat:**
  - A `materiality_floor()` macro replaces the literal 0.005.
  - Intercompany NCI posts to the group root's declared NCI Account. A group without one posts to the placeholder `NCI`, and a warning names it.
  - `erp_sources` defaults to `[]`: the trial-balance upload is the canonical source. List `d365_fo` or `erpnext` to build a connector's staging.
**Update (15 Sep, night): Build Approval is approved through a Frappe Workflow (konsol#215).** Approve and Reject are buttons for EPM Admin; the role and self-approval are set in the Workflow record ("Build Approval Workflow"), not in code. A new request goes in as Draft and takes the workflow's Request transition (low risk to Approved, high risk to Pending Review); the build job's own moves (Start, Complete, Fail) are Administrator-only transitions it takes under `build_lock.build_writer()`. Deploy: migrate (after_migrate installs the workflow once); a site that edits the workflow keeps its edits.

**Update (15 Sep, night 2): SCOPE DECISION — konsol translates, it does not
remeasure (user, 15 Sep). konsol#222; konsol#224 closed.**

IAS 21 has two steps and they belong to different parties: **remeasuring** local
books into the entity's functional currency happens in the subsidiary's own
ledger, before any trial balance is sent; **translating** functional into the
presentation currency is the group's job. konsol does step 2 only, which is what
it already assumed — one `functional_currency` per Entity, and a canonical trial
balance with no currency column because the amounts are implicitly in it.

**So an entity whose functional currency is not its country's currency is not a
problem to model.** 18 of 329 are like this — 14 booking EUR across Latin
America, Asia and Russia, 2 booking CNY, plus 2 with no functional currency at
all. A limited-risk distributor buying from a European principal, priced and
financed in EUR, genuinely is EUR-functional wherever it sits; so is an entity
in a hyperinflationary economy holding a stable functional currency. Their books
arrive in that currency and konsol translates.

**What is actually wrong is the chart's tagging.** Under translation-only,
`fx_method = historical` is right for **equity accounts only**; `average` for
P&L; `closing` for everything else — including goodwill and fair-value
adjustments, which IAS 21.47 makes assets of the foreign operation, translated
at closing. **The work: re-tag 14 assets and 1 liability from `historical` to
`closing`**, in the source workbook as well as the loaded chart, or the next
chart upload undoes it. Six equity accounts stay historical.

**NCI stays at closing.** `3400` being the only equity leaf not declared
historical is correct: NCI is a residual interest measured as the minority's
share of net assets, which translate at closing. Record the reasoning on the
account so nobody "fixes" it.

**konsolidat#213, found while deciding this — a latent bug that goes live on the
first deal submit.** The two repos disagree about what equity means:
`silver_main_accounts.is_equity` is `fx_method = 'historical'` (21 accounts)
while konsol's deal layer uses `account_type == "Equity"` (7). They diverge on
15. `gold_business_combination_journal` splits an acquired balance sheet on the
konsolidat definition — `-sumIf(book_amount, is_equity = 1) as net_assets` — so
land, buildings, machinery, goodwill and the intangibles would be **eliminated
as pre-acquisition equity**, and the journal's goodwill would disagree with the
goodwill stored on the document. Nothing compares the two. Re-tagging makes them
coincide, but the definitions should be separated regardless.

**Historical rates now shrink to equity only** — 6 accounts, tranched by date,
one row per account per entity per event. A fraction of the ~5,500 the
unconditional reading implied.

**Still open:** `KE_EC` and `MA_EC` have no functional currency at all, because
the ISO seed is missing KES and MAD (konsol#190) — they cannot translate until
it is fixed. Hyperinflation (IAS 29: restate, then translate at closing) remains
its own question; konsol#176 covers the FX magnitude guard's side.

**Update (15 Sep, late): the workbook ships TWO trial balances, and only the
statutory one was loaded.**

- **09_TB_STAT_Local** — entity x year x account, no dimension columns. This is
  what the 836 submissions came from.
- **09b_TB_MGMT_Local** — **55,321 rows, never loaded.** Its own header:
  *"Exploded from 09_TB_STAT_Local. Country opcos split P&L + working
  capital across the four reportable divisions using regional priors … Weights
  sum to 1 so MGMT ties to STAT by account."* Columns include `division, subdivision, region, country, platform,
  movement_type, accounting_currency, fx_method, fx_rate, scenario_id`.

**So the source DOES split within an entity** — deliberately, as a test fixture,
and it is **self-checking**, because the weights sum to 1. It is the test data
konsol#113 (TB_MGMT intake) needs, sitting ready. Do not repeat the claim that
this customer's data is dimensionless: the *statutory* TB is, the *management*
TB is not.

Measured on the stack: `gold_consolidated_trial_balance` holds 45,928 rows with
exactly **one** distinct value for each of `dim_business_unit`,
`dim_cost_center` and `dim_department` — and it is empty.
`epm_raw.trial_balance_submissions` has **no dimension columns at all**, in
either repo's DDL, so a dimension-carrying row has nowhere to land. Three
Dimensions are declared and Published; all three are unused. `Entity` has no
division / region / platform field, so the per-entity management attributes in
`02_LegalEntities` have no home either.

**konsol#220 — the division tree is temporal and konsol cannot store that.**
`03_DivisionHierarchy` carries `effective_from` / `effective_to` per node, and
its 34 rows contain four real changes: one division **renamed** on 2025-01-01;
one **elevated** to reportable on 2025-01-01; one that ran 2017-01-01 to
2024-12-31 and **ended**; and one **discontinued** 2013-04-01 to 2020-06-03 (the
same split-off the deal layer carries as a Business Disposal). A subdivision
**moves parent** in 2025 as well. `Reporting Hierarchy Member` has only `reporting_hierarchy,
parent_member, member_code, member_label, is_group`: one parent, one label, no
dates. Load the tree as it stands and 2010-2024 reports under the 2025
structure.

**The site has no Reporting Hierarchy yet, so the first tree you load should
carry its dates from the start.** There are currently **0 Reporting Hierarchies
and 0 members** on the stack, and that is the whole reason this is cheap:
nothing to migrate, no report to restate, nobody reconciling a before and an
after. It is a doctype change plus a first load that already knows about dates.

Load an undated tree first and the cost inverts — every report built on it is
computed under one structure, and adding dates later means re-deriving each of
them and explaining why last quarter's divisional P&L moved. The dates are not
something to invent later either: the source sheet already carries
`effective_from` and `effective_to` per node, waiting for somewhere to go.

The legal tree already solves the same problem — `Ownership Period` is dated and
consolidation resolves it per period (`macros/ownership_resolution.sql` is the
pattern to copy).

Workbook reference sheets are in the container at `/tmp/refdata/ref/` (21 CSVs).

**Update (15 Sep, night): deal inputs are declared, not inferred (konsol#206, #207, #203, #205, #204, #208).**
- A Business Combination with an empty Acquired Balance Sheet is refused. Until now it validated whenever the entity had an earlier trial balance, with net assets of 0 and goodwill equal to the whole consideration (#206).
- **Get Balances from Trial Balance** (Draft only) fills the Acquired Balance Sheet from the warehouse trial balance (`epm_gold.gold_trial_balance`, cumulative through the last period before the acquisition period, the same cut-off the warehouse uses; konsol#406). It folds the period's result into the chart's Retained Earnings Account and places the declared **Fair Value Adjustment Total** on the group's Fair Value Adjustment Account, or spreads it by a **Fair Value Allocation Profile** (#207, #208). The lines stay editable, and **Balance Sheet Source** records where they came from. On save, the lines' fair value adjustments must add up to the declared total.
- Acquisition costs can be capitalised only under a Local framework; IFRS and US GAAP expense them (#203).
- NCI measurement can be set per deal with **NCI Measurement for This Deal**; blank uses the group's value, and US GAAP allows only full (#205). Under full with less than 100% acquired, the deal must declare **NCI Fair Value**. konsol no longer grosses the consideration up (#204).
- Review hardening: the button runs only on a Draft (not Pending Approval), accepts POST only, and saves unsaved edits first. Net assets are translated from the entity's Functional Currency at the acquisition period's closing rate. The retained-earnings account is taken from the trial balance's own chart. Accounts the chart does not have are refused by name. A Fair Value Adjustment Total that disagrees with the lines warns on a Draft save and is refused at approval.
- Write-through: `epm_staging.business_combinations` gains `nci_measurement` and `nci_fair_value`, added on migrate. konsolidat's acquisition journal reads both (paired konsolidat PR).

On the site: the migrated Drafts need a Fair Value Adjustment Total (each description states the old figure) before Get Balances from Trial Balance. Five of the eight have no warehouse trial balance at or before their acquisition period, so those need hand-entered balances.


**What is left on the deal layer (verified live, 15 Sep night):**

- The **Consolidation Policy is set** on the group root and is correct: IFRS,
  partial NCI, Impairment only, Expense, 12 months, Recognise gain, and all
  nine accounts. Every field was blank beforehand, so nothing was overwritten.
  **One correction outstanding:** `fair_value_adjustment_account` was set to
  *Other noncurrent assets* before the chart's purpose-built *Fair value
  adjustment on acquisition* account was noticed. One field, reversible,
  presentation only.
- **All 9 drafts still need their Acquired Balance Sheet.** After the fix all
  8 Business Combinations refuse — confirmed by running validate against each.
  Before it, three validated silently with goodwill equal to the whole
  consideration: **13.6bn across them**. The disposal validates today and is
  the first real test of whether the deal layer moves the year whose
  published-figure gap was never explained.
- **Five** of the eight need more than the button: they have no trial balance
  at or before their acquisition date. Count them from the validation
  messages, not from the migration note, which said two.
- **Historical Equity Rates: zero records exist.** 21 chart accounts declare
  `fx_method = historical`; 5,481 rows in the consolidated trial balance sit on
  those accounts translated at a rate other than 1, across **194 distinct
  rates** — i.e. every one is taking its period's closing rate. The fallback is
  deliberate and documented in `gold_consolidated_trial_balance`, but with
  equity at closing the CTA never arises (`3300` holds 21 rows). **Two
  decisions before anyone enters rates:** 14 assets and 1 liability are
  declared `historical`, which is the temporal/remeasurement treatment rather
  than IAS 21.39 current-rate — deliberate or a workbook artefact? And NCI is
  the only equity leaf *not* declared historical. The answers change the job
  from ~6 rates per entity to ~21.

**Two traps that cost time reading trial balances back out:**
- **Latest, not earliest.** `derive_acquired_balances` gets this right; a
  hand-written query may not. An entity with monthly files has several
  submissions, and taking the first silently uses a mid-year balance sheet.
  Entities with one annual P12 file hide the bug, because earliest and latest
  are the same file. This produced a wrong goodwill figure that a peer caught.
- **`epm_raw.trial_balance_submission_control` is a ReplacingMergeTree.**
  Joining it to `trial_balance_submissions` without `FINAL` returns duplicated
  claim rows and doubles every sum. Filtering on `batch_id` alone is safe.

**Update (15 Sep, later): deals are documents (konsol PR #202, konsolidat#198).**
An acquisition is a **Business Combination** and a sale a **Business
Disposal** — submittable doctypes with child tables (consideration
components, acquired balances with fair-value adjustments, acquisition
costs / proceeds components), a Draft → Pending Approval → Approved →
Cancelled workflow, and IFRS 3 arithmetic computed on validate from the
group's **Consolidation Policy**. The policy lives on the group root's
Consolidation Group (new tab): framework, NCI measurement (partial/full),
goodwill treatment (Impairment-only/Amortise + years), acquisition-cost
treatment, measurement period, bargain-purchase handling, and nine accounts
by role (goodwill, fair-value adjustment, investment, NCI, bargain-purchase
gain, disposal gain/loss, deal settlement, amortisation expense, acquisition
costs). Nothing defaults: a deal cannot be submitted until every policy
field and account its journal needs is declared, and the refusal names the
field. Approval creates or closes the Ownership Period (its seven deal
fields are now read-only, set only by the deal); cancel undoes exactly that.
Write-through: `epm_staging.business_combinations` (+3 child tables),
`business_disposals` (+1), policy columns on `epm_gold.consolidation_groups`.
Deploy order: migrate (the patch `migrate_deals_to_business_combinations`
turns each Ownership Period that carries deal figures into a **Draft**
Business Combination / Disposal — nothing is submitted for the user), then
on the site fill the group root's Consolidation Policy and accounts, review
each Draft (its consideration is the old acquisition price as one component;
acquired balances are empty and must be entered from the acquisition-date
balance sheet), and submit. konsolidat reads only submitted deals; until a
deal is submitted the acquisition layer posts nothing for it.

**Update (15 Sep): every trial balance declares its Amount Basis
(konsolidat#199).** The warehouse read every row as a period movement; the
site's uploads were period-end balances, so the balance sheet double-counted
every prior year-end. Now a Trial Balance Submission (and a Trial Balance
Upload, and the konsol-exec upload page) declares `Period movement`,
`Year-to-date movement` or `Period-end balance`; the claim row carries it;
konsolidat (PR #200, merged) normalises to movements and, for balance files,
posts each year's close into the chart's **Retained Earnings Account** in the
calendar's Closing period. Deploy order after this PR merges: migrate (adds
`amount_basis` to the control table and `is_retained_earnings` to the chart);
on the site, Trial Balance Submission list → **Set Amount Basis…** for the
existing batches (this site: Period-end balance), and tick **Retained
Earnings Account** on the retained-earnings account (3100 here); then
fast-forward konsolidat and approve a **full** build. Until the batches are
declared the preflight refuses the build by name — by design. Follow-ups:
konsol#200 (retire the Airbyte/connector gating from the preflight),
konsolidat#198 (acquisition/disposal journals; design in the bench's
`.claude/memory/active/design-konsolidat-198.md`, Business Combination
doctype decided).

**Update (14 Sep evening): the full governed build is one deploy away from
green.** After the data load, a full build failed on three things; all are
fixed on main now.

- Data (done on the site): the top entity of the group had no Ownership
  Period (added, 100% full from 1990-01-01); 43 balance-sheet accounts had no
  Cash Flow Category (created from the chart's own `cf_*` fields, cash account
  flagged); one 2012 CAD→USD average rate was 1.0 (cancelled and amended to
  1.0005, the Federal Reserve G.5A figure, reason recorded).
- konsol #195 → PR #198: a scoped build ran tests of models it did not build.
  `dbt_build_command` adds `--indirect-selection cautious` to every scoped
  build (and the orchestrator's `build_dbt_command` does the same).
- konsol #196 → PR #199: the group chart is the source of the cash-flow
  mapping. Saving a Published balance-sheet account keeps its Cash Flow
  Category row in step; the patch `fill_cash_flow_categories_from_chart`
  backfills existing sites on migrate. #197 tracks dropping the unread `sign`.
- konsolidat #195 → PR #196 and #194 → PR #197: two dbt singular tests fixed
  (`assert_cta_not_zero_when_rates_differ` keyed on rows that used a
  non-closing rate; `assert_translation_rate_resolved` no longer rejects a
  cross-currency rate of exactly 1.0). Fixtures for singular tests live in
  `dbt_project/test_fixtures/` (see its README).

To see it on the stack: fast-forward the deploy checkout to konsolidat main
(≥ e625a95), deploy konsol main (≥ #199) and migrate, then approve a **full**
Build Approval. Still open for the business: Historical Equity Rates (0 rows,
329-entity warning), account 2300's `historical` FX method, account 1000's
`is_cash` in the chart, account 3500 under the equity heading, FY2026 not
declared, and whether one financing entity's trial balance (debt and retained
earnings only) is complete.

**Update (14 Sep): fiscal periods are declared, not implied** (konsol#189 PR1,
konsol **#191**; see "Fiscal Year with declared periods" below). A period
exists only as a row of an EPM Fiscal Year and is open only when the row and
its year are both Open. After deploying #191 and migrating, run
`fiscal_calendar.declare_years_in_use(include_warehouse=True, dry_run=True)`
and review its list before applying it.

**Update (13 Sep night): the group chart of accounts is live in konsol** (see
"Group chart of accounts" below). The site no longer depends on an ERP chart:
upload the chart, publish it, approve the build, then load trial balances. The
remaining blocker for the load is the unbalanced trial balances (below), which
is the user's decision.

**The user's instruction, verbatim:** *"First empty the site completely.
Re-set up with a correct set of data.
<the customer workbook, kept outside the repo>"*

It came straight after we found that **every number in the current system is
wrong**. Every GL credit is booked as a debit (konsolidat **#155**, below). The
Contoso/Alpine demo data is being replaced, not repaired.

### Before wiping anything

1. **#110 is done** (konsol #123, konsolidat #151). Connector-less customer
   entities get their currency from konsol's Entity, so their Trial Balance
   Submissions consolidate.
2. **Confirm the wipe's scope with the user, and back up first**
   (`docker compose --profile backup run --rm backup` in `repo/`). "Completely"
   means the MariaDB site *and* the ClickHouse volume. It can't be undone.
3. **The demo no longer comes back on migrate** (konsol #127, konsolidat
   #156): `konsol/fixtures/` holds reference data only, and `raw-schema.sql`
   replaced demo-data.sql. `scripts/generate_demo_data.py` still exists; ask
   whether to delete it.

### The workbook (inspected, not yet loaded)

| sheet | what | rows |
|---|---|---|
| 00_Cover | design notes. Entity roster from the customer's published annual report; amounts are **synthetic** allocations of the published consolidated figures | — |
| 01_CoA | group chart `ECL_GROUP_GAAP`: posting accounts 1000–9000 plus parents; account_type, normal_balance D/C, time_balance, **fx_method closing/average/historical**, cf_category, allow_ic | 87 |
| 02_LegalEntities | data_area_id (`US_ECL`, `US_USA`, …), accounting_currency, parent_data_area, ownership_pct, is_tb_entity, region/division/platform | 83 |
| 03_DivisionHierarchy | management dimension (GW, GIS, Pest, LS …); keep it **off** the legal tree | 27 |
| 04_AcquisitionEvents | acquisitions and disposals with price and goodwill | 12 |
| 05_OwnershipPeriods | group `ECL_GROUP`; methods **`parent`** / `full`; 100%; dates 1924-02-18 … 2025-12-16, end 2020-06-03 / **9999-12-31** | 83 |
| 06_FX_Rates | **USD per 1 unit**, AVERAGE + CLOSING, annual 2010–2025, 20 currencies | 640 |
| 07_PublishedAnchors | 10-K consolidated targets, USD **millions** | 34 |
| 08_TB_Annual_USD | the TB in **USD thousands**; reference only | 29,720 |
| **09_TB_Annual_Local** | **the load file (user, 12 Sep)**: the same TB in functional currency, **thousands of local units**. `local = usd ÷ fx_rate_used` (closing for BS, average for P&L, historical for some equity). 40 entities, 15 currencies, 559 entity-years, period 12, scenario ACTUAL | 29,720 |
| 10_IC_Rules | 5 IC rules: AR/AP, rev/COS, royalty, **URP at 28%**, investment vs equity on US_ECL. Written for `seeds/`, which no longer exists; load them into IC Elimination Rule | 5 |
| 11_Control_Checks | TB vs 10-K per year (USD m) | 16 |
| 12_EntityYearFlag | perimeter flag per entity-year: 1,126 active, of which **559 have a TB** and 567 don't (satellites, pre-acquisition) | 83 |
| 13_Assumptions | A01–A19; read before loading (A10 hyperinflation ignored, A16 `3500` is a $500m placeholder, A17 annual only, A18 units) | 19 |

### ⚠ The trial balances don't balance, so the workbook is not load-ready

Measured on 12 Sep from sheets 08 and 09 (stdlib xlsx parse; there is no openpyxl on the Mac):

- **0 of 559** entity-years net to zero, in USD or in local, and **every one is debit-heavy** (559/559). The 77 USD-functional entity-years don't balance either, so FX isn't the cause: 09 is exactly 08 ÷ `fx_rate_used`, row by row.
- The gap isn't the year's NI counted twice (0/559 match), and the balance sheet doesn't net on its own (0/559). Gap ÷ P&L total has a median of −10×, ranging from −704× to +4×.
- **Cause: the credit side of equity and financing was never generated.** Of the posting equity accounts, only `3000` Common stock and `3100` Retained earnings appear in the TB. `3010` APIC, `3020` Treasury, `3200`/`3300` AOCI (including CTA) and `3400` NCI never do.
  - US_USA 2015 (USD k): assets +3,557,447; liabilities −1,150,698; equity −477,424; revenue −3,152,284; expense +2,930,177, so **+1,707,218 unbalanced**.
  - Group balance-sheet surplus: +3.6bn in 2010, +9.9bn in 2011 (a large acquisition's assets arrive with no funding).
- **Consequence:** Trial Balance Submission refuses every file (`validate_tb_rows`: debits ≠ credits). Any plug the loader invents makes the consolidated balance sheet, and CTA, meaningless.
- 11_Control_Checks doesn't foot and contradicts its own note. Sales come out **141–471m below** published in every year, while the note says TB sales should *exceed* published by the IC share. 2020 NI is off by +1.8bn and assets by ±2bn.

**This is the user's call, not the loader's.** The options:
- (a) Regenerate the workbook with the equity and financing side populated so each entity-year balances. This is the honest fix.
- (b) Load it with an explicit, named balancing line per entity-year (e.g. to `3010` APIC or a suspense account). P&L stays meaningful; the balance sheet and CTA don't.
- (c) Load P&L only.

Put these to the user; don't pick one.

### Other decisions to put to the user before loading

- **Units:** 08/09 are in thousands and 07 in millions (A18). Store units, not thousands, and say so in the loader.
- **Annual only, period 12** (A17). Is a `balance` account's period-12 figure the closing balance or the year's movement? The YTD and cash-flow models assume period movements.
- **Ownership method `parent`** isn't an Ownership Period option; roots take no period (contract 4). The dates 1924-02-18, 1900-01-01 and 9999-12-31 will be **refused** by `OwnershipPeriod._validate_dates_representable` (ClickHouse `Date` holds 1970–2149); a blank end_date means open.
- **The 43 entities without a TB:** give them Entity rows, and take the perimeter from 12_EntityYearFlag.
- **FX intake:** map `AVERAGE`/`CLOSING` to `Average`/`Closing` (plus `Default`?) and give each a `valid_from`. 06 is USD per unit (from = local, to = USD). Load them as Group Exchange Rates (konsol #174): quote plus "quoted per", approved, published as true rates.
- **Hyperinflation** (A10): TRY/ARS/EGP should use closing-rate P&L. Since konsol#182 an account declares its `fx_method`, so a P&L account can be declared at `closing`.
- **The chart (01_CoA)** loads through konsol's chart upload (Main Account list → Upload chart). Its columns already match the upload. It passes today's rules, including `allow_ic=1` on every postable account and accounts whose type differs from their heading's (both pinned by tests).

### How to load it (proposed)

Chart → `silver_main_accounts`: TB Submission validates accounts against it
(`_chart_accounts`). Then Entities with `functional_currency` →
Consolidation Group tree → Ownership Periods → FX → fiscal calendar and periods
for 2010–2025 (raw FiscalCalendarYears had 1 row) → **Trial Balance
Submissions**: one per entity-year, CSV `main_account,debit,credit,currency`, sign split,
**559** of them (the entity-years with a TB), scripted from **09**, and only once
they balance.

The TB-submission path does **not** go through the #155 GL-sign bug
(`silver_gl_entries` takes `tbs.net_amount`). Verify that on the silver TB
branch before relying on it.

**Then prove it against 07_PublishedAnchors.** Build a dbt test that group net
sales, operating income and NI per year match the 10-K within a tolerance. This
session's big lesson is that "unchanged from before" is not "correct"; the
anchors are the oracle this project never had.

## The role home (F7)

The user approved the design (artifact "Konsol Role Home", version 2) and every
suggestion in it:

- konsol-exec is the home: a dark title bar with the path (no period dropdown,
  the user's explicit wish), a left navigator of fiscal years holding OPN,
  P01–P12 and CLS with their close state, a month view, and a status bar.
- A month is **eight ordered stages**: source data, trial balances, ownership
  & rates, intercompany, adjustments, consolidate, assertions, sign off.
  Budget is an annual cycle and leaves the monthly list.
- Job titles on screen (Close Lead, Group Accountant, Entity Accountant,
  Budget Reviewer, Viewer, System); role names unchanged (EPM Admin, EPM
  Analyst, …). New role **Entity Accountant**; Budget Submitter stays as an
  alias for the base layer.
- Consolidation Adjustment: **EPM Analyst drafts** (and amends a reversed
  one); **EPM Admin approves, rejects and reverses**.

| PR | what | state |
|---|---|---|
| konsol **#146** | Roles and access: every role in `install.ROLES`, created on install and migrate; DocPerms opening consolidation doctypes to business roles; the adjustment workflow split; an upgrade that moves an untouched System-Manager-only workflow to the new roles and grants EPM Admin + EPM Analyst to the site's existing System Managers (Role Profile users are reported, not granted); an unassigned Entity Accountant sees no entity | merged `29a1950` |
| konsol **#147** | `konsol/home_api.py`: GET `whoami`, `period_tree`, `month` (lane, "mine" and "waiting" queues, health); rules in `home_model.py`. Konsol roles only; entity codes and connector detail only for group roles | merged `dc4b094` |
| konsol **#148** | konsol-exec shell: title bar, navigator, MonthView, StatusBar, `homeMachine`; the checklist no longer picks the period | merged `831719b` |

Every PR was reviewed, fixed and re-reviewed, and live-verified on
the local test site with rolled-back test users. **The shell has not been seen in
a browser**: the local site asks for a login, and credentials are never
typed. Log in and open `/konsol-exec/2026/9`.

**Deferred** (not started): intercompany differences (IC Balance entities are
free text, need Links + a warehouse query + a tolerance), a status on Budget
Sheet and the budget year folder, a close calendar (working-day deadlines),
trial balance upload inside the detail panel, nudging a person instead of a
role, per-role desk workspaces, and konsol #149 (below).

**Rules the home relies on:** an entity is in a month's close when a
submitted ownership period covers the month's first day; it owes a manual
trial balance unless an enabled connector's legal entities include it. Builds
carry no period, so every open month shows the latest build, labelled as the
latest. Actions are offered disabled only where the server refuses them.

**Lesson:** a machine that throws on import passes every test that doesn't
import it. `homeMachine.test.mjs` runs the machine with stub actors; do the
same for any new machine.

## Bulk trial balance upload (konsol #151)

Asked for by the user: the customer's trial balance covers hundreds of entities,
and one file per entity is not workable. **This is the path for loading
Grok's corrected workbook** (sheet 09, local currency) once it balances.

- One CSV or Excel file (first sheet): `data_area_id, fiscal_year,
  fiscal_period, main_account, debit, credit, currency[, description]`; `entity`,
  `year`, `period`, `account` are accepted too. Amounts in each entity's own
  currency, both columns positive, periods 1–12.
- konsol-exec **/konsol-exec/uploads** (navigator "Upload trial balances", and
  a button on the month view). Check first: every entity-period is run
  through the single-upload rules (the same validator), plus entity access,
  group nodes, closed periods and already-submitted entity-periods. Nothing
  loads until "Load N" (or "Load N, skip M").
- The load is a background job, run as the user: one ordinary Trial Balance
  Submission per entity-period, each committed on its own, progress saved
  after every row, stopping itself before the RQ time limit. A stopped or
  partly loaded upload resumes without loading anything twice; claims left
  by a submission that never committed are released first (under the
  entity lock).
- Doctype **Trial Balance Upload** is the audit trail. Close Lead (EPM
  Admin) and System Manager only; a user limited to some entities sees only
  uploads they own or whose every entity they may see.
- Also changed on the single path: Excel "CSV UTF-8" files (byte-order
  mark) are read; Trial Balance Submission locks its entity and does a
  locking duplicate read, indexed on (data_area_id, fiscal_year,
  fiscal_period), so two submissions can never both claim one entity-period.

- Each generated per-entity file is named `<upload>-<entity>-<year>-P<period>.csv`
  and carries a `source_upload` column (ignored by the parser). That keeps
  every upload's files unique (Frappe reuses a File with the same content)
  and lets a resume recognise its own rows.

State: **merged `c2f2a16`**, reviewed four times, every finding fixed and live-verified
(`live_tbu*.py` in the session scratchpad; FY2099 test data, cleaned up).

**Trap:** twice a whole-file rewrite put a raw, invisible U+FEFF into a
Python string literal where `"\ufeff"` was meant. It still runs, but check
after writing code that mentions the byte-order mark. On macOS, `grep -P`
silently finds nothing; this form works (tested):

    LC_ALL=C grep -rl $'\xef\xbb\xbf' konsol --include='*.py'

## Hierarchy node resolution is strict (konsol #155, konsolidat #164)

K.EPM's `node` with `hierarchy` left blank now resolves only when exactly one
Published Reporting Hierarchy holds that code; several is `#VALUE!` naming
them, none says so. It used to take the tree edited most recently, so a value
could flip when someone edited another tree. `is_default` plays no part in
formula resolution (it drives the unassigned-members check only). Group member
codes are unique within a tree like leaf codes (the closure joins on code),
and a named hierarchy is passed on in its stored spelling (ClickHouse is
case-sensitive). Live site at merge: one tree (MGMT_DEMO), no shared codes.

Host test runner (same PR): `scripts/run-host-tests.py` now imports konsol,
skips a file only when it needs frappe, pytest or a third-party module (each
skipped file is listed with its reason), fails the run on any other load
error such as a broken konsol import, and resets frappe/konsol modules after
each file so one file's stub frappe cannot leak into the next. Before, three
files that import konsol never ran and the run still reported green.

## VBA Excel client retired (konsol #153, konsolidat #163)

The user retired VBA: konsol's Office add-in (`konsol/public/excel-addin`,
functions `K.EPM`, `K.EPM_BUDGET`, `K.EPM_VARIANCE`, `K.EPM_DEBIT`,
`K.EPM_CREDIT`, `K.CF`, `K.EPMSAVE`) is the only Excel client.

- konsolidat: `excel/OpenEPM.bas`, its parity test, the VBA-only
  `Budget_Forecast_2024.xlsx` and its generator are gone. The VBA guide is now
  `docs/user-guide/excel-formulas-guide.md`; every other page describes the
  add-in. `docs/prd/` is left as history.
- **Still to do in Excel (by a person):** `excel/Open_EPM_PnL.xlsx` calls the
  old `=EPM()` (shows `#NAME?`; replace with `=K.EPM(`, same arguments), and
  `excel/Open_EPM_Template.xlsx` still has VBA instruction text.
- **The shipped add-in manifest points at the example host's URL.** The
  functions call the server the add-in was loaded from, so a local or
  production install must replace every demo URL in `manifest.xml` first.
- The K.EPM redesign (named parameters via HSTACK, any dimension, basis, OPN
  and CLS, named errors instead of silent zeros) is in the reporting-bases
  proposal artifact, not built yet.

## Group 1: controls and integrity (13 Sep)

The user ranked the open issues and asked for group 1 one PR per issue, merged
as each clears review ("keep going, merge them as they clear"). Every PR went
through several review → fix → re-review rounds and a live A/B on
the local test site.

| PR | issue | what | state |
|---|---|---|---|
| konsol **#160** | #149 | Consolidation Adjustment, IC Balance and Allocation Run refuse a submit into a closed period (`assert_open` first in `before_submit`). The home disables only what the server refuses and annotates the rest ("Can't approve: Dec 2099 is closed."); a TB draft's note depends on whether the viewer may delete it | merged `41747cc` |
| konsol **#161** | #142 | A fresh site fills its warehouse staging: `after_sync` queues `install.reconcile_warehouse` (long queue, 1500 s) after the install commits; `setup_epm_settings` queues it again when the ClickHouse target changes. Runs are serialised by a per-database Redis lock (wait 600 s); one `SELECT 1` probe first; the install-time run on the untouched default target only warns | merged `b84634e` |
| konsol **#162** | #135 | A budget-dimension publish no longer commits mid-transaction: the Budget Line Custom Field sync runs as a job after the commit, as Administrator, under a per-database MariaDB named lock (commit after `GET_LOCK`, rollback before `RELEASE_LOCK`, lock retried inside the job). Standalone `apply_schema` is POST-only and syncs as Administrator; `run_dbt` goes through `cint` (`"0"` no longer triggers dbt) | merged `55fd23b` |
| konsol **#163** | #158 | One entity-access rule for every ClickHouse read (`entity_permissions.entity_read_scope`). **Deliberate tightening:** a restricted user reading a blank entity on flat `epm_value` is refused (it used to read blank-entity variance rows). Source-only security checks moved to `test_security_source.py` so CI runs them | merged `abc1e30` |
| konsol **#164** | #140 | A build that fails to start keeps the changes it absorbed: every pending state is flagged, a start failure (or a lost job) gets a flagged follow-up, capped at 3 in a row, then an Error Log; a failed start marks its Pipeline Run Failed; a reset of a started row clears its timing (and the flag only if it came from Completed/Failed). **A Running build can no longer be moved by hand**: only the build job (`build_lock.build_writer()`) and the reaper may; `Pipeline Run.build_approval` is indexed | merged `da2f40f` |
| konsolidat **#165** | #152 | `deploy.sh` builds the Frappe image once (`<project>-frappe:latest`, only `frappe_backend` has `build:`, `pull_policy: never`) instead of six parallel builds that OOM-killed ClickHouse. `./deploy.sh backup` never builds: it fails loudly if the image is missing | merged `e2e996e` |
| konsolidat **#166** | (part of #158) | `scripts/generate_demo_data.py` deleted; docs say there is no demo data (single TB: Trial Balance Submission in Desk; bulk: `/konsol-exec/uploads`, Close Lead or System Manager) | merged `b1f1414` |

**⚠ Before any `./deploy.sh backup`, run `./deploy.sh` once.** Since #165 the
backup needs `repo-frappe:latest`, which only the next full deploy builds; until
then a backup exits 1 with "Frappe image repo-frappe:latest not found". The old
per-service `repo-*` images can be removed after that deploy.

**Filed from group 1 reviews:** konsol **#170** (dbt can still run twice: cancel during dbt, the legacy schema-apply build and close assertions skip the single-flight gate), **#165** (Assertion Run failure samples
expose entity rows to every role), **#166** (`trigger_close_run` and
`launch_options` have no role check), **#167** (a publish or `apply_schema`
rewrites tracked dbt files in the deploy checkout; `_staging__sources.yml` loses
its comments), **#168** (Build Approval state is freely editable in Desk; no
Workflow), **#169** (a budget field whose column ALTER failed is never repaired).

**Host test runner (`scripts/run-host-tests.py`), since #155/#163:** it imports
konsol; skips a file only when it needs frappe, pytest or a third-party module
(each listed with its reason); fails on any other load error; resets konsol and
stub-frappe modules per file (never real frappe: re-importing it overflows
frappe's gc threshold); and has a **must-run set**
(`test_entity_access_host.py`, `test_security_source.py`) that fails the run if
either is skipped. CI runs it on every PR.

## Group 2: customer-load critical path (13 Sep)

Same loop as group 1: one PR per issue, reviewed and re-reviewed until clean,
live A/B on the local test site, merged as each cleared. The user approved
decisions 1–14 (the decision tables in the session; recorded in
`.claude/memory/active/current-tasks.md`).

| PR | issue | what | state |
|---|---|---|---|
| konsolidat **#167** | #161 | The consolidation report's entity columns read only the ownership window | merged `50f9319` |
| konsolidat **#168** | #158 | Sign-convention follow-ups: adapter contract, a balance test for every ERP, stale #64 comment | merged `1eac5f2` |
| konsol **#172** | konsolidat #93 | The presentation currency lives on the Consolidation Group node, a validated Link to ISO Currency; EPM Settings' `consolidation_currency` is gone; a tree view for Consolidation Group | merged `11a846b` |
| konsol **#174** | #103, #175 | **Group Exchange Rate**: the group's governed translation rates. See "FX rates" below | merged `c80b1e9` |
| konsolidat **#176** | #93, konsol #103 | The warehouse translates only with the governed rates | merged `cb180f2` |
| konsol **#173** | #159 | Intercompany counterparty: Intercompany Account pairs, partner on trial balances, difference settings on the group node | merged `cb58a98` |
| konsolidat **#175** | #148 | Intercompany reconciliation and eliminations by partner. See "Intercompany" below | merged `8b2f8fe` |

### FX rates: one source of truth, via konsol (user decision, 13 Sep)

- A rate is entered as a quote per 1/10/100/1,000/10,000 units ("quoted per",
  like D365's ConversionFactor). konsol publishes only approved rows, as the
  TRUE rate (units of the group currency per 1 unit of the entity currency,
  decimal division), to `epm_staging.group_exchange_rates`. The warehouse
  never scales or inverts. ERP quotes are only a pre-fill input.
- `api.fx_rates` and `orchestrator.fx.get_fx_rates` return the governed rates.
- Magnitude rule: `ISO Currency.usd_log10`; refused when
  `abs(log10(rate) - (usd_log10(to) - usd_log10(from))) > 1`. No reference =
  NaN, or 0 for a code other than USD. Pegged PAB/BSD/BMD ship at 0.001. One
  definition per repo (`konsol/fx_reference.py`, dbt `fx_is_implausible` /
  `fx_has_reference`) and one 13-case table in each repo, kept identical by
  hand (konsol #177 asks for a check).
- Reference values live in `konsol/reference_data/iso_currencies.json`, not
  fixtures (fixtures are force-reimported every migrate). A seed fills only
  unset values, so a site's edit survives.
- A publish takes a per-site lock, reads the approved rows on a separate
  connection, builds a shadow table and swaps it in with `EXCHANGE TABLES`.
- The adoption patch turns the rates the warehouse already translated with
  into approved Group Exchange Rates on upgrade. It plans first, checks
  references only for currencies it will enter, and refuses (migrate stops,
  reruns next time) naming each currency that needs a USD Reference.
- konsolidat: the guard pre-hook refuses a missing, duplicate, invalid or
  more-than-10x-off rate BEFORE the model's DELETE, listing up to 50 keys.
  A newly submitted foreign-currency TB blocks full builds until its Closing
  and Average rates are approved.

**Deploy consequence (said once):** the next `./deploy.sh` step 3 migrate runs
the adoption patch. Step 5's pre-check stops the deploy only when
`epm_staging.group_exchange_rates` does not exist; missing keys are listed as a
warning, and step 5 then fails with the consolidated TB and what reads it
keeping their last figures.

**Limit:** one reference per currency for all periods; a currency moving more
than 100x over its history (ARS, LBP) can't pass every period (konsol #176).

### Intercompany

- konsol: an **Intercompany Account** pairs a receivable/revenue account with
  its counterpart; publish checks both sit in the group chart and never on the
  group's IC difference account (a serialising lock, then indexed locking
  reads). Trial balance rows carry `partner_data_area_id`. The group node
  holds the tolerance (booking differences only) and the difference account;
  a node that carries an entity refuses them.
- konsolidat: `gold_trial_balance_by_partner`, `gold_ic_reconciliation`,
  `gold_ic_eliminations`, `gold_ic_unmatched`, and the eliminations in
  `gold_fully_consolidated_tb`.
- Decision 12: match on the full translated amount. The group view (ownership
  weighted) posts a `matched` entry at the share both sides hold and an `nci`
  entry moving the rest to the NCI line (pseudo-account `NCI`, a dbt var maps
  it); `elimination_view = 'nci'` entries let group + `nci_amount` read as a
  full 100% consolidation. The NCI line nets to zero per group and period.
- Decision 13: different functional currencies = `fx`; same currency =
  `booking` when local amounts don't net, else `fx`. Only `booking` counts
  against the tolerance. A cross-currency booking error is labelled `fx`
  (a trial balance carries no transaction currency).
- Decision 14: balance-sheet pairs compare the balance to date and post each
  period's change; P&L pairs match on the period movement.
- Membership comes from ownership windows per (group, period), not from who
  submitted data. A quiet member counts as 0 (a visible booking difference);
  any exit (disposal, sub-group sale, move to equity) gets a `left` row that
  reverses everything. The cash flow drops balance-sheet pairs' NCI entries
  only.
- Proven: live A/B on ZZ data (80%, 70/80, EUR, quiet period, acquisition,
  disposal, sub-group sale, move to equity) and the integration fixture with
  pinned expectations (0 mismatches). That fixture is the only check of
  membership-by-window, and the suite doesn't run it while `dbt build` stops
  on the demo D365 test (konsolidat #182).
- Not handled: pre-acquisition balances and disposal derecognition
  (konsolidat #179, #180); the NCI pseudo-account's real chart account is a
  customer choice.

### Filed from group 2 reviews

konsol **#176** (effective-dated currency references), **#177** (per-process
sync health, publish connection settings, cross-repo case parity); konsolidat
**#178** (five singular tests read stale models in a domain build), **#179**
(an acquired entity's pre-acquisition balances never reach the consolidated
TB), **#180** (a disposed entity's balances are not derecognised), **#181**
(CI should run `dbt build` and the integration tests).

**Lessons:**
- Two PRs that meet at a table need one joint review: #174's `inverse_quote`
  was never read by #176, so JPY would have been ~22,900x too large.
- A clean git merge can leave a module-level name assigned twice
  (`_ADDED_COLUMNS` after the IC rebase). Grep for it after any rebase that
  touches registry dicts.
- Shared containers: restoring them to main and migrating deleted another
  branch's DocType as an orphan. Snapshot first and check whose files are in.

## Group chart of accounts (konsol#182, 13 Sep)

The trial balance load stopped because a wiped site refused every trial
balance: the only chart came from the ERP feed, and there was none. The fix is
a group chart governed in konsol. The plan, the direction change and the
corrections are all on konsol#182.

**User decision (13 Sep), verbatim:** *"i dont want anything to do with
erpnext or airbyte or d365. I want to freshly look at it. For now the canonical
path is upload of the trial balance via CSV. Any source from now on has to
follow the shape defined by konsol."* So: no ERP fallback and no ERP adoption
in new work. The existing ERP, Airbyte and D365 code stays in the repos, unused
by this path, until someone decides to remove it.

| PR | what | state |
|---|---|---|
| konsol **#183** | **Main Account** (a tree; Draft/Published/Inactive; the Close Lead publishes). Written through to `epm_staging.main_accounts`. One chart reader, `group_chart.chart_accounts()` (MariaDB, Published rows only), used by single and bulk TB validation, Consolidation Group and Intercompany Account. The chart upload (`chart_upload.py`: check, load, publish; all or nothing; parents first; never deletes by omission). The `chart` build scope. Preflight changes. In-use refusals | merged `e50ed7d` |
| konsolidat **#186** | `silver_main_accounts` reads only the published konsol chart (same 11 contract columns, new ones at the end). Translation follows each account's declared `fx_method` (historical / average / closing). A guard refuses unusable or disagreeing chart rows before anything is replaced. Warn test names TB accounts missing from the chart | merged `c51420e` |
| konsolidat **#188** | The first build on a fresh trial-balance-only site: `alloc_results` builds with no allocation rules; the two ERP-quote tests pass when that table is absent. A CI job builds an empty site on every PR | merged `3332f57` |
| konsolidat **#184** | ERPNext `Income` accounts count as P&L and read as `Revenue` (found while analysing the chart) | merged `a35cccf` |
| konsol **#184**, **#185** | Removed the customer's name and identifying details from this file and a code comment (public repo; older history still has them) | merged |

**Loading a chart (the canonical path).** Main Account list → **Upload chart**
→ **Check** (every problem at once, nothing written) → **Load** → **Publish
chart** → approve the `chart` Build Approval. Columns: `main_account,
account_name, chart_of_accounts` (required), then `parent_account,
account_type, statement_section, sub_section, normal_balance, time_balance,
fx_method, cf_category, cf_line_item, is_posting, allow_ic`. Rules: balance
sheet → `closing` or `historical` and `balance`; P&L → `average` or `closing`
and `flow`; a code named as a parent is a heading (not postable, no IC); a
child matches its heading on `statement_section` only; unknown columns are
refused.

**Rules to keep:**
- **Build scope `chart` = `@silver_main_accounts`.** That's the chart, everything it classifies, and everything those read, so it works on a site that has never built. It has its own connector gate: an enabled connector that has never synced, is Failed or is Running blocks it. With no enabled connector it passes, even before any TB exists.
- **Raw-dependent scopes:** submitted trial-balance rows count as raw data. The check runs after the connector gate and counts rows in ClickHouse joined to the control table. A global Airbyte status of Failed or Running still refuses. The refusal names **Skip Airbyte Sync** (EPM Settings) as the way out for a site that no longer uses Airbyte.
- **In-use refusals.** A Published account can't be unpublished, set Inactive, deleted, or turned into a heading while any of these use it:
  - submitted trial balances (the refusal names the entities and periods);
  - a Published Intercompany Account;
  - a Consolidation Group's IC difference account.
- **The DDL of `epm_staging.main_accounts`** is identical in konsol `clickhouse.py` and konsolidat `init-db.sql`. Tests on both sides pin it.
- **Deploy order:** konsol #183 with or before konsolidat #186 (which alone empties the chart), then #188 before the first chart build on a fresh site.

**Verified live (local test site):**
- On main, a trial balance was refused as "ClickHouse unreachable" and the preflight as "Airbyte never synced".
- After #183, uploading and publishing a test chart made the trial balance accepted; a heading was refused.
- `dbt build --select @silver_main_accounts` after the merges: PASS=268, ERROR=0. The chart table is empty until the user publishes.

**Open (not started):**
- The plan's PR4 (TB warnings: suspended account, against the normal balance, partner rows on a non-IC account).
- PR5 (fold Cash Flow Category into the chart; Main Account Category, the budget permission key, reads the chart; `allow_ic` tied to Intercompany Account).
- konsolidat **#187** (variance full-outer-join loses keys).
- konsolidat **#172** (spread tests; they pass on today's data).
- konsolidat **#185** (ERPNext expense sections in the report).
- `map_account_type` has no caller left.

**Lessons:**
- **ClickHouse 24.8 "identical" checks can lie.** `sum(cityHash64(*))` skips rows with a NULL, and `count()` over `EXCEPT` returns 0 under the new analyzer. Compare `toString(tuple(*))` as a multiset, and prove the check fails on a deliberate change first.
- **A clean git merge can leave a module-level dict assigned twice.** This happened with `_ADDED_COLUMNS` after a rebase; grep for it.
- **Resuming a long-lived agent re-reads its whole transcript,** which cost 500–750K tokens per round. Fresh agents with tiny briefs did comparable fixes in 50–170K tokens (see the loop below).
- **Squash-merging a base PR makes the stacked PR conflict.** Rebase only the stacked PR's own commits onto main (`git rebase --onto origin/main <old base head>`).

## Fiscal Year with declared periods (konsol#189, 14 Sep)

The question that started it: if P14 is opened after 25 months, does it show as
open in every earlier year? It did. Status lived in standalone Period Status
records keyed on (year, period), and a missing record meant Open, so any
period number was "open" everywhere. Now a period exists only if it is
declared, and nothing defaults to Open. The plan and the design (with the
field tables) are on konsol#189.

| PR | what | state |
|---|---|---|
| konsol **#191** (PR1) | **EPM Fiscal Year** (parent) + **EPM Fiscal Year Period** (child): Details / Periods / Closing / Connections tabs; Generate Periods (Monthly, 13 × 4 weeks, 4-4-5, optional Opening/Closing); Close / Lock / Reopen for a period or the whole year (role-gated, a reason to reopen, the group-rate gate before closing, all-or-nothing for a year). Every period doctype refuses an undeclared period (a contract test keeps it that way). Readers use the declared calendar. Written through to `epm_staging.fiscal_periods`. Migration patch declares the years documents use. Period Status is read-only history. Four review rounds, every finding fixed test-first and the exploits proven live before and after | merged 14 Sep |
| konsol **#192** (PR2) | The readers use the declared calendar: both fx readers take a rate's date from the declared period's `start_date` (one row per period from `epm_staging.fiscal_periods`), never month arithmetic; the home view's current period is the declared Regular period containing today (or none) and each year's past/current/planning comes from its declared dates; the SPA opens on that period (or a "No declared period covers today" page), shows the server's period codes and labels, treats only Regular periods as accounting periods, picks the newest year by value, and shows "Not declared" instead of Open. Built as a Ralph loop (fixed prompt, one self-contained row per iteration) | merged 14 Sep |
| PR3 (konsolidat) | `fiscal_periods` source, `silver_group_periods`, replace `build_date_from_year_period`, guard in the TB-only first build | not started |
| PR4 | Remove Period Status, the Fiscal Period template and `_build_fiscal_vars` | not started |

**Rules to keep:**
- **A period is declared or it doesn't exist.** `period_status.period_row` raises `PeriodNotDeclared`; never add an "Open if missing" fallback, a calendar-year guess or a month-number range. `test_no_stale_period_readers` sweeps for them (its allow-list names functions, not lines).
- **Effective status = the stricter of the row and its year.** Status fields change only through the actions; the guard permits exactly the changes an action declares.
- **Actions act on the database copy.** Each whitelisted action locks the year row `FOR UPDATE`, reloads, decides, and saves; nothing the client sent reaches a decision. A year with no name (built in Python) or `__islocal` (desk) is new: Generate Periods inserts it.
- **Every read a gate decides on is a locking read.** `period_row` locks the year and the period row; the used-period freeze locks the year, then reads documents `LOCK IN SHARE MODE`.
- **Used periods are frozen:** a row a document uses can't be renumbered, re-dated or deleted, and a used year can't be deleted.

**This site has no FY2026 declared.** After deploying #192 the SPA opens on "No declared period covers today" until someone declares FY2026 in EPM Fiscal Year (a data step, not a code change).

**Verified live (local test site):** migrate declared 16 years (2010–2025), 224 rows, equal to `epm_staging.fiscal_periods`; a 38-step walkthrough on FY 2099; the two-process race (submit vs close) refused after the fix; the review's three exploits reproduced on the old code and refused on the new; the bench test 19/19. All test data rolled back or deleted (0 left).

**Lessons:**
- **Locking the parent row doesn't refresh a child-table read.** Under REPEATABLE READ the plain read of the period row returned the old snapshot after a concurrent close committed; only the live race showed it.
- **Frappe `is_new()` is falsy for a document built in Python** (it returns `__islocal`). Host stubs must mirror that.
- **A test gate can pass on 0/0** (zsh doesn't word-split `$VAR`); gates fail on `0/0` and skip lines, one file per argument.
- **A share lock read through a covering index doesn't block a lock on the row.** `SELECT name … WHERE fiscal_year=… LOCK IN SHARE MODE` locks only the unique-index entry; the close's `WHERE name=… FOR UPDATE` didn't wait, so the first deadlock fix still deadlocked live. Lock the same record the other side locks (select a non-indexed column, or lock by primary key).
- **A Ralph loop needs the coordinator's gate to be a real review.** PR2 ran one fixed prompt over self-contained rows; the gates (re-running each row's check and reading its diff) found five follow-ups the rows hadn't asked for — a loading-state breadcrumb, year kinds still by calendar year, an empty home route, a calendar-year fallback, and year order — and one loop agent correctly wrote its out-of-scope find up as a new row instead of fixing it.
- **konsol-exec's Vite build isn't byte-reproducible**: a rebuild can swap the two font files' numbered names and the CSS line pointing at them. Commit the JS a change needs; ignore that churn.
- **An agent must never change the shared environment.** A loop iteration installed pytest into `.venv` unasked (it now runs 25 more test files; kept). The fixed prompt now says: stop and report instead.
- **Verify a hot-copy by a symbol it adds.** A checksum check that compared two empty hashes passed while nothing had been copied, and a live B arm then ran the old code.

## State on 13 Sep — merged, open, next

**User rule (13 Sep): no work on the D365 write-back itself** (`konsol/d365_writeback.py`): it will be dumped and redesigned. Budget Cycle may change, but its D365 push/withdraw calls stay as they are.

**User rules (12 Sep):** remove the demo; fill with the customer's data when Grok's
corrected workbook is ready; until then keep fixing bugs and merging. **Test
live, but DON'T DEPLOY**: no `deploy.sh`, it wastes time. Hot-copy into the
containers and run scripts or dbt from a copy.

| PR | what | state |
|---|---|---|
| konsol **#123** / konsolidat **#151** | #110 entity registry | merged (`becb5a2` / `71d7dc7`) |
| konsol **#127** / konsolidat **#156** | demo fixtures removed / raw schema replaces demo-data.sql | merged (`d13f420` / `1c84114`) |
| konsol **#128** | #126: the build trigger queues a job after commit; TBS mapped | merged `4796146` |
| konsolidat **#157** | #155: every D365 voucher nets to zero at staging | merged `dbfcacf` |
| konsol **#133** + konsol-cli **#5** | #130: a governed build request commits with its caller. The 14 `cli_api` writes are POST-only (the CLI/MCP POST them). Both debounces take one global lock (the `tabDocType` 'Build Approval' row), then a locking read of `tabBuild Approval` (indexed on `build_scope`) | merged `b5e0786` / `01721c0` |
| konsol **#134** / konsolidat **#159** | #131: Consolidation Adjustment follows the conventions below. The workflow is installed by `konsol/workflows.py`; `approve_adjustment` / `reverse_adjustment` go through `apply_workflow`; amend works (`amended_from` added) | merged `530fe16` / `9911947` |
| konsol **#137** | #125: a Build Approval reaper (30 min; spares a job still in RQ; releases the governed Pipeline Run); `run_governed_build` builds only an Approved row; the build job is named and deduplicated | merged `951b0b8` |
| konsol **#139** | #129: a change made while a build runs gets one more build (`rebuild_requested` on the Running approval, re-read under lock at the finish; the reaper follows up a flagged dead build) | merged `859be1f` |
| konsol **#141** | #124: every write-through sync runs after the commit, once per transaction (`clickhouse.after_commit_once`); deletes from `after_delete`; nothing queued during install/import/migrate; a failed sync is logged, never raised | merged `8534c52` |
| konsolidat **#160** | #153: the consolidation report reads ownership from `gold_entity_ownership` | merged `d96c08a` |
| konsolidat **#162** | #154: the four consolidation models delete their scope (pre_hook + append; `gold_fully_consolidated_tb` is a table), so a key that left the SELECT leaves the table. Accepted: a failed run leaves its slice empty until the next run | merged `9e263a3` |
| konsol **#143** | #136: cancel only while the period is open (IC Balance, Allocation Run, Historical Equity Rate, Ownership Period; `period_status.assert_open_on` for dates); Budget Cycle locks in `before_submit` and pushes after the commit . Ranges are gated (an ownership period to its end date or the next period; a rate to the next rate); the Trial Balance Submission cancel is gated too | merged `ea3304b` |

**Conventions for submittable and workflow doctypes (decided 12 Sep):**
1. **Submit is the approval.** Review states are docstatus 0; Approve = submit; nothing changes after submit.
2. **Cancel only while the period is open** (`before_cancel` → `period_status.assert_open`). A cancelled document leaves the warehouse; after close, correct with a new document.
3. **Workflows are installed once** (create if missing, never overwrite), from `after_install` and `after_migrate` via `konsol/workflows.py`, because patches never run on a fresh install. Only doctypes in `INSTALLED` get theirs.
4. Never `self.save()` in `on_submit` / `on_cancel`; set fields in `before_submit` / `before_cancel`; sync after the commit; walk every transition live.

`test_workflow_convention.py` and `test_cancel_period_gate.py` enforce what they can; every submittable doctype now follows them (#143). Submit into a closed period is refused too (#149, PR #160).

**Next (the user's priority order of 13 Sep, group 2 onwards):**
- Group 2 (customer-load critical path) is **done**; see "Group 2" above.
- Group chart (konsol#182) PRs 1–3 are **done**; see "Group chart of accounts" above. Next there: the chart upload by the user, then PR4 and PR5, plus konsolidat #187, #172 and #185.
- Excel correctness: konsol **#105** (decision) → **#104** → **#106**; then **#108**, **#107**.
- Waiting on the four reporting-bases decisions: konsol **#113**, **#111**, **#114**, **#117**.
- Security follow-ups from group 1: konsol **#165**, **#166**; integrity: **#167**, **#168**, **#169**.

**Open questions for the user:**
- Move the repos off iCloud-synced `~/Documents`?
- The wipe scope.
- (Decided 13 Sep: `generate_demo_data.py` deleted, konsolidat #166.)

**Lessons:**
- Live-verify every hook and model change. 814 static tests missed an enqueue TypeError, and `dbt parse` missed a SYNTAX_ERROR.
- A test file that needs frappe is skipped by the host runner (and listed). Load the module by path, or exec the controller against a stub frappe (`test_consolidation_adjustment_lifecycle.py`). Check that a new test file is counted; add it to the runner's must-run set if it guards security.
- Hot-copied request-path code is not live until gunicorn reloads: `docker exec` into the backend container then send HUP to the master (PID 19; confirm via `/proc/<pid>/status`). Restart the worker container for job code.
- Frappe v15's `RetryBackgroundJobError` path ends every retried job in `AttributeError: job`; retry inside the job instead.
- A security source test that blocks bad shapes one at a time is an arms race; pin the exact shape, count every binding, check the loaded function, and test the rule by behaviour.
- `validate_workflow` never checks a state's docstatus, and a direct `submit()` under a workflow isn't a transition. Guard both in the controller.
- A `docker cp`'d dir must be `chown`ed to frappe, or dbt exits 2 silently. Grep for `OK created`, not just PASS/FAIL.
- `frappe.db.after_commit` callbacks run after the last commit: one that raises breaks a committed request, and anything they write is never committed. Log with `log_error(..., defer_insert=True)`, and check the install/migrate flags when queuing, not when running.
- A contract test over controllers must merge inherited methods (Reporting Hierarchy inherits `on_update` and overrides the `_resync` it calls). Mutation-check a new test against the pre-fix code.
- dbt `delete+insert` never removes a key that left the SELECT. Replacing a slice means deleting the slice itself (#154).

## Found this session (all filed)

| issue | what |
|---|---|
| konsolidat **#155** | **P0.** Every GL credit is booked as a debit. `4caf9aa` (#118, 29 Jun) dropped `IsCredit` from `stg_d365_fo__gl_entries`; the raw data carries the sign **only** there (927/927 vouchers balance with the flag, 0/927 as signed). This is baseline error `assert_silver_gl_debit_credit_balance`, **not** a "demo-data tension". Budgets lose their sign in the generator itself. |
| konsol **#140** | A build that fails to start loses the changes it absorbed while Approved |
| konsol **#142** | A fresh site's warehouse staging stays empty until the first `bench migrate` |
| konsolidat **#161** | The consolidation report's entity columns include periods outside the ownership window |
| konsol **#135** | A budget-dimension publish commits mid-transaction: `apply_schema`'s Budget Line Custom Field sync commits through `frappe.db.updatedb` |
| konsol **#136** | Five more submittable doctypes break the conventions (sync in the transaction, `db_set` after submit, no period gate) |
| konsol **#124** | 32 write-through hook syncs across 14 controllers run *before* commit, so a rollback leaves a ghost row in ClickHouse. Entity is fixed in #123. |
| konsol **#129** | The debounce counts a Running build as pending, so a TB change during a build can miss gold |
| konsol **#130** | `request_governed_rebuild` commits inside hooks (Allocation Run before_submit, schema publish) |
| konsol **#131** | Approving a Consolidation Adjustment (update-after-submit) never reaches staging or requests a rebuild |
| konsol **#126** | The build trigger commits inside document hooks. On submit, Frappe runs `on_update` before `on_submit`, so `docstatus=1` lands before the ClickHouse sync. Affects Ownership Period, IC Balance, Historical Equity Rate, Consolidation Adjustment and Allocation Run, and blocks mapping Trial Balance Submission. The fix is the job pattern #123 built for Entity. |
| konsol **#125** | A Build Approval stuck in `Approved` suppresses every auto-build of its scope forever. `BAPR-00001` (staging) has been stuck since 6 Sep. |
| konsolidat **#152** | deploy.sh OOM: six services build the same image in parallel, and ClickHouse is OOM-killed with them (`RestartCount=3`). |
| konsolidat **#153** | `build_consolidation_report.py` has been broken since F2 (reads retired columns). |
| konsolidat **#154** | `gold_consolidated_trial_balance` delete+insert never deletes a key that left the SELECT, so stale slices stay until `--full-refresh`. |

## Excel read path: measured, fixed, and why not Cube (16 Sep)

**Shipped (`9347eea`, konsol#194 + #231).** The Excel read helper
`api._clickhouse_query` was still sending its SQL in the **URL** — konsol#193
fixed `clickhouse.execute()` but never this second, separate client. Above about
1,500 cells in one group the URL exceeded what ClickHouse accepts and the whole
chunk failed with `HTML Form Exception: Field value too long`. The add-in chunks
at `MAX_BATCH_SIZE = 2000`, so **every dense sheet was guaranteed to hit it**,
and `_batch_query_clickhouse` swallowed it into a per-cell
`errors: ['ClickHouse query failed']` that named nothing.

| cells, one group | before | after |
|---:|---|---|
| 300 | 18 ms | 15 ms |
| 1,200 | 88 ms | 74 ms |
| 2,000 | **failed** | **167 ms** |

Also shipped: a forced sync now raises instead of failing silently, and a sync
fills a sibling table and swaps it in, so a failed sync leaves the previous rows
instead of an empty table. And konsol#231 took `periods` out of the batch
grouping key, so a year of monthly cells is one query rather than twelve.

**Cube was evaluated and declined — konsol#232, labelled `don't-fix`.** It is
deployed, idle, has **zero pre-aggregations** defined, and **nothing in konsol
calls it**. Its schema files are hand-written and duplicate the
Dataset/Measure/Dimension registry. Reopen only if a measured query crosses
about a second, a non-Excel client needs the semantic layer, or concurrency
rather than latency becomes the limit — and even then a Redis cache inside
`_batch_query_clickhouse` reuses infrastructure that already exists.

**A measurement trap worth not repeating.** An earlier benchmark of mine varied
group count and cell count *together* (1 group / 400 cells versus 60 groups /
24,000 cells) and concluded cost scaled with groups at ~29 ms each. A controlled
run held cells at 1,200 and varied only groups: **about 88 ms either way.**
**Cells dominate; groups are close to free.** The "~29 ms per group" figure and
everything extrapolated from it are void. Hold one variable fixed.

**Nothing caches.** The same batch three times cost 280, 273, 280 ms. That
measurement was not confounded and is the real argument if concurrency ever
becomes the limit.

## One customer or many: the product-level audit (15 Sep)

**Decision (user, 15 Sep): for multi-tenant, the dbt project moves into the
Frappe app — it is the right home for it — and the ELT/ETL layer stays out.**

Today the stack is **single-tenant by construction**: ClickHouse creates fixed
`epm_*` databases with no tenant, site or customer column anywhere in
`init-db.sql`; konsol rewrites the vars block of `dbt_project.yml` in place;
Cube carries no security context. A second Frappe site clobbers the warehouse.
So "many customers" currently means many deployments, and any per-customer
setting that lives in `dbt_project.yml` is a deployment artefact rather than
product configuration. Moving dbt into the app sharpens that: the project
becomes one file shipped identically to every tenant, so a dbt var can only
ever hold a product-wide default — never a customer's chart account.

### What is already right (do not spend effort here)

- **Zero customer identifiers in code** — 0 hits across every `.sql`, `.py`,
  `.yml`, `.js` and `.json` in konsolidat.
- **Account roles are declared, not hardcoded.** konsolidat#198 removed the
  one-sided debits to literal `'1800'`/`'1900'`; the deal journals and IC
  eliminations read `goodwill_account`, `nci_account`, `investment_account`
  and `ic_difference_account` from the group root.
- **Statement classification comes from the chart** (`statement_section`), not
  from account-number ranges. No prefix or `between` logic on account codes
  anywhere in 106 models.
- **No hardcoded currency** in the warehouse at all.
- **EPM Fiscal Year already supports** Monthly (12), 13 Periods (4 Weeks),
  4-4-5 and Custom, with arbitrary start and end dates.

### Filed (15 Sep)

| issue | what |
|---|---|
| konsolidat **#206** | Variance analysis filters `scenario_id = 'BUDGET'`, but `gold_spread_budget` emits `BUDGET_2024`/`FORECAST_*` — the model's own comment says they are disjoint. So variance works for a D365-sourced budget and **silently returns nothing for the product's own budgeting module**. Fix: filter `data_source`, or join `scenario_definitions` on `scenario_type`. |
| konsolidat **#207** | D365 cannot be switched off: 11 bronze models `ref()` `stg_d365_fo__*` directly, so `erp_sources` is asymmetric by accident. With ELT out of scope for multi-tenant this is a blocker, not an inefficiency. |
| konsolidat **#208** | The NCI account is declared twice: `var('ic_nci_account', 'NCI')` in dbt and `consolidation_groups.nci_account` from konsol#202. `ic_difference_account` is the pattern to copy. |
| konsolidat **#209** | Materiality is the literal `0.005` in 33 places across 8 models; `ic_difference_tolerance` on the group root is the precedent for declaring it. |
| konsol **#210** | The declared fiscal calendar is not honoured below EPM Fiscal Year: `build_date_from_year_period` forces FY = calendar year and clamps periods to 1–12; `budget_periods.PERIOD_FIELDS` is `period_01..12`, a **doctype column shape**, so a 13-period customer cannot budget at all; `report_compiler` hardcodes Jan–Dec. konsol#189 PR3 covers only the dbt third. |
| konsol **#211** | ~~Product report templates hardcode account codes `4010`/`5010`~~ — **shipped `d37e6b0`**: templates now take their P&L lines from the chart. |

**Also shipped since:** konsol#215 gave Build Approval a real Frappe Workflow —
`Pending Review --Approve--> Approved` is **EPM Admin only** — which closes
konsol#168, the "approving a full rebuild is a dropdown edit" finding from the
doctype map below.

**Public-repo hygiene, 15 Sep:** a sweep of every issue body and comment in both
repos found the customer named in 8 issue bodies and 3 comments, all from
earlier sessions. All sanitised; both repos now grep clean. Note that GitHub
keeps edit history, so this removes the name from search and the API but is not
full redaction. **Grep before writing a customer's name, entity codes, or its
reporting-segment names into an issue — segment names identify a customer as
surely as its own name does.**

**Sequencing:** konsolidat#207 and #209 touch the same model tree the
dbt-into-the-app move will touch, so they are cheaper done as part of it.
konsolidat#206 and konsol#211 are independent and can go any time; #206 is the
one where a shipped feature returns nothing for any customer not on D365.

### Also filed this session, from the deal layer — all shipped in `31d6a5f`

| issue | what |
|---|---|
| konsol **#203** | `Capitalise` accepted under IFRS and US GAAP; both require expensing. Found by running all 96 policy combinations: 64 accepted, refused only by the two framework rules. |
| konsol **#204** | Full-method NCI is grossed up from the consideration (`consideration ÷ share × (1 − share)`); IFRS 3 wants NCI at its own fair value, which is lower because of the control premium. **Name clash: konsolidat#204 is a different issue** on the adjacent PRD-4 partial-share seam. Always say which repo. |
| konsol **#205** | NCI measurement is group-wide; IFRS 3.19 makes it a per-combination election. |
| konsol **#206** | A waived Acquired Balance Sheet gives net assets of zero, so goodwill absorbs the whole consideration. The waiver was written; the derivation it promises was not. |
| konsol **#207** | Derive the Acquired Balance Sheet from the trial balance, as `_has_tb_at_or_before`'s own docstring already promises. |
| konsol **#208** | Fair Value Allocation Profile — reusable weights for placing a deal's step-up, modelled on Spread Profile. |

### The doctype map

`docs/design/doctype-planes.md` sorts all 60 doctypes into three planes —
**configuration (27), control (6), operating (13)** — with the build order each
one enforces and nowhere states, the operations that actually exist as buttons,
and eight verified findings. Written from `main` at `fb58daa`. The sharpest of
them: **Build Approval, which can rebuild every gold table, has no role check
and no buttons** — `workflow_state` is a plain Select, nothing checks a role on
`Pending Review → Approved`, there is no `has_permission` hook, and DocPerms
grant EPM Analyst write. Approving a `full` rebuild is a dropdown edit.

## The standing delivery loop (user rule, pre-authorized)

Build → open PR(s) → code review → fix all findings → squash-merge → verify
main CI → record in Engram. No per-PR permission needed. **Re-review the fix
commits too.** This session the second review found three bugs introduced by
fixes, the same shape as last month.

**How the loop runs since 13 Sep (user rules):**
- **Small tasks.** Plan first, then keep a task list file (`.claude/memory/active/tasks-<feature>.md`). Each task is tiny, with its test and a done-command. One fresh agent per task gets only that task's brief. The coordinator runs the done-command; red becomes a new tiny task. At most 3 in parallel.
- **Test first.** For bug fixes, pure rule modules and dbt rules, the failing test is committed first, and the PR shows the red run, then the green run.
- **Token care.** Don't resume large agents for small fixes. Run one review per PR pair. Run the full live A/B once, near-final. Say the cost before expensive work.

**Don't wave a failing baseline test through as "known".** Query what it
measures. `countIf(period_credit > 0) = 0` would have exposed #155 weeks ago.

## Where things are

| what | where |
|---|---|
| konsol (Frappe app), EDIT HERE | `~/Documents/frappe-bench/bench-15/apps/konsol` on `main`. Each PR gets a worktree, `~/Documents/frappe-bench/konsol-wt-<issue>`, removed after merge |
| konsol CLAUDE.md | **local only**: `konsol/.gitignore` ignores it on purpose (public repo). It holds the Frappe rules and the conventions above. Never force-add it |
| konsolidat deploy checkout | `~/Documents/grynn/konsolidat/repo` on `main` @ `9911947`, clean. The container's `/home/frappe/dbt_project` is a **bind mount** of `repo/dbt_project`: a `docker cp` there writes into this checkout |
| Deploy-owned checkout, NEVER EDIT | `repo/docker/frappe/konsol` |
| Engram | `.claude/memory/` in the bench checkout (gitignored) |

**Deploy needs `COMPOSE_PARALLEL_LIMIT=1`** until #152 is fixed:

    cd ~/Documents/grynn/konsolidat/repo
    COMPOSE_PARALLEL_LIMIT=1 KONSOL_REPO=~/Documents/frappe-bench/bench-15/apps/konsol \
      KONSOL_BRANCH=main ./deploy.sh > log 2>&1; echo "exit $?"

Capture deploy's own exit code; a trailing `echo` reports 0 even on failure.

**Local stack right now (17 Sep):** konsol `main` @ `9903cbd` (konsol#105
Decision 1) hot-copied into backend and worker — `api.py`,
`hierarchy_query.py`, the Dataset doctype JSON and controller,
`fixtures/dataset.json` and the add-in `functions.json`, each md5-verified in
both containers. `reload_doc` ran for Dataset, so `tabDataset.default_measure`
exists, and the nine shipped datasets carry their value. **Those nine were set
by a targeted write, not a fixture import** — `sync_fixtures` re-imports every
konsol fixture (chart, measures, scenarios, spread profiles) and konsol#230
documents that it force-overwrites whatever a site holds; the next real migrate
re-imports `fixtures/dataset.json` and should land on identical values. Cache
cleared and both containers restarted, verified by the new code being loaded
(`period_net_amount` occurs 0 times in the container's `api.py`). On
the local test site the Consolidation Adjustment workflow carries the F7 roles
(EPM Analyst drafts, EPM Admin approves); no test users are left. The dbt
project is bind-mounted from the konsolidat checkout. The AMIT and ZZ test data
are gone. Nothing was redeployed.

**Verified on live data, not on empty result sets:** actuals blank →
`-24,640,361,228.18`, identical to explicit `period_net_amount` and different
from `period_debit`; consolidated blank → `-12,278,292,000.06`, matching an
independent ClickHouse measurement; cashflow blank → `-8,532,000,000.0`.
Variance's blank and explicit reads give the *identical* downstream refusal (no
active budget scenario for FY2024, konsol#214 working), so the default
resolved. The three driver datasets fail with `UNKNOWN_TABLE` —
`epm_staging.fact_headcount`, `fact_area_sqm` and `fact_revenue_by_product` do
not exist on this site. A first pass read `US_ECL / 4000`, which has no rows,
and got `0.0` everywhere: **an empty result returns `0.0` for any valid
measure, so it proves nothing. Pick keys with data and compare blank vs the
named measure vs a different one.**

Local test loops: `.venv/bin/python scripts/run-host-tests.py` → **2359/2359 passed across 158 files** on main at `9903cbd`, with 8 files skipped (the known live-site/pytest set — check that list, see konsol#248); `cd close-ui && node --test src/` → 394/394 on `close-d1` (konsol-exec and its tests were removed in konsol#305 R01).

Drive the live stack without a deploy by `docker cp` into
the backend container (dbt files there land in `repo/dbt_project`, which is bind-mounted) plus a plain script with
`frappe.init(site=<the local test site>); frappe.connect()`. After hot-copying
`hooks.py`, call `frappe.clear_cache()`, because hooks are cached in redis.
Verify a model *dropping* rows with `--full-refresh` (#154). A full `dbt build`
SKIPS the consolidation chain: run
`dbt run --select +<model>+ --exclude gold_spread_budget+` and then
`dbt test --select <names>`.

## Contracts a future session must not break

1. `dbt_project.yml` has two konsol-managed marker regions. konsol splices
   only inside them and refuses when they're absent.
2. `erp_sources` is a committed engineering decision. Never re-derive it from
   Connector state (#139).
3. One write-through mechanism: `resolve_sync_filters(doctype)` decides which
   rows sync; `reconcile_all` discovers `CH_TABLE`+`CH_FIELD_MAP`. Keep
   `_REFERENCE_TABLE_DDL` identical to konsolidat's `init-db.sql`
   (`epm_staging.entities` is now in both). New syncs go through
   `frappe.db.after_commit`, once per transaction (#124).
4. Ownership lives only in Ownership Period, keyed on
   `(consolidation_group, data_area_id)`. Roots take no period.
5. Consolidation is multi-level through `epm_staging.consolidation_ancestry`;
   `gold_entity_ownership` is the only ownership source.
6. `dbt_project/seeds/` does not exist.
7. `konsol/fixtures/` is force-reimported on every migrate, and holds
   **reference data only** since #127 (the demo is gone). A site's own data
   (ownership, budgets, groups, mappings) never goes there. Anything seeded
   during migrate must run BEFORE `_reconcile_clickhouse()`; nothing is seeded
   now. `test_fixtures_reference_only.py` enforces the directory's contents.
8. **(new)** An entity's currency comes from `silver_entity_currencies`
   (konsol's Entity first, the ERP second). `gold_consolidated_trial_balance`
   joins **resolved** currencies only. Never join `silver_legal_entities`
   directly again.

## Traps (full list in memory/semantic/konsol-gotchas.md)

- `["in", ["", None]]` never matches NULL; a blank Link is stored as NULL.
- Write an unset field as `DEFAULT`, not NULL or `''`.
- ClickHouse `Date` holds 1970-01-01…2149-06-06 and clamps silently.
- `join_use_nulls=0`: an unmatched LEFT JOIN fills with the DEFAULT, so
  `coalesce` and `is null` don't work across it. Use UNION + GROUP BY or `NOT IN`.
- An alias equal to a column read by a sibling aggregate raises
  **CYCLIC_ALIASES**. `anyIf` over no rows returns `''`.
- Frappe case-corrects Links (`usd` → `USD`); `rename_doc` never fires
  `on_update`; `frappe.get_all` ignores permissions.
- The Bash tool's shell is **zsh**: `$VAR args` doesn't word-split. The
  containers have no `ps`; use `/proc/*/cmdline`.
- RTK (global Bash hook) condenses output. Grep exact counts; use
  `rtk proxy <cmd>` if a number looks collapsed.
- **`~/Documents` is iCloud-synced.** iCloud leaves "name 2.ext" copies,
  and has brought back files `git clean` removed. A `* 2.sql` in dbt_project
  is a model with a space in its name (#139's failure). Before any
  deploy/dbt/merge, run `find <repo> -name "* 2.*" -not -path "*/.git/*"`, and
  delete only copies that `cmp` identical to the original.
- **Verify dbt changes from a copy outside the bind mount**
  (`docker cp` to `/home/frappe/dbt_project_<x>`, then `--project-dir`), not in
  `/home/frappe/dbt_project`. That directory IS the deploy checkout.
- Check the remote, not just the commit. konsolidat's worktree tracks only
  `main`, so verify pushes with `git ls-remote`.
