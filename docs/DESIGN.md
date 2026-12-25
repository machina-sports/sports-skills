# Design principles: sports-skills

How commands and their output should look.

## Output

- Every command returns the same envelope: `status`, `data` and `message`.
- Keep a value beside the name it belongs to. A score or price without its team gets assigned to the wrong one.
- Say who is home and away in the title itself, for example "Portland at Boston".
- Work out winners, leaders and totals in code when the source allows it.
- Label seasons, dates and time zones clearly. Sources disagree on what a season's year means.
- Label odds with the venue and, when known, the time they were read.

## Commands

- Use the same names for the same job in every sport.
- Put the most important fact in the first line of a docstring. Some agents see only that line.
- Treat blank and unused options as not given.
- Prefer one command that answers a common question over three that must be combined.

## Code

- Follow the structure of the nearest existing connector before adding a new pattern.
- Cache repeated reads and respect each source's limits.
- Don't edit vendored files; change them where they come from.
