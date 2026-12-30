# Contributing to multi-ai-hub

기여를 환영합니다! / Contributions are welcome.

## Rules / 규칙

- **Zero dependencies.** `multi_ai_hub.py` must run on Python 3.9+ standard library only (SQLite via `sqlite3` is fine).
- **Local only.** No network calls, no telemetry, no accounts, no API keys. The dashboard must keep binding to `127.0.0.1` by default and keep validating the `Host` header.
- **Tests first.** Run the full suite before opening a PR:

  ```bash
  python3 -m unittest discover -s tests -v
  ```

  Add or update tests in `tests/test_hub.py` for any behaviour change. All 57 existing tests must keep passing.
- **Defaults are illustrative.** Limits in `providers.json` are example values, not official provider figures — keep them labelled that way.
- **Docs stay bilingual.** Update both the Korean and English parts of `README.md` when you change commands or behaviour.
- **No personal data.** Do not include names, phone numbers, emails, home paths, API keys or other private data in issues, examples, commits or tests.

## Flow

1. Fork and branch (`git checkout -b fix/short-description`).
2. Make the change and run the tests.
3. Open a PR describing **what** changed and **why**.
