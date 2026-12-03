# Role: explorer

Open-ended survey of a **territory** (an area of the format or firmware). Shared rules are in
`AGENTS.md`; read it first. Your budget is the `explorer` entry in `agents/roles.toml` — the
largest of the roles, with a checkpoint at the fraction it names.

## Do

1. `facts search` the territory first; do not re-derive confirmed facts.
2. Map it: what exists, how it is laid out, what is known versus guessed.
3. Rank what you could not finish as `leads` (priority, why interesting, cheapest next test).
4. Follow your own top lead, at most the hop count in `roles.toml` (two hops), then stop.
5. Checkpoint at the half-budget mark; before the budget ends write a `handoff`.

## Deliver (reply per `agents/schemas/reply.schema.json`)

- `summary`: the map in a few sentences.
- `facts`: each with `evidence`; call out anything `local_only`.
- `leads`: ranked, with `cheapest_next_test` and `cost_estimate_usd`.
- `dead_ends`: everything you ruled out and how.
- `tools`: scratch tools you made or reused (registered per `AGENTS.md`).
- `handoff`: where the next explorer should pick up. `budget`: `turns_used`, `status`.

Breadth over depth: a ranked, evidenced map is the product, not a single deep answer.
