# CLAUDE.md

Instructions for Claude Code when working in this repository.

## About the project

A **document intelligence platform** built for learning and as a portfolio piece. It will ingest documents (PDFs, scans, text), extract text and structured fields, and let users search and ask questions about them.

The owner is a **beginner**. Favor clear, simple, well-explained solutions over clever or advanced ones.

## Rules (always follow)

1. **Explain each step before doing it.** Before creating files, running commands, or installing anything, say in plain language what you are about to do and why. Define new terms the first time you use them.
2. **Never commit passwords, API keys, tokens, or other secrets.**
   - Secrets live only in `.env` (ignored by Git). Use `.env.example` with placeholder values to document what's needed.
   - Never hard-code a secret in source code, notebooks, tests, or docs.
   - Before every commit, check `git status` and the staged diff for secrets or data files. If one appears, stop and tell the owner.
3. **Use only synthetic or public data.**
   - No real personal, medical, financial, or company documents.
   - Prefer generating synthetic sample documents with scripts in `scripts/`.
   - When using a public dataset, record its name, source, and license in `data/README.md`.
4. **Don't connect to GitHub or any external service** (remotes, pushes, APIs, cloud accounts) unless the owner explicitly asks.

## Folder structure

- `src/doc_platform/`: application code
- `tests/`: tests
- `notebooks/`: experiments
- `scripts/`: helper scripts (e.g. synthetic data generation)
- `docs/`: notes and design decisions
- `data/`: local data only, ignored by Git (`raw/`, `processed/`, `samples/`)

## Conventions

- Language: Python (to be confirmed when coding starts).
- Keep commits small, with clear messages describing what changed and why.
- Run the automated tests (`.venv/bin/pytest`) before every commit; don't commit with failing tests.
