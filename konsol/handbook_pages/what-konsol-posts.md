---
title: What konsol posts, what you post
audience: Everyone
section: Concepts
order: 130
---
Some consolidation entries konsol computes from your trial balances and declarations. Others konsol does not compute. You post those yourself as a **Consolidation Journal**. This page lists both, so you know what to expect in the consolidation worksheet.

## Computed by konsol

Each entry below lands in its own layer of the consolidation. The layer name is the `adjustment_type` the warehouse writes. The column is the one in the consolidation waterfall.

| Entry | Layer | Waterfall column |
|---|---|---|
| Entity trial balance, translated | `entity` | Entity |
| Intercompany eliminations, in full (see Intercompany elimination) | `ic_elimination` | IC elimination |
| Currency translation adjustment (CTA) | `cta` | CTA |
| Consolidation Journals you post (topside and reclassification), and their auto-reversal | `topside`, `reclassification`, `auto_reversal` | Topside |
| Equity method: share of an associate's profit | `equity_method` | Equity method |
| Acquisition journal, with goodwill, from a submitted Business Combination | `acquisition` | Acquisition and disposal |
| Goodwill amortisation, only when the group declares the Amortise policy | `goodwill_amortisation` | Acquisition and disposal |
| Disposal journal, from a submitted Business Disposal: a full disposal, or a loss of control that keeps a stake (see A sale that keeps a stake) | `disposal` | Acquisition and disposal |
| Ownership exit: an Ownership Period that ends with no Business Disposal removes the entity's carried balances, with the net to the group's Exit Gain/Loss Account | `ownership_exit` | Acquisition and disposal |
| NCI attribution: the minority's share of profit and CTA of a subsidiary | `nci_attribution` | NCI attribution |
| Year-end journal close: each fiscal year's P&L of the journal layers moved into retained earnings, in the Closing period | `journal_close` | Journal close |

An approved Consolidation Journal that names a reversal period gets one `auto_reversal` row in that period, with debit and credit swapped.

Goodwill amortisation posts nothing when the policy is Impairment only.

The budget has the same layer. When the root's Budget Exit Treatment is Follow ownership, the consolidated budget gets an **Ownership exit** layer. An entity that leaves the group inside a budget year is derecognised in its exit period. The layer reverses the entity's budgeted balance-sheet balances, its unbalanced plug, its CTA and its NCI. The offset goes to the Exit Gain/Loss Account, or to the Disposal Gain/Loss Account when a Business Disposal ended the link. See Budget vs actual.

A Business Disposal that keeps a stake also exits the entity from the budget, at book value with no proceeds. The stake kept is posted on the root's Retained Interest Account, at its fair value converted at the Closing rate of the Cycle's Rate Set. The Disposal Gain/Loss Account takes the rest. If the root has no Retained Interest Account, or the Rate Set has no Closing rate for the stake's currency, the exit posts nothing in that Cycle and a check names it. When an equity-method stake is later ended inside the same Cycle, the budget reverses the stake to the Exit Gain/Loss Account.

The consolidated budget also has an **Equity method** layer, like the actuals. For each associate held at equity in a period, it posts the group's share of the net profit in the associate's own budget rows, converted at the Average rate of the Cycle's Rate Set. Each budget layer (base, challenge, management, board) takes its share from its own rows. The share goes to the investment and to the share of profit. When the root's Budget Exit Treatment is Follow ownership, an exit of the associate reverses the investment built up in that year: to the Exit Gain/Loss Account, or to the Disposal Gain/Loss Account when a Business Disposal ended the link. A check names an associate's exit when the treatment or the account it needs is blank. An exit or a stake kept part-way through a period is not pro-rated: the associate keeps its share for the whole period of its exit, and a stake kept from mid-period starts in the next period. There is no opening carrying amount and no dividend from the associate ([konsolidat#441](https://github.com/grynn-in/konsolidat/issues/441)). If the Rate Set has no Average rate for the associate's currency, the build stops and names it. An associate with no budget rows in an approved Cycle posts nothing, and a warning names it. These choices were made under the standing rule on 8 Dec 2026, not by the product owner (konsol#660 B2).

## A sale that keeps a stake

A Business Disposal records a loss of control. The group may keep part of the entity. Enter that part as **Retained Interest %**, with its method, its fair value on the disposal date and the currency of that value. Share Sold plus Retained Interest % must equal the group's holding on the disposal date.

When the disposal is approved, konsol does two things:

- It ends the disposer's Ownership Period on the disposal date, as for a full disposal.
- It starts a new Ownership Period for the same owner and entity on the next day. The new period holds the retained %, with the method you declared: **equity** for an associate or joint venture, **none** for a stake held as an investment. It is open-ended, unless the old period already had a later end date; then it ends on that date. The disposal's **Retained Ownership Period** field names it.

Cancelling the disposal cancels the new period first, then reopens the old one. The cancel is refused if a later period of the same owner and entity exists, other than the one the disposal created, or if a period the new one covers is closed.

The disposal journal carries the kept stake at its fair value, translated at the disposal period's Closing rate, on the root's **Retained Interest Account**. That journal needs the matching warehouse version. On a warehouse without it, the build refuses the disposal by name and posts nothing for it.

The journal close covers every layer except `entity` (each entity's own year-end close) and `ic_elimination` (which reverses its own P&L legs). It posts only when the chart flags exactly one retained-earnings account.

## Posted by you

konsol does not compute these. If one applies to your group, post it as a Consolidation Journal.

| Entry | Gap |
|---|---|
| Opening consolidation for subsidiaries held before go-live | No automatic opening. Post the opening balances yourself. |
| Goodwill impairment | [konsolidat#382](https://github.com/grynn-in/konsolidat/issues/382). No field, test or journal. |
| Deferred tax on consolidation adjustments | [konsolidat#383](https://github.com/grynn-in/konsolidat/issues/383). Not computed on fair-value adjustments or on unrealised profit eliminations. |
| Step acquisition remeasurement of the previously held interest | [konsolidat#384](https://github.com/grynn-in/konsolidat/issues/384). Not remeasured at the date control is gained. |
| Intragroup dividends | [konsolidat#385](https://github.com/grynn-in/konsolidat/issues/385). Not eliminated, so group profit includes dividends from subsidiaries. |
| Associate dividends, share of OCI and unrealised profit | [konsolidat#386](https://github.com/grynn-in/konsolidat/issues/386). The equity method posts the share of profit only. |
| A partial sale that keeps control | Not built. A Business Disposal records only a loss of control. |

## Related gaps

These are open and have no fix scheduled here.

- [konsolidat#318](https://github.com/grynn-in/konsolidat/issues/318): an ownership step on a controlled subsidiary does not rebalance NCI.
- [konsolidat#311](https://github.com/grynn-in/konsolidat/issues/311): NCI attribution does not cover the minority's share of equity movements or of prorated pre-acquisition profit.
- [konsolidat#348](https://github.com/grynn-in/konsolidat/issues/348): a Business Combination for an entity the group already held (a step acquisition) is not pro-rated.
- [konsolidat#387](https://github.com/grynn-in/konsolidat/issues/387): to verify whether goodwill and fair-value adjustments of a foreign subsidiary are retranslated at the closing rate.
