# Product principles: sports-skills

Guidance for people and agents contributing to this repository.

## What this is

A Python package, command line tool and set of agent skills for sports data. The main reader of its output
is an AI agent, so the output has to be hard to misread.

## Principles

1. **The answer belongs in the data.** If agents keep getting a question wrong, add the missing field
   instead of a longer explanation.
2. **No account needed for public reads.** `pip install` and the first command should just work.
3. **Never invent a feed.** Support a league or field only after checking that the source really has it.
4. **Fail with a useful message.** Return the standard error envelope and say what to try next.
5. **Missing is not zero.** Keep "not available", "not played yet" and "0" apart.
6. **Read-only by default.** Trading is a separate, opt-in skill.
7. **Small and dependable beats broad.** A few accurate commands are worth more than many partial ones.

## How to judge a change

- Test with real responses from the source, including postponed, live and neutral-site games.
- Check the installed package as well as the checkout.
- Keep existing fields stable. Agents and apps depend on their names and meaning.
