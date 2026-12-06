# Decision record: the collector moved from the PC to a server

Written on 6 December 2026, after the event (issue #26). The facts below come from the assessed database (read-only),
the git history and the student's own account given on that day.

## What moved, and when

The running collector moved, together with its database and pseudonymisation key, from the student's Windows PC to a
small Linux server. The steps are in `deploy/MIGRATION.md`, added in PR #1.

`collection_sessions` has no host column, so the move is read from the session boundaries:

| Session | Started (UTC) | Ended (UTC) | End | Where |
|---|---|---|---|---|
| 3 | 27 Oct 11:15:58 | 4 Nov 11:34:21 | interrupted | PC: the last session before the move |
| 4 | 4 Nov 11:46:51 | 4 Nov 11:48:31 | interrupted | server: **first session**, a start check of 100 s |
| 5 | 4 Nov 11:48:36 | 6 Nov 11:39:53 | interrupted | server |
| 6 | 6 Nov 11:39:53 | 19 Nov 08:41:05 | interrupted | server, until the end of the collection |

These rows show the move:

- The gap between sessions 3 and 4 is recorded in `collection_gaps` as `collector_downtime` of 749.8 s (12.5 minutes),
  "replay from stored Last-Event-ID".
- PR #1 was opened at 11:55 UTC that day. It says that the deployment files used for the move existed only on the PC
  until then.

The collector resumed from the stored stream position and replayed the edits of those 12.5 minutes, so no edit was
lost by the move.

## Why

The student's reasons, given on 6 December 2026:

- **Reliability 24/7.** The collection needed a machine that runs day and night. On the PC the collector had stopped
  twice on 27 October (sessions 1 and 2 ended as `crash_or_killed`).
- **Network and power at home.** Outages of the home internet connection or power would have stopped the collection.
  Every hour of downtime also risks labels: an edit is labelled only between 48 and 54 hours after it was made.

## What stayed the same

- **Source.** Wikimedia EventStreams `recentchange` and the MediaWiki API.
- **Collector.** The `wikimon` package was unchanged by the move: PR #1 changed no collector code.
- **Data rules.** The same schema, labelling rule (48-54 h window, frozen labels), pseudonymisation key and database file.
- **Collection period.** It was not affected.

The approved plan says the collector "runs continuously on my own Windows PC" (`docs/wikipedia_scope_revision_2.md`,
section 2). Only that sentence no longer holds.

## Supervisor

The student told the Module Leader about the move orally. No written answer exists, so the repository holds no written
approval of the move, and none is claimed here. Whether the move was a material change was not decided in writing.

## Later effects

- **DNS outage.** On 6 November the server's DNS failed, and the label checks of 10,950 edits of 4 November were lost
  as `unknown` (issue #29, PR #2).
- **Live application.** Since 26 November the server also runs the live application (PR #21). It has its own
  database and no access to the assessed data.
- **Server details.** No server address, host name or account is recorded here. One address that had been committed
  in a guide was removed in PR #15 (issue #36).
