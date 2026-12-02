# Document Intelligence Platform

A learning and portfolio project: a platform that reads documents (PDFs, scans, text files), pulls out useful information, and makes it searchable and easy to ask questions about.

> **Status:** early setup. Nothing is built yet.

## Goals

- Ingest documents and extract their text (including OCR for scanned pages)
- Pull out structured fields (dates, names, totals, document type)
- Search across documents and answer questions about them
- Learn good engineering habits along the way: version control, tests, and safe handling of secrets and data

## Data policy

This project uses **only synthetic or publicly available data**. No real personal, confidential, or proprietary documents. Sources and licenses are listed in [data/README.md](data/README.md).

## Project structure

```
doc-platform/
├── src/doc_platform/   # the application code (Python package)
├── tests/              # automated tests
├── notebooks/          # experiments and exploration
├── scripts/            # one-off helper scripts (e.g. generate sample data)
├── docs/               # notes, design decisions, diagrams
├── data/               # NOT tracked by Git
│   ├── raw/            #   original input documents
│   ├── processed/      #   pipeline output
│   └── samples/        #   small test documents
├── .env.example        # template for secrets (copy to .env, never commit .env)
├── CLAUDE.md           # instructions for Claude Code
└── README.md
```

## Getting started

_Setup instructions will be added once there is code to run._

## Secrets

API keys and passwords go in a local `.env` file, which Git ignores. See `.env.example` for the expected names.
