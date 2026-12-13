# Maintainer tools

Everything that keeps `src/endofmodel/data/` current. None of it ships with the package.
Run each tool as a module from the repository root; the sync, source and check tools and
`build_registry` take `--help`. The image renderer takes positional arguments instead:
`python scripts/docs/render_images.py . docs/assets`.

```
scripts/
├── common.py           paths (data, registry, sync state) and HTTP helpers
├── build_registry.py   rebuild registry/v1/, the copy installed packages download
├── sync/               write data files from a source
│   ├── openrouter.py   OpenRouter's public model API (full list + expiry dates)
│   ├── pages.py        tables on each provider's official deprecation page
│   └── anthropic.py    Anthropic's Models API (manual only, needs ANTHROPIC_API_KEY)
├── sources/            read official pages
│   ├── tables.py       parse tables and dates out of Markdown / HTML pages
│   └── watch.py        daily diff of every official page (report only)
├── checks/             never write model data (review.py keeps sync state)
│   ├── guard.py        safety rules that hold a suspicious bot update
│   ├── crosscheck.py   compare with deprecations.info, LiteLLM and models.dev
│   ├── review.py       remember findings for a person; a new one opens a REVIEW PR
│   └── verify.py       audit every entry against the page it cites
└── docs/               regenerate the README images
```

| Command | What it does |
|---|---|
| `python -m scripts.build_registry` | Rebuild `registry/v1/` after editing data (`--check` in CI) |
| `python -m scripts.sync.pages --dry-run` | Show what the official pages would add or change |
| `python -m scripts.sync.openrouter --dry-run` | Show what OpenRouter's model list would change |
| `python -m scripts.sources.watch --no-save` | Report what changed on every official page |
| `python -m scripts.checks.verify --provider openai` | Check entries against the pages they cite |
| `python -m scripts.checks.crosscheck` | Compare with third-party model lists |
| `python -m scripts.checks.guard --base-dir OLD` | Apply the safety rules to a data change |
| `python -m scripts.checks.review A.json B.json` | Remember findings for a person, flag new ones |

The daily workflow (`.github/workflows/sync-models.yml`) runs the sync, watch, cross-check
and guard steps and opens one bot PR, which merges itself unless it is held or needs review. What it remembers between runs lives in
`.github/state/`. See [CONTRIBUTING.md](../CONTRIBUTING.md) for the rules each step follows.
