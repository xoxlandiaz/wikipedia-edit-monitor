# Bot edits

Bots are stored but left out of the live ranking, of Q2 and Q3; Q1 uses human editor-days. The approved plan reports
them separately: this page is that profile. It is descriptive only (no model, no test), each wiki apart, over the 27
complete days (23 Oct - 18 Nov 2026), and was written on 2026-11-26 after Q1-Q3, so it informed no choice. A bot edit
has the event's bot flag or comes from an account in the bot group, the rule of Q1, Q3 and the exploration; Q2 and the
live ranking use a time-aware form of it (below). The tables below are equal to the generated `data/analysis/bots.md`
(`python -m analysis.bots`) from its first wiki heading on; the figure is `docs/figures/bots.png`.

![Bot and human edits by UTC hour on the median day, with the summed bot profile; share of bot edits per bot account](figures/bots.png)

## What the profile shows

* **Much of the work, few accounts.** Bots made 30.9 % of all article edits on English (1,039,497 edits by 59
  accounts) and 41.5 % on Russian (157,201 by 28). One account made 46.9 % of the English and 67.0 % of the Russian
  bot edits; two accounts on English and one on Russian made half of them. Their daily volume varies far more than the
  human one (English 13,540 to 78,345 bot edits a day, Russian 1,481 to 26,519; `docs/exploration.md`, Q-E1).
* **Different edits.** Bot edits are mostly marked as minor (65.2 % and 75.4 %, against 18.1 % and 15.7 % of human
  edits), almost always have a summary, rarely create a page (0.13 % on both, against 1.80 % and 4.73 %), and among
  edits of existing pages they remove text less often (19.1 % and 14.7 %, against 29.3 % and 26.9 %).
* **Almost never tagged.** Among bot edits with a definite outcome, the revert tag was observed at the first successful
  check between 48 and 54 hours for 0.23 % (English) and 0.27 % (Russian), against 6.04 % and 3.07 % of human edits.
  Their unknown share is not higher than the human one (0.32 % and 0.21 %). As everywhere, a tag not observed does not
  mean the edit was never reverted; on Russian the tagged share is a lower bound.
* **Bot-group accounts without the flag.** 6 English and 7 Russian accounts of the bot group made edits without the
  event's bot flag (7,660 and 4,917 edits); only 2 and 3 of them also made flagged edits. The tag was observed on
  6.02 % and 3.92 % of these edits: about as often as on English human edits and somewhat more often than on Russian
  ones (3.07 %), and far more often than on flagged bot edits. Most of it is one account on each wiki (370 of the 458
  and 175 of the 191 tagged edits). The data do not show whether the bot or a person made them. They count as bot
  edits here, in Q1 and in Q3; in Q2 and the live ranking an edit counts as a bot edit only once the account check that
  recorded the group was made before its receipt (`analysis/features.py`, `known_bot`). A few flagged edits came from
  accounts outside the bot group (29 and 156 edits).
* **Hours.** On a typical (median) day English bots edit most between 00 and 06 h UTC (4.9-5.9 % of their edits per
  hour), with a second rise at 21 h (5.1 %), and least around 13 h (2.2 %); human editing is lowest in the morning
  (07 h) and highest in the afternoon and evening (16-21 h). On a typical Russian day bot edits are spread almost
  evenly (3.3-4.7 % per hour), with more at 00 h (8.7 %) and 22 h (6.6 %). Summed over all days the Russian profile
  shows tall peaks at 00, 04, 12, 14 and 23 h, but these are a few one-off mass runs between 23 and 29 October: 43-74 %
  of each peak hour's edits come from a single day (the 14 h peak from two days, 25 and 29 October, 71 %), against at
  most 14.3 % for any English bot hour. The burst marker and the window features of the live ranking count only edits
  without the bot flag, so flagged runs like these do not enter them.
* **Late receipts.** 1.80 % of the English bot edits arrived more than 10 minutes after the edit, nearly the same as
  human edits (1.81 %); on Russian 0.68 % against 1.76 %.

## Limits

The bot group is taken from the account check of the collector, done once per account, so a group change during the
period is not seen. Edits of accounts without a group result (lookup failed, user not found or unresolved at shutdown:
1,018 English and 7 Russian edits, none with the bot flag) count as human, as in the rest of the analysis. A few accounts make most bot edits, so the
shares mostly describe those accounts. Account names are pseudonymised and no bot is named here. Nothing in this
profile was used to fit, choose or evaluate a model.

## enwiki

### Marking and characteristics (Q-E10)

Tagged: tag observed at the first successful check between 48 and 54 hours, among edits with a definite outcome. Removals: among edits of existing pages. Late: received more than 10 minutes after the edit.

| marking | edits | share of all edits | accounts | tagged | unknown | minor | no summary | new pages | removals | late |
|---|---|---|---|---|---|---|---|---|---|---|
| flag and group | 1,031,808 | 30.7 % | 49 | 0.19 % | 0.32 % | 65.1 % | 0.0 % | 0.13 % | 18.8 % | 1.80 % |
| flag only | 29 | 0.0 % | 6 | 6.90 % | 0.00 % | 100.0 % | 0.0 % | 0.00 % | 48.3 % | 3.45 % |
| group only | 7,660 | 0.2 % | 6 | 6.02 % | 0.60 % | 69.8 % | 0.0 % | 0.00 % | 59.2 % | 1.12 % |
| human | 2,323,301 | 69.1 % | 205,757 | 6.04 % | 0.45 % | 18.1 % | 15.8 % | 1.80 % | 29.3 % | 1.81 % |
| all bots | 1,039,497 | 30.9 % | 59 | 0.23 % | 0.32 % | 65.2 % | 0.0 % | 0.13 % | 19.1 % | 1.80 % |

### Accounts (Q-E11)

| bot accounts | median edits | most active account | five most active | accounts making half | edits with the bot flag | Gini |
|---|---|---|---|---|---|---|
| 59 | 195 | 46.9 % | 88.0 % | 2 | 99.3 % | 0.92 |

| accounts with edits without the flag | of them also with flagged edits | edits without the flag | of them tagged | the account with most such edits: edits, tagged |
|---|---|---|---|---|
| 6 | 2 | 7,660 | 458 | 5,348, 370 |

### Hours (Q-E12)

Median day: the median over the days of each UTC hour, as a share of the sum of those medians. Summed: all days together, where a single large run can dominate an hour.

| | busiest hour, median day | quietest hour, median day | busiest hour, summed | its share from its largest day |
|---|---|---|---|---|
| bots | 06 h, 5.9 % | 13 h, 2.2 % | 02 h, 5.8 % | 7.8 % |
| humans | 16 h, 5.3 % | 07 h, 2.8 % | 19 h, 5.2 % | 4.2 % |

## ruwiki

### Marking and characteristics (Q-E10)

Tagged: tag observed at the first successful check between 48 and 54 hours, among edits with a definite outcome. Removals: among edits of existing pages. Late: received more than 10 minutes after the edit.

| marking | edits | share of all edits | accounts | tagged | unknown | minor | no summary | new pages | removals | late |
|---|---|---|---|---|---|---|---|---|---|---|
| flag and group | 152,128 | 40.2 % | 22 | 0.15 % | 0.18 % | 75.3 % | 0.1 % | 0.09 % | 13.2 % | 0.64 % |
| flag only | 156 | 0.0 % | 2 | 0.64 % | 0.00 % | 0.0 % | 0.0 % | 39.74 % | 80.9 % | 0.00 % |
| group only | 4,917 | 1.3 % | 7 | 3.92 % | 1.02 % | 80.2 % | 0.9 % | 0.00 % | 59.4 % | 1.73 % |
| human | 221,656 | 58.5 % | 14,571 | 3.07 % | 1.52 % | 15.7 % | 22.5 % | 4.73 % | 26.9 % | 1.76 % |
| all bots | 157,201 | 41.5 % | 28 | 0.27 % | 0.21 % | 75.4 % | 0.1 % | 0.13 % | 14.7 % | 0.68 % |

### Accounts (Q-E11)

| bot accounts | median edits | most active account | five most active | accounts making half | edits with the bot flag | Gini |
|---|---|---|---|---|---|---|
| 28 | 68.5 | 67.0 % | 95.7 % | 1 | 96.9 % | 0.91 |

| accounts with edits without the flag | of them also with flagged edits | edits without the flag | of them tagged | the account with most such edits: edits, tagged |
|---|---|---|---|---|
| 7 | 3 | 4,917 | 191 | 3,765, 175 |

### Hours (Q-E12)

Median day: the median over the days of each UTC hour, as a share of the sum of those medians. Summed: all days together, where a single large run can dominate an hour.

| | busiest hour, median day | quietest hour, median day | busiest hour, summed | its share from its largest day |
|---|---|---|---|---|
| bots | 00 h, 8.7 % | 03 h, 3.3 % | 00 h, 14.1 % | 72.1 % |
| humans | 11 h, 5.9 % | 02 h, 1.4 % | 11 h, 5.8 % | 5.2 % |
