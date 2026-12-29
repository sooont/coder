# Contributing

Use a small reproducible case and explain the observable behavior you want to change. For performance work include the workload, baseline, correctness checks and a comparable result after the change.

## Development

Use a new Python 3.12 virtual environment at the repository root.

```sh
python -m pip install -e ".[test]" -r pack/requirements.txt
python -m coder.build_native
ruff check src tests pack
ruff format --check src tests pack
python -m pytest -q
```

Tests use isolated user settings and Qt's offscreen platform. Keep tests independent of private repositories and model credentials. Exercise both the native and Python paths when changing the kernels. Keep draft edits reversible and cover cancellation, external source changes and protected ranges.

## Pull requests

- Keep behavior changes and unrelated refactoring separate.
- Include tests for the affected paths and screenshots of UI changes using a synthetic project.
- Keep private keys, machine names, personal chat records and local build products out of commits.
- For a change to package contents, follow the [platform build guide](docs/python.md) and check the resulting bundle.

## Maintainers

Keep `pyproject.toml`, `src/coder/__init__.py` and the release notes in `docs/releases/` in sync. The Desktop workflow tests pushes and pull requests. A manual run builds four targets and tests their distributable packages. Publishing additionally requires the publish input, a successful matrix and a matching main branch commit. Versioned tags point to the tested commit.
