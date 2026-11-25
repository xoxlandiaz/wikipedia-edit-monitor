# Collected data snapshot

The complete database collected by this project's own collector (`wikimon/`), compressed and split into parts
because GitHub refuses files over 100 MB. Committed once and never replaced.

```
python3 snapshot/restore.py                    # Python 3.11+, standard library, about 20 s, 1.9 GB
export WIKIMON_DB=data/snapshot/wikimon.sqlite
```

The script checks every part and the restored file against `SHA256SUMS`. The result is byte-identical to the
database used for the analysis (SHA256 `822e5eee...f6497d1`, checked again by the analysis before use). Treat it as
read-only: do not run `wikimon run`, `drain` or `init` on it. To collect new records, use a new database
(`wikimon/README.md`); the pseudonymisation key is created on first use and is not needed for the analysis.

- Content: 3,854,522 English and Russian Wikipedia article edits, 22 Oct 2026 08:57 UTC to 19 Nov 2026 08:41 UTC,
  with revert-tag outcomes, page titles, pseudonymous editors, collection sessions, stream connections, gaps and
  quarantined events. These tables are also the collection log and provenance record.
- Privacy: user names and IP addresses are replaced by a keyed hash (HMAC-SHA256) before storage; the key is not
  in the repository. No article text or edit summaries are stored. The data are pseudonymised, not anonymous: page
  and time are public and can be joined with Wikipedia's history. Shared with the assessor for marking only.
- Source: Wikimedia EventStreams and the MediaWiki API; terms are cited in `docs/wikipedia_scope_revision_2.md` (section 12).
- Compression: `xz -8`, then `split -b 90m`. Tests: `python3 -m pytest snapshot`.
