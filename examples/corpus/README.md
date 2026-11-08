# Example corpus

A tiny markdown corpus for trying the loop offline:

```bash
research-loop research --topic "attention residue" --corpus examples/corpus --offline --dry-run
```

`vault_search` matches on word boundaries, so `attention` in `attention.md` scores, while the word
`attentional` elsewhere does not count as a match for `attention`.
