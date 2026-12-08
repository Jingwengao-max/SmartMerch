# Known Issues

## Cross-run decoration motif repetition

- Observed: crystal/glass-like decorations appear repeatedly across separate poster-generation runs.
- Scope: this is repetition across jobs, not duplicate decoration assignments within one poster.
- Do not solve with same-poster semantic deduplication.
- Planned later work: analyze long-term motif frequency and condition the planner on recent-plan history.
- Status: recorded only; intentionally deferred while fixing generation failures.
