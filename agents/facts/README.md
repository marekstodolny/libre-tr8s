# facts

`facts.py` — a small SQLite-backed store for research facts, tasks, leads and tools. Python
standard library only. Schema in `schema.sql` (idempotent `CREATE TABLE IF NOT EXISTS`).

```sh
python3 -I facts.py --db facts.db task add --title "..." --why "..." [--kind explore --role R --provider P --model M --territory T --budget B --by WHO]
make test
```

`--db` defaults to `$FACTS_DB` or `facts.db` next to the module. Later subcommands (facts, leads,
tools, reviews) extend `build_parser()` / `main()`.
