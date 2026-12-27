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

- [0001](0001-sky-library-astral.md) Use astral for sun and moon calculations
- [0002](0002-scheduling-long-running-loop.md) Run ticks from a long-running loop
- [0003](0003-multi-user-local-engine.md) Many users and locations, with an engine that runs locally
- [0004](0004-weather-sources.md) Use every free weather source that adds detail
