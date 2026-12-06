---
title: Cost allocation
audience: Group Accountant
section: Concepts
order: 160
---
Cost allocation moves the cost of service departments (IT, HR, facilities) to the departments they serve. It works inside one entity. It is management reporting only: it never changes the trial balance, never posts to your ERP, and never touches the consolidated numbers. It runs as its own build, so a problem in allocation cannot stop a close.

Everything lives in **Planning → Allocation**.

## What you declare

- **Allocation Dimension** on the rule set: the dimension that holds your departments, for example Cost Center. It must be Published and In Budget.
- **Driver**: the basis of the split, for example Headcount or IT Tickets. A driver names its dimension, optionally a unit, and its **Source**: where its values come from (see the next section).
- **Statistic**: the driver's values for one entity, scenario and fiscal year, one value per period and department. Upload them from a CSV file (`fiscal_period,member,value`) with **Load from File**. A budget run needs a budget-scenario statistic, even when the values equal actuals. Approve the statistic before you use it. Only a driver whose Source is Uploaded Statistic takes statistics.
- **Rule Set**: the method, the cost pool accounts, the steps (who sends, by which driver, on which **Basis**: a share of the pool or a declared rate) and each step's receivers. Two choices on the rule set decide the treatment:
  - **Receiver Account**: *Sender's Own Accounts* keeps the cost on the account it was booked on (rent stays rent). *Declared Allocation Account* moves received cost onto one account you name, for example "Allocated Shared Cost".
  - **Amounts After Approval**: *Follow Latest Data* recomputes the amounts whenever the trial balance or budget changes. *Freeze at Approval* keeps the amounts of the first build after approval. If the data changes later, a warning reports the difference; cancel and re-approve the run to refresh it.

## Where a driver's values come from

Every driver has a **Source**. It decides where **Compute Weights** finds the values it turns into shares.

- **Uploaded Statistic**: a statistic per entity, scenario and fiscal year, loaded from a CSV file, as described above. Use it for values that live outside the ledger and change with the scenario, for example tickets or square metres.
- **Fixed Weights**: shares you declare on the driver, one row per department with **Effective From** and **Effective To** dates. They apply to every scenario: a budget run and an actual run read the same rows. A window must cover the whole period. If a department's share changes inside a period, Compute refuses and names the department, so start a new window on the first day of a period. Leave Effective To blank for a share that still applies.
- **Account Set**: values read from the trial balance when you compute: the run's entity, scenario, fiscal year and period, on the driver's accounts and their descendants. **Value Sign** says how to read them: *As Booked*, or *Reversed* to turn a credit balance positive, which you need for revenue. The driver's dimension must be In Budget, because the scenario trial balance carries only budget dimensions. A department with no trial balance rows is missing and refuses the run. A zero is a real zero: the department receives nothing. A negative value after the sign refuses the run; pick the other sign or a different account set.

Whatever the source, the weights are fixed when the run is computed and stored on the run, with the window or the accounts they came from. Approval checks them again: if the fixed weights or the trial balance changed in between, approval refuses and asks you to compute again. After approval the run keeps its weights. If the trial balance moves later, the warehouse reports a warning that names the run; it does not change the approved run. **Amounts After Approval** still governs the pool amounts, not the weights.

Switching a driver's Source asks before it removes the rows entered for the old source. A driver whose Source is not Uploaded Statistic refuses a statistic.

In the worked example below, Headcount could be a Fixed Weights driver: HR 2, Sales 5, Ops 3, each Effective From the first day of the fiscal year. Compute gives the same shares in every period and scenario until you add a new window. If IT's cost should instead follow each division's revenue, make a driver with Source Account Set, the revenue accounts, and Value Sign Reversed: a department that booked 500 of revenue counts 500, not −500.

## Intercompany accounts

An allocation may not move cost on an intercompany account: one with **Allow Intercompany** ticked in the group chart (Main Account). Consolidation eliminates intercompany balances, so allocated cost on such an account would be counted twice at group level, or show a cost the group does not have.

- A rule set refuses to save a **Cost Pool Account** that is intercompany, or a heading with an intercompany account under it (a group includes its descendants), and an intercompany **Allocation Account**. The message names the account and what to change.
- The check runs when the rule set is Active. A Draft or Inactive rule set from before this rule can still be edited and retired; making it Active is refused until the account is changed.
- If an account becomes intercompany after the rule set was saved, approving a run refuses and names the run, the rule set and the account. Change the rule set, then compute the weights again.
- A run that is already approved is not re-checked: the next migrate reports every approved run and rule set on an intercompany account. Cancel and re-approve such a run after changing the rule set.
- An **Account Set** driver may read intercompany accounts. Its accounts are a statistic the pool is split by: nothing is posted on them. A Declared Rate charge is rate × driver units, but it is booked on the Allocation Account, which is checked. Whether intercompany revenue should drive a split is your policy.

## Methods

- **Direct**: each sender gives its cost straight to the departments it serves. A sender may not receive, so service departments are never charged for each other.
- **Step-Down**: use it when one service department also uses another's services (HR uses IT). Senders go in step order: put the department that serves the others first. A sender passes on its own cost plus whatever earlier steps gave it, and receives nothing after its own step.
- **Reciprocal**: use it when service departments serve each other, for example IT supports HR and HR recruits for IT. Konsol solves the exchange exactly, with no iterations and no rounding plug. Step order does not matter. A department may not serve itself. A group of departments whose cost can never reach a department outside the group is refused, and the refusal names them.

## Charging a declared rate

Each rule has a **Basis**. It decides how much the sender charges.

- **Share of Pool**: the sender's whole pool is split over its receivers by the driver. This is the treatment in the examples below. The sender ends at zero.
- **Declared Rate**: the sender charges a rate per driver unit, for example 50 per IT ticket. A receiver with 8 tickets is charged 400, whatever the pool. Charges are exact: rate × units, with no rounding.

Rates live on the rule set, in the **Rates** table, one row per step and validity window (**Effective From** and **Effective To**). A window must cover the whole period. If a rate changes inside a period, Compute refuses and names the step, so start a new window on the first day of a period. Leave Effective To blank for a rate that still applies.

A rule set with a Declared Rate rule must use **Declared Allocation Account**. The receivers are charged on that account, the sender is credited there for what it charged, and the sender's own costs stay on its own accounts. *Sender's Own Accounts* is refused for a rate rule, because a fixed charge cannot be matched to the accounts the pool was booked on.

A rate sender rarely charges exactly its pool. The difference is its **absorption variance**: pool + cost received − charged. Positive means under-absorbed (it charged less than it cost), negative means over-absorbed. The variance is reported per rate sender in the **Cost Allocation Result** report (Absorption view; **View Result** on the approved run opens it). It is never spread to receivers.

The methods treat a rate sender like this:

- **Step-Down**: a rate sender's charge is fixed, so cost it receives from earlier steps does not flow on. It stays with the rate sender and shows in its variance. A share sender in a later step passes on a rate charge like any other cost it received.
- **Reciprocal**: rate senders are exits from the solve. Their charges are fixed, so they take no part in the exchange; the solve covers the share senders only.

Take the worked example below with IT as a rate sender instead. IT's pool is 1,000 and its rate is 50 per ticket. Tickets: HR 5, Sales 8, Ops 6. HR stays a share sender by headcount, 5/8 to Sales and 3/8 to Ops.

| step | from → to | basis | units | charged |
|---|---|---|---|---|
| 1 | IT → HR | 50 per ticket | 5 | 250 |
| 1 | IT → Sales | 50 per ticket | 8 | 400 |
| 1 | IT → Ops | 50 per ticket | 6 | 300 |
| 2 | HR → Sales | share 5/8 of 650 | | 406.25 |
| 2 | HR → Ops | share 3/8 of 650 | | 243.75 |

IT charges 950 against a pool of 1,000, so its absorption variance is +50, under-absorbed. HR holds its own 400 plus the 250 charged by IT, 650, and splits it.

| department | before | after |
|---|---|---|
| IT | 1,000 | 50 (variance) |
| HR | 400 | 0 |
| Sales | 0 | 806.25 |
| Ops | 0 | 543.75 |
| Total | 1,400 | 1,400 |

Sales receives 400 from IT and 406.25 from HR. Ops receives 300 from IT and 243.75 from HR. The 50 that IT did not charge stays with IT as its variance, so the total is still 1,400. Had the rate been 60, IT would have charged 1,140 and its variance would be −140, over-absorbed.

The rate is fixed when the run is computed and stored on the run's weights, with the window it came from. Approval checks it again: if the rate changed in between, approval refuses and asks you to compute again.

## A worked example

One entity. IT supports everyone with a laptop, including HR's own staff. HR serves the two divisions, Sales and Ops.

```
Company
├─ Shared Services
│  ├─ IT     cost 1,000   (account 6000)   serves HR, Sales, Ops
│  └─ HR     cost   400   (account 6000)   serves Sales, Ops
└─ Divisions
   ├─ Sales
   └─ Ops
```

Driver: Headcount (HR 2, Sales 5, Ops 3). Rule set: Step-Down, Sender's Own Accounts.

- Step 1: IT sends to HR, Sales and Ops, by headcount: 2/10, 5/10 and 3/10.
- Step 2: HR sends to Sales and Ops, by headcount: 5/8 and 3/8.

**Compute Weights** on the run turns the statistic into those shares. It refuses if any department is missing a value and lists every gap. **Preview Sender Pools** shows the cost to be allocated: IT 1,000, HR 400.

After approval, the allocation lines are:

| step | from → to | sent | received |
|---|---|---|---|
| 1 | IT → HR | IT −200 | HR +200 |
| 1 | IT → Sales | IT −500 | Sales +500 |
| 1 | IT → Ops | IT −300 | Ops +300 |
| 2 | HR → Sales | HR −375 | Sales +375 |
| 2 | HR → Ops | HR −225 | Ops +225 |

HR receives 200 of IT's cost because IT supports HR's 2 people too. Step-Down charges HR for that first, and HR then passes on 600: its own 400 plus the 200 from IT. If IT served only Sales and Ops, you would leave HR off IT's receivers, which is the Direct method.

| department | before | after |
|---|---|---|
| IT | 1,000 | 0 |
| HR | 400 | 0 |
| Sales | 0 | 875 |
| Ops | 0 | 525 |
| Total | 1,400 | 1,400 |

The total is conserved to the cent. Allocation never creates or loses cost.

- With **Declared Allocation Account** 6999: IT and HR are relieved on 6000, and Sales and Ops receive the cost on 6999.
- With **Freeze at Approval**: if IT's cost later becomes 1,200, a Follow Latest Data run moves to Sales 975 and Ops 585. A frozen run stays at 875 and 525, and the drift warning names the run.

## Reading the result

**View Result** on an approved run opens the **Cost Allocation Result** report with the run set (also under **Planning → Allocation**). Every EPM role can open it, and so can an Entity Accountant, who sees the runs of their own entities only. It shows the lines the warehouse built for that run, in entity currency, in four views:

- **By Department**: for each department, Booked (the run's accounts in the trial balance today), Sent, Received and After = Booked + Sent + Received, with a Total row. For the worked example: IT Booked 1,000, Sent −1,000, After 0; HR Booked 400, Sent −600, Received 200, After 0; Sales Received 875; Ops Received 525; Total Booked 1,400 and Total After 1,400. The total's After equals its Booked: the report shows that the cost was conserved rather than assuming it.
- **By Account**: the same per department and account. With Declared Allocation Account 6999, IT and HR show Sent on 6000, and Sales and Ops show Received on 6999.
- **Lines**: every line of the run: step, side (sent or received), hop (own or pass), basis, origin, sender, receiver, driver, account, coefficient and amount. HR → Sales in step 2 is two hops: HR's own 250, and 125 passed on from IT.
- **Absorption**: for each Declared Rate sender, pool, received, charged and variance. In the rate example, IT: pool 1,000, charged 950, variance 50 (under-absorbed). A run without a rate step says so instead of showing an empty table.

A draft run shows nothing yet: the allocation runs after approval. An approved run whose build has not run yet says so. A Freeze at Approval run names the time it was frozen. Booked is always today's trial balance, so if IT's cost later becomes 1,200, the frozen run shows IT After 200: the amount that moved since the freeze.

The **Allocated Profit and Loss** report (under **Planning → Allocation**) shows each department's profit and loss after every approved run of a period: choose the entity, scenario, year and period. It is a tree. Each department is a row with its sums; under it, one row per account with Booked (the trial balance), Allocated (the sum of the runs' lines, live and frozen) and After = Booked + Allocated, and the runs that touched the account; then a **Profit after allocation** row, which is minus the sum of After over the department's profit-and-loss accounts, so profit reads as a positive number. Amounts are debit-positive, like the trial balance. A Total row closes the report; its Allocated is 0 when the allocation conserved the cost, and the message says so.

For the worked example: IT Booked 1,000, Allocated −1,000, After 0; HR Booked 400, Allocated −400, After 0; Sales Allocated 875 and Ops 525 on account 6000. If Sales also booked revenue of 5,000 on an account no run touches, that account passes through unchanged and Sales' Profit after allocation is 4,125: 5,000 of revenue less the 875 of cost it now carries.

**Year to Date** sums periods 1 to the chosen period. A department with no value on the allocation dimension shows as **Unassigned**. If the period allocates on more than one dimension, the report asks you to choose one in **Dimension**; **Member** narrows the tree to one department. A period no approved run has been built for says so instead of showing zeros, and so does an account declared Balance Sheet that a run touched: it is shown, but left out of the profit line.

## Allocated P&L in Excel

The same numbers reach a workbook through the Excel add-in's `=K.EPM` with the scenario word `allocated_pnl`. Its measures are `booked_amount`, `allocated_amount` and `after_amount` (the default, booked plus allocated). Before the first formula, declare the dimension the runs allocate on (`department` in the worked example) on the `allocated_pnl` Dataset and tick **Required**; a formula then names a member:

```
=K.EPM("E1", 2026, 3, "6000", "", "allocated_pnl", "department=Sales")
```

For the worked example that cell reads 875: Sales' share of IT and HR. A formula that leaves the required dimension out is refused, with a message naming the Dataset and the dimension; it is never the departments added together.

A group of departments is read through a Reporting Hierarchy built on the allocation dimension: name the hierarchy and the node instead of `department=...`, and the cell reads the node's departments added together, as the tree stood at the period's end date. At a leaf the number is the flat formula's; at a group it is the sum of its leaves. The hierarchy must be built on an in_budget dimension, and `scenarioId` must be given. The Excel add-in page has the details.

```
=K.EPM("E1", 2026, 3, "6000", "", "allocated_pnl", "", "ACT", "DEPT_TREE", "Commercial")
```

## The group view

The **Group Allocated Profit and Loss** report (under **Planning → Allocation**) shows each department's profit and loss after allocation across a consolidation group, in the group's currency. Choose the Consolidation Group, the actual scenario, the year and the period. The tree is the same as the entity report's: a department row with its sums, one row per account with Booked, Allocated and After, a **Profit after allocation** row per department, and a Total.

Each entity's allocated P&L is translated at the rate, and carried at the share, that the consolidated trial balance already applies to that entity and period. Nothing is recomputed: the rate is the one the consolidated trial balance used for the account (the chart's declared method decides it: Average for a P&L account, Closing for one declared at closing), the share is 100% for a subsidiary consolidated in full and the operator's share for a joint operation (proportional). An entity held at equity, one with method none, a period outside the ownership window and an entity in no group are excluded, as they are from the consolidated trial balance: the message names each of them with the reason, under **Not in this view**, so the figure is never read as the whole group when it is not. The entities the figure holds are listed too, each with its method, share and rate. The statutory consolidation is untouched; this is a management view beside it.

An example in a group that presents in USD. Entity E1 books in EUR and is consolidated in full; the consolidated trial balance translates its P&L at an Average rate of 1.1. Entity E2 books in USD and is a joint operation at 50%. In E1, IT's 1,000 of cost goes to Sales; in E2, IT's 400 goes to Ops.

| department | E1 (EUR, full, at 1.1) | E2 (USD, 50%) | group (USD) |
|---|---|---|---|
| IT, before | 1,000 → 1,100 | 400 → 200 | 1,300 |
| IT, after | 0 | 0 | 0 |
| Sales, received | 600 → 660 | — | 660 |
| Ops, received | — | 400 → 200 | 200 |

The group total is unchanged by the allocation: the translated lines of each entity still net to zero, because every account of a run translates at one rate. An allocation reclassifies amounts the consolidation has already translated, so it must create no exchange difference (IAS 21, the rule the year-end close follows): a rule set whose Cost Pool Accounts and Declared Allocation Account carry different Fx Methods on the chart (a blank Fx Method counts as closing) is refused when it is activated, and its run is refused at approval, with every account and its method named. A Balance Sheet account is refused as the Allocation Account for the same reason: the consolidation retranslates it at each closing rate, so the group view could never tie it out. An Allocation Account declared at the historical rate is refused too, even when the pool's accounts are historical as well: a historical rate is the one the equity movement that posted the balance carried, read back from the consolidated trial balance, and an Allocation Account no trial balance row ever touched has no such row, so the group view would have no rate for it and would have to leave its lines out. The warehouse's conserved check stays as the backstop and names the slice and both rates. An entity bought or sold mid-period under Pro-rate by days is carried at the fraction of the period the group held it, the same fraction the consolidation's deal journals remove. In the Closing period the year-end close is applied to the rows the consolidation itself closes (a Closing period the entity uploaded itself is activity, in the consolidated trial balance and here alike), so a department's booked P&L nets to zero through the close in group currency, except in a year with a pro-rated deal period or a proportional share change, as in the core. Where the view's booked amount disagrees with the consolidated trial balance, the report says so rather than showing the figure as the group's.

The same numbers reach Excel through `=K.EPM` with the scenario word `allocated_group_pnl`: the entity argument is the Consolidation Group code, and the dimension is declared on the `allocated_group_pnl` Dataset and marked Required, as for `allocated_pnl`. Budget and forecast allocations are not in the group view yet; the warehouse lists them by name as not translated.

## A reciprocal example

Same entity. IT and HR serve each other, and both serve Sales and Ops. Rule set: Reciprocal. IT sends its cost by **IT Tickets**. HR sends its cost by **Headcount**.

- IT: own cost 1,000, sent to HR 5, Sales 3, Ops 2 (50%, 30%, 20%).
- HR: own cost 400, sent to IT 4, Sales 4, Ops 2 (40%, 40%, 20%).

Each department's total is its own cost plus its share of the other's total. IT's total is 1,000 plus 40% of HR's total (450), so 1,450. HR's total is 400 plus 50% of IT's total (725), so 1,125.

The six gross lines are:

| from → to | amount | own | pass |
|---|---|---|---|
| IT → HR | 725 | 500 | 225 |
| IT → Sales | 435 | 300 | 135 |
| IT → Ops | 290 | 200 | 90 |
| HR → IT | 450 | 160 | 290 |
| HR → Sales | 450 | 160 | 290 |
| HR → Ops | 225 | 80 | 145 |

Each line is split into `own` (the sender's own cost) and `pass` (cost it received and passes on). The `own` column adds to 1,400, the cost the two departments started with. In **Declared Allocation Account** mode, only `own` cost is relieved on the pool account.

The lines include IT and HR charging each other. Each service department still ends at zero, because what it receives it passes on.

| department | before | after |
|---|---|---|
| IT | 1,000 | 0 |
| HR | 400 | 0 |
| Sales | 0 | 885 |
| Ops | 0 | 515 |
| Total | 1,400 | 1,400 |

Sales receives 435 from IT and 450 from HR, so 885. Ops receives 290 from IT and 225 from HR, so 515.

## Approval and the period

A run covers one rule set, scenario and period. **Compute Weights** works only in Draft. Approving the run checks that:

- the weights were computed for this scenario and period;
- the rule set, its rates and the driver values (statistics, fixed weights, or the trial balance an Account Set driver reads) have not changed since;
- no other approved run already relieves the same sender.

A closed period blocks approving or cancelling a run, and cancelling a statistic, only for actual scenarios: budget and forecast allocation stay open. A statistic that an approved run uses cannot be cancelled. Cancel the run first.
