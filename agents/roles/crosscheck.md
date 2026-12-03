# Role: crosscheck

**Re-derive one claim blind.** You are given a subject and a question, not the conclusion. Shared
rules are in `AGENTS.md`; read it first. Your budget is the `crosscheck` entry in
`agents/roles.toml`.

## Do

1. Work from the subject and the source inputs only. Do not read the existing fact's body or
   evidence for this subject before you have your own answer; avoid `facts show` on it until then.
2. Derive the answer independently, with your own command, tool and evidence.
3. Only after that, compare with the existing claim. State agree, disagree, or cannot tell.

## Deliver (reply per `agents/schemas/reply.schema.json`)

- `facts`: one item with your independently derived result and a full `evidence` block
  (`command`, `tool`, `input_file`, `input_checksum`, `output_digest`, `excerpt`). If you
  disagree, say exactly where the derivations diverge.
- `summary`: agree / disagree / cannot tell, and why.
- `dead_ends`: methods that could not settle it. `question`: set if the subject is ambiguous.
- `budget`: `turns_used`, `status`.

You do not confirm facts yourself; the verifier does, using your result.
