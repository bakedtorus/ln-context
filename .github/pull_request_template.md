## Summary

<!-- Describe what was wrong or missing, and what this pull request changes. Keep one purpose per pull request. -->

## Related issue

<!-- For a change of behaviour or a new public name, link the issue where the direction was discussed (e.g. Closes #123). -->

## How it was checked

<!-- List the commands and tests you ran, and note any manual verification. -->

- [ ] `python -m pytest` (relevant unit tests and architecture gates)
- [ ] `ruff check src tests`
- [ ] `mypy src`

## Checklist

- [ ] This pull request has a single, clear purpose and includes tests covering the change.
- [ ] Package dependency directions, `lnportableio` boundaries, and OSS hygiene checks pass (`tests/test_package_dependency_direction.py`, `tests/test_portable_io_gate.py`, `tests/test_oss_hygiene.py`).
- [ ] Error paths explain what happened, why, and what to do next, without silent fallbacks or secret exposure.
- [ ] Documentation (`README.md`, `README.ko.md`, help topics, or `CHANGELOG.md`) is updated if user-visible behaviour changed.
- [ ] I have the right to submit this work under the [Apache License 2.0](LICENSE), and any third-party code or assets are clearly noted above.
