# Wikipedia Edit Behaviour Monitor — ответ Бекову (ревизия 2)

## Для Aki: что изменилось и что проверить перед отправкой

Бекову ответ «Revisions required» по шести пунктам. Ниже готовое письмо на английском: сначала ответ по каждому пункту, потом полный пересмотренный scope. Ничего не отправлено, отправляешь сам.

Главные решения, которые я принял за тебя (можно поменять):

- **Английская вики вернулась, собирается полностью, без выборки.** Это отдельный страт: свои модели, пороги и результаты, с русской не смешивается. Ward и LOF на английской обучаются на фиксированной случайной подвыборке обучающих наблюдений (seed записан); собираются, назначаются и оцениваются все наблюдения. Стейкхолдер теперь патрульный русской или английской вики.
- **Узбекскую вики убрал (по твоему решению 14.10).** В письме одно предложение с причиной: ~600–800 правок в день и ~35 тегированных правок за 20 дней, этого мало для вопросов про откаты. Остаются en и ru, обе собираются полностью.
- **Коллектор работает 24/7 на твоём ПК** (решение 14.10; около 1,3 события в секунду по английской, ~2 300 запросов проверки меток в день). После простоя он продолжает с сохранённого Last-Event-ID, короткие провалы добираются из потока.
- **Живая оценка и ретроспективный анализ разделены.** Живая оценка правки использует только то, что известно в момент получения правки. Кластеризация правщиков за день — отдельный ретроспективный анализ.
- **Метка откатов ставится один раз, через 48 часов (окно 48–54 ч).** Неудачные проверки получают статус `unknown`, метки потом не обновляются.
- **Суждения модератора лежат в отдельной таблице** и не смешиваются с метками из API.

Что надо проверить или сделать самому:

- [x] **Объёмы измерены пробным запуском (14.10).** Главное следствие: на узбекской вики около 700 правок в день и ~0,25 % откатов, то есть примерно 35 откатов за 20 дней. Поэтому узбекская вики из проекта убрана, а английская и русская — полные страты для Q1–Q3. Это решение по умолчанию, Aki подтверждает его в треде про подготовку к отправке.
- [ ] **Лицензия.** В прошлой версии я написал «CC0» для потока правок, не проверив источник. Бекову нужны ссылки на условия именно этого источника. Открой страницы из раздела 12 и убедись, что формулировки там совпадают с письмом. Я убрал утверждение про CC0 и написал только то, что могу подтвердить (текст статей не хранится).
- [x] **Временные аккаунты.** Включены на всех трёх вики, IP больше не показываются (в пробе 0 %). Категория определяется по шаблону имени из данных сайта; категория IP остаётся для полноты и будет почти пустой.
- [ ] Открыть https://stream.wikimedia.org/v2/stream/recentchange и убедиться, что идут события (если ещё не делал).

---

## Письмо (English, готово к отправке после проверки выше)

**To:** Sanjar Bekov (Module Leader)\
**Subject:** Re: UDE5014CM CW2 – revised scope for "Wikipedia Edit Behaviour Monitor" (response to revisions required)

Dear Mr Bekov,

Thank you for the detailed review. I have kept the title **Wikipedia Edit Behaviour Monitor** and revised the scope to address each point. The table summarises the changes; sections 1–14 below give the full revised scope so that you can record a final decision.

### Summary of responses

| # | Your point | Change made | Section |
| --- | --- | --- | --- |
| 1 | Live prioritisation | Each edit is scored once, at receipt time, using only information stored before that moment. Same-day editor summaries are never used for live scoring. Editor-day clustering is defined as a separate retrospective analysis. precision@k is defined per wiki and per day. | 3 |
| 2 | 48-hour label | Wiki, revision ID and page ID are stored separately from the stream resume identifier. One observation window (48–54 h), bounded retries, a frozen label and an explicit `unknown` state. | 4 |
| 3 | Comparative evaluation | Chronological train / validation / test split; settings chosen on validation only; comparable measure for "beats"; Ward assigned by nearest centroid; LOF in novelty mode; bootstrap ARI on a fixed reference set. | 5 |
| 4 | Statistical methods | Tests matched to variable types; editor-clustered inference; page-level sensitivity analysis; circular treatment of time of day; Holm used only for multiplicity. | 6 |
| 5 | English sampling | No sampling. English and Russian Wikipedia are collected in full. English is analysed as a separate stratum, never pooled with the others; where Ward or LOF cannot be fitted on all English observations, they are fitted on a fixed random training subsample, while all observations are still collected and evaluated. Per-wiki volumes were measured in a pilot, with minimum thresholds and roles set by those volumes (both full strata for Q1–Q3). Uzbek Wikipedia, mentioned in your review, is removed because the pilot showed too few tagged edits for revert-based questions. | 2, 7 |
| 6 | Editor categories | Permanent account, temporary account, IP-based and unknown; bot status is a separate flag. | 8 |
| – | Visualisations, patroller judgements, reproducibility, reuse terms | Six planned visualisations; separate judgement table; analysis reproducible from the pseudonymised snapshot without the hashing key; source-specific terms cited. | 9–12 |

### 1. Problem, stakeholder and title
Wikipedia patrollers must decide which of thousands of daily edits to review first. The principal stakeholder is a patroller on Russian or English Wikipedia; the two wikis are analysed as separate strata. The system produces a risk-ranked list of recent edits, an overview of editor behaviour types, burst alerts and measured evidence of how well each signal predicts reverts. Title unchanged: **Wikipedia Edit Behaviour Monitor**.

### 2. Scope of collection
Article-namespace edits (namespace 0) on **English and Russian Wikipedia, complete streams, no edit sampling**. English Wikipedia is retained and collected in full, so editor activity and burst patterns are observed completely. A pilot over recent-changes metadata measured about 115,000 article edits per day; batched label checks (50 revision IDs per request) need about 2,300 serial API requests per day, within API etiquette. English is analysed as a **separate stratum** with its own models, thresholds and results; it is never pooled with Russian. Where an algorithm cannot be fitted on all English observations (Ward clustering and LOF scale poorly with the number of observations), it is fitted on a fixed random subsample of **training** observations, drawn once with a recorded seed. All observations are still collected, assigned and evaluated; the subsampling affects model fitting only, not what is observed. Primary source: Wikimedia EventStreams `recentchange`; the stream closes connections after about 15 minutes, so the collector reconnects from the last stored event ID (the service also allows replay of several days). The collector runs continuously on my own Windows PC; every session and gap is logged, and after downtime it resumes from the stored last event ID. Because EventStreams keeps several days of history, short outages are backfilled from the stream rather than lost, and any gap that cannot be backfilled is measured and reported. Labels: MediaWiki Action API. **Roles of the wikis:** English and Russian Wikipedia are full strata for all three questions (Q1–Q3), because both have enough tagged edits. **Uzbek Wikipedia is not part of the study:** the pilot measured about 600–800 article edits per day and about 0.25 % tagged edits (about 35 in 20 days), too few to support the revert-based questions, so it was removed rather than reported with unsupported results. **Bots:** bot edits are stored but excluded from the live ranking and from the Q2 and Q3 tests; they are profiled and reported separately, and Q1 clustering uses human editor-days.

### 3. Live prioritisation (point 1)
**When an edit is scored.** Once, at receipt time *t_r* (when my collector receives the event). The score is stored with `scored_at = t_r` and never recomputed.

**Information available at *t_r*:**

- edit-level features of the event itself: signed and relative size change, new-page flag, minor flag, empty edit summary flag, hour of day, editor category;
- the editor's earlier activity from my own database, strictly before *t_r*: number of edits in the previous 24 hours and 7 days, number of distinct pages, and the share of reverts among that editor's earlier edits **whose 48-hour label had already been recorded by *t_r***;
- the editor's cluster, taken from the latest **completed** previous day (editors without history receive a "no history" value);
- wiki context from the **four most recently closed** 15-minute windows (edit counts and their deviation from the wiki's recent norm).

**Not used live:** the current day's editor summary, the current open window, any label recorded after *t_r*, and the label of the edit itself.

**From scores to rankings.** The live model (Isolation Forest, and Local Outlier Factor in novelty mode) produces one anomaly score **per edit**. Editor-day clusters and window scores do not produce rankings directly; they enter only as the lagged context features listed above. Window-level scores additionally drive burst alerts on the dashboard.

**Replay evaluation.** The pipeline replays stored events in receipt order, rebuilding every feature through an `as_of(t_r)` function that only reads rows with `received_ts < t_r` and labels with `checked_at < t_r`. An automated test fails if any feature changes when future rows are added to the database.

**Ranking metric.** Edits of each wiki and each test day are ranked by their live scores. Primary metric, **English and Russian Wikipedia, each separately: precision@k per day**, with k = min(100, ⌈5 % of that day's labelled non-bot edits⌉), averaged over the test days with a day-block bootstrap confidence interval; PR-AUC pooled over the test period is secondary.

**Retrospective analysis (separate).** Q1 below clusters completed editor-days. It is explicitly a retrospective typology and is not used to score edits on the day they occur, except through the lagged cluster feature above.

### 4. The 48-hour label (point 2)
- **Identifiers.** Each edit stores `event_id` (stream event identifier), `wiki`, `rev_id` (new revision ID), `old_rev_id`, `page_id` and `event_ts`. The stream resume position is stored separately, in `collection_sessions`, and is never used for lookups.
- **Observation window.** One check per edit, scheduled **48 h after `event_ts`**, accepted if it completes **no later than 54 h** after `event_ts` (permitted delay: 6 h). Requests are batched by wiki and revision ID.
- **Outcome states.** `tag_observed` (the `mw-reverted` tag is present at check time), `tag_not_observed`, or `unknown`.
- **Failures.** A failed request is retried up to three times with back-off inside the 54 h limit. If the check still fails, or the revision or page is unavailable (deleted, suppressed, or not found), the state is `unknown` and the reason code is stored. Late checks are never made.
- **Frozen label.** Labels are not updated afterwards, so the outcome is always "observed at 48 h" and not a variable follow-up period. `checked_at` is stored.
- **Interpretation.** The label means "tag observed / not observed at about 48 h", not "vandalism". Because Wikimedia documents delays and conditions affecting `mw-reverted`, some true reverts will appear as `tag_not_observed`; this is stated as a limitation. In particular, according to MediaWiki's documentation of reverts (https://www.mediawiki.org/wiki/Manual:Reverts), `mw-reverted` is added by a deferred job and only when the revert is auto-approved; otherwise it is added when the revert is patrolled or reviewed, and unpatrolled reverts never receive it. Russian Wikipedia uses flagged revisions, so the observed tag share (about 1.5 % of edits in the pilot) is a **lower bound** of actual reverts, and this is stated wherever revert rates are reported. `unknown` cases are excluded from supervised metrics and reported by count and reason; a sensitivity analysis treats them as not observed.

### 5. Comparative evaluation (point 3)
**Chronological split.** Training: first 10 days. Validation: next 4 days. Test: last 4 days of the collection period, after a 2-day gap so that no test-period feature uses training-period labels. The final snapshot is cut 48–54 h after the last test day so that test labels are complete.

**Strata and fitting subsample.** Each wiki is a separate stratum: models are fitted, tuned and evaluated within a wiki, and results are never pooled across wikis. For English, Ward clustering and LOF are fitted on a random subsample of training observations (drawn once, seed recorded, size fixed before looking at validation or test labels); K-means, Gaussian mixture and Isolation Forest are fitted on all training data. Validation and test observations are always assigned and scored in full.

**Settings.** Number of clusters (3–8), Gaussian mixture covariance type, Isolation Forest and LOF parameters, and the baseline's thresholds are chosen **on the validation days only**. Cluster counts are chosen with silhouette and bootstrap stability, without using labels. Detector parameters are chosen by validation PR-AUC. The test days are used once.

**Unseen observations.** K-means and Gaussian mixture assign new observations with their fitted `predict`. scikit-learn's Ward clustering only clusters the observations it was fitted on, so Ward is fitted on the training editor-days and new editor-days are assigned to the **nearest Ward-cluster centroid** in the standardised feature space. LOF is fitted with **`novelty=True`** on training edits and scores later days with `score_samples`.

**What "beats the baseline" means.**

- *Clustering (Q1).* Both the rule-based baseline (editor category × bot flag) and each clustering are applied to the **same test editor-days**. Comparable measure: the share of variance in the edit-level reverted indicator explained by group membership (η²), with editor-clustered bootstrap confidence intervals. A method beats the baseline if the interval of the paired difference in η² excludes zero in its favour. Normalised mutual information is reported as a second measure.
- *Anomaly detection (Q2).* Paired difference in daily precision@k between each detector and the threshold baseline, with a day-block bootstrap interval.
- If a method does not beat its baseline, that is reported and analysed.

**Bootstrap ARI.** A fixed **reference set** of validation editor-days is defined once. Each bootstrap resample of the training data produces a fitted model; every model assigns clusters to the **same reference observations**; ARI is computed between the assignments of pairs of bootstrap models. Target: median ARI ≥ 0.7.

### 6. Statistical methods (point 4)
| Question | Variables | Method |
| --- | --- | --- |
| Edit size and other numeric features across groups | numeric, skewed | Mann–Whitney U / Kruskal–Wallis on **editor-level medians** (each editor counted once); effect sizes (rank-biserial, ε²) |
| Editor category, bot flag, empty summary, minor flag vs reverted | binary / categorical | Chi-square or Fisher's exact test on editor-level tables (editor counted once, "any tag observed" outcome); odds ratios from **logistic regression fitted by GEE clustered by editor** for edit-level estimates |
| Time of day vs reverted | circular | Logistic GEE with sine and cosine terms of the hour; Wald test for the pair; hourly revert rates with clustered confidence intervals |
| Group differences in proportions | proportions | Differences with editor-cluster bootstrap CIs |

**Dependence.** Activity is highly concentrated: in the pilot the top 1 % of English editors made about 47 % of edits. Repeated edits by the same editor and on the same page are not independent. Inference therefore uses editor-clustered standard errors and bootstrap intervals (resampling editors). As a page-level sensitivity analysis, all tests are repeated after removing the 1 % most-edited pages. **Holm correction** is applied within each family of tests per wiki; it addresses multiplicity only, not dependence. Results are associations, not causal effects.

### 7. Expected volumes per wiki (point 5)
**Measured in a pilot.** The numbers below come from 2–4 days of public recent-changes metadata (MediaWiki API, namespace 0, aggregates only, window ending three days before the run so that tags had settled). These rows are not project data and are not used in any analysis.

| | English Wikipedia | Russian Wikipedia |
| --- | --- | --- |
| Article edits per day (measured) | ≈ 114,000–118,000 | ≈ 14,000–17,500 |
| Share of edits by bots | ≈ 23–25 % | ≈ 40–50 % |
| Edit events over 20 days | ≈ 2.3 million | ≈ 280,000–350,000 |
| Editor-days over 20 days (all accounts) | ≈ 290,000–300,000 | ≈ 20,000–24,000 |
| 15-minute windows | 1,920 | 1,920 |
| Edits with revert tag observed (≈ 4.7 % / 1.3–1.7 %) | ≈ 105,000–110,000 | ≈ 3,700–5,800 |
| Label checks per day (50 IDs per request) | ≈ 2,300 requests | not limiting |

**What this means for the design.** English and Russian Wikipedia have enough tagged edits per day (about 5,000 and 190–290) for daily precision@k and for the tests. Uzbek Wikipedia, which your review mentioned, was measured in the same pilot at about 600–800 edits per day and about 35 tagged edits in 20 days, far below any inferential threshold, so it is excluded.

**Minimum thresholds (fixed).** By Checkpoint 3: at least 20 collection days; English: at least 1,000,000 validated events, at least 90 % of events with a definite label (not `unknown`) and at least 300 tagged edits per test day; Russian: at least 250,000 validated events, at least 3,000 tagged edits and at least 90 % of events with a definite label. A wiki below its thresholds is reported descriptively and its collection continues until Checkpoint 4.

### 8. Editor categories (point 6)
Editor category (mutually exclusive): **permanent account**, **temporary account**, **IP-based edit**, **unknown**. **Bot status is a separate boolean** from the event's bot flag and the account's groups, so a bot can be a permanent account without affecting the category. Temporary accounts are enabled on English and Russian Wikipedia; the site information reported by the MediaWiki API gives the temporary-account name pattern (names beginning with `~`), and because stream events carry no explicit temporary-account flag, the category is assigned from that pattern. Names that match neither the pattern nor an IP address form are treated as permanent accounts only after a check against the API's user information; anything that cannot be resolved is recorded as `unknown` and counted in the report instead of being treated as a conventional registered account. IP addresses are no longer shown publicly on these wikis: in the pilot **IP-based edits were 0 %** of all edits and temporary accounts about 10 % on English and 1.5–3.9 % on Russian, so the IP category is kept for completeness and is expected to stay empty. The rule-based baseline in Q1 uses these categories.

### 9. Analytical questions, database and visualisations
- **Q1 (retrospective, clustering; both wikis, human editors).** Which behaviour types exist among completed editor-days, and do they differ in revert share? K-means, Ward (nearest-centroid assignment) and Gaussian mixture versus the category × bot baseline, evaluated as in section 5.
- **Q2 (live, anomaly detection; English and Russian full strata).** Do live edit-level anomaly scores rank later-tagged edits above the threshold baseline? Isolation Forest and LOF (novelty mode), precision@k per day and PR-AUC, per wiki.
- **Q3 (association; English and Russian full strata).** Which edit characteristics differ between human edits with the tag observed and not observed? Methods in section 6, per wiki.
- **Database (SQLite).** `wikis`, `pages`, `editors` (pseudonymous ID, category, bot flag), `edits`, `edit_scores` (live score, `scored_at`, model version), `edit_labels` (state, reason, `checked_at`), `collection_sessions` (including stream resume position), `quarantine`, and **`patroller_judgements`**.
- **Patroller judgements** are stored in their own table (edit identifier, judgement, timestamp, session pseudonym). They are **never merged into `edit_labels`** and never used for training or primary evaluation; they serve only as an optional secondary check.
- **Planned visualisations (at least six).**
  1. Heatmap of feature means by cluster (behaviour profiles).
  2. Revert share by group with confidence intervals: baseline versus clusters.
  3. Precision-recall and precision@k curves: detectors versus baseline, per wiki.
  4. Anomaly timeline per wiki with flagged bursts.
  5. Revert rate by hour of day with clustered confidence intervals.
  6. Collection monitor: events per day, uptime gaps, and label status (observed / not observed / unknown) over time.
  7. Composition of editor categories by wiki (optional).

### 10. Measurable objectives
1. **Collection:** at least 20 collection days by Checkpoint 3 with at least 95 % uptime per day; every session and gap logged.
2. **Data:** the thresholds in section 7.
3. **Clustering:** beats the category baseline on η² (section 5) and median bootstrap ARI ≥ 0.7, or this is reported and analysed.
4. **Anomaly detection:** beats the threshold baseline on daily precision@k on the test days, or this is reported and analysed.
5. **Application:** risk-ranked edits, a validated patroller judgement form with stored result, a collection monitor; at least 8 automated tests including the no-future-information test.

### 11. Reproducibility without the private key (new)
The collector pseudonymises usernames and IP addresses with a keyed hash (HMAC-SHA256) **before storage**. The key is kept outside the repository. The repository contains a **pseudonymised snapshot** of the collected data (SQLite plus CSV export) in which identifiers are already hashed and no raw usernames, IP addresses or comment text appear. All analysis, modelling, tests and the dashboard run **on the snapshot**, so the assessor needs no key: `make reproduce` rebuilds features, models, tables and figures from the snapshot. Collector tests use a documented demonstration key that protects nothing. Residual risk: public edit metadata (page and time) can be joined with public Wikipedia history, so the snapshot is treated as pseudonymised, not anonymous; no individual is profiled or named in any output.

### 12. Source terms and reuse (licensing)
My statements rely on these source-specific terms, which I will cite in the report:

- Wikimedia EventStreams documentation (service description and usage conditions): https://wikitech.wikimedia.org/wiki/Event_Platform/EventStreams
- MediaWiki API etiquette (rate limits, serial requests): https://www.mediawiki.org/wiki/API:Etiquette
- Wikimedia Foundation User-Agent policy (descriptive User-Agent with contact details): https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy
- Wikimedia Foundation Terms of Use: https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use
- MediaWiki documentation of change tags, including `mw-reverted`: https://www.mediawiki.org/wiki/Manual:Tags
- MediaWiki documentation of reverts and when the `mw-reverted` tag is added: https://www.mediawiki.org/wiki/Manual:Reverts

The snapshot contains edit metadata only (identifiers, timestamps, sizes, flags and tags); **no article text or edit-summary text is stored or redistributed**. Wikimedia is credited as the source, and the data are collected and shared in line with the Wikimedia Foundation Terms of Use and the API and User-Agent policies cited above. The pseudonymised snapshot is shared with the assessor for marking only. One stream connection, serial rate-limited API requests and a descriptive User-Agent are used. No credentials are needed.

### 13. Ethics, security and limitations
Usernames and IP addresses are pseudonymised before storage; no individual is profiled, named or contacted. Reverts are an imperfect proxy for vandalism, the tag may be delayed, and collection gaps during downtime (the collector runs on a personal PC) are backfilled from the stream where possible and otherwise measured and reported.

### 14. LO evidence map (unchanged in substance)
| LO | Planned component / activity | Evidence produced | Where assessed |
| --- | --- | --- | --- |
| LO1 | Full lifecycle: objectives → live collection → labelling → preparation → modelling → evaluation → dashboard | Collector, session logs, pipeline, dashboard | CP1, CP4, Report §1, §4, §5, viva |
| LO2 | Relational design, validation, quarantine, pseudonymisation, label states, separate judgement table, views | Schema, tests, query outputs | CP1, CP2, CP4, Report §2, §4, §5, viva |
| LO5 | Clustering and anomaly detection against baselines, clustered inference, robustness checks | Analysis scripts, metrics, figures, tests | CP3, CP4, Report §3, §4, §5, viva |

Could you please record a decision on this revised scope? I will not change the collection design or evaluation plan without further written approval.

Kind regards,\
Akmal Bakhtiyarov\
Student ID: 50000110
