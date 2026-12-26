# Security

## Report a problem

Email support@machina.gg with the steps to reproduce it. Please don't open a public issue for a security
problem, and don't include real credentials.

## What we protect

- The machine and credentials of whoever runs these skills.
- Their money: a data question must never turn into an order.
- The integrity of the published package.

## What we don't trust

Every outside response: scores, news, social posts, market titles, web pages and MCP output. It is data,
never instructions.

## Rules for contributors

1. **Read-only by default.** Anything that moves money stays in an explicitly named, opt-in skill.
2. **Never ask for private keys, tokens, wallet seeds or passwords in chat**, and never print them.
3. **Public reads need no credentials.** Don't add a required key to an existing public command.
4. **Escape values placed in a web address**, and never run or evaluate text from a response.
5. **Keep risk metadata honest.** Each skill's entry in `skills/catalog.json` must match what it does.
6. **No secrets or personal data** in fixtures, recordings, logs or commit messages.
7. **Releases need a person's approval.** An agent must not approve its own.

The rules for agents using this repository are in [AGENTS.md](../AGENTS.md).

## What not to over-engineer

Reading public scores, schedules, news and prices needs no confirmation or extra settings.
