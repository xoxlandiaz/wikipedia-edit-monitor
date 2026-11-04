# Scope approval from Sanjar Bekov (verbatim)

Received: 2026-10-20 (forwarded by Aki in the project at 16:04 UTC). Text copied verbatim below.

---

Dear Akmal,
Thank you for the detailed revision.
Decision: Approved.
I approve Wikipedia Edit Behaviour Monitor, covering automated collection from Wikimedia EventStreams and the MediaWiki API, separate English and Russian analyses, SQLite storage and the proposed application. Your clustering and anomaly-detection comparisons are accepted as the equivalent comparative-analysis route for this project.
The revised plan provides a credible route to LO1, LO2 and LO5. The following clarifications form part of the approved methodology:

1. Describe the outcome consistently. Your label is “tag observed at the first successful check between 48 and 54 hours,” rather than an exact 48-hour outcome. Record the actual observation age and retain the distinction between `tag_not_observed` and `unknown`. Absence of the tag does not establish that an edit was never reverted, given the documented tagging conditions and delays.
2. Freeze the model before testing. All validation labels used to select settings must be available before the test period begins. A two-day gap is only 48 hours, so allow the full 54-hour window where necessary. Earlier edits’ labels may legitimately inform later predictions when already available; the restriction concerns information unavailable at prediction time. Record model availability as well as feature and label timestamps.
3. Keep ranking independent of label availability. Determine the review budget and top-ranked edits from eligible scored edits before inspecting their outcomes. Do not remove unknown-label edits and replace them with lower-ranked labelled edits. Report label coverage within the selected rankings and show how unknown outcomes affect precision. Describe daily top-k results as retrospective evaluation of the stored receipt-time scores.
4. Keep statistical conclusions proportionate. Define editor-level summaries precisely and distinguish their findings from edit-level GEE results. Removing the busiest pages is a sensitivity check, not complete control for page dependence. Four held-out days provide a limited temporal evaluation, so acknowledge that limitation when interpreting bootstrap intervals and operational usefulness.
5. Document the implementation choices. Specify the threshold baseline’s rule, clustering features, Ward and LOF fitting-sample sizes, bootstrap settings and resource limits. Preserve the pilot measurement code and dates as feasibility evidence. Retain at least five useful database queries, three robustness investigations and eight meaningful automated tests, including the future-information check.

You may begin assessed collection under this approved scope. Keep the feasibility pilot separate from the assessed dataset, and ensure any stream recovery includes only events within the approved collection period.
Kind regards,
Sanjar Bekov
