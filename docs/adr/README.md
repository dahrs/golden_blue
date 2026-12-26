# Architecture decision records

One short file per decision that took real investigation: a data source chosen, an approach rejected, a
threshold set from evidence. Name it `NNNN-short-title.md` with the next number, and never renumber or
delete one. When a decision changes, write a new ADR marked "supersedes NNNN", and mark the old one
"superseded by NNNN".

Template:

```markdown
# NNNN Title

- Status: proposed | accepted | superseded by NNNN
- Date: YYYY-MM-DD

## Context
What problem, what constraints (the Pi, rate limits, cost).

## Options
Each option considered, with measured numbers where there are any.

## Decision
What was chosen, and the deciding reason.

## Consequences
What this commits us to; what would make us revisit it.
```

## Index

None yet. `0001-weather-sources.md` is the first one planned (roadmap, Phase 1).
