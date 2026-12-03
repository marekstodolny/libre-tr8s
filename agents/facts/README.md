# facts

`facts.py` — a small SQLite-backed store for research facts, tasks, leads and tools. Python
standard library only. Schema in `schema.sql` (idempotent `CREATE TABLE IF NOT EXISTS`).

```sh
python3 -I facts.py --db facts.db task add --title "..." --why "..." [--kind explore --role R --provider P --model M --territory T --budget B --by WHO]
make test
```

`--db` is required (no implicit default); `.gitignore` here blocks `*.db`, `*.db-wal`, `*.db-shm`. Later subcommands (facts, leads,
tools, reviews) extend `build_parser()` / `main()`.
