# Contributing

Thank you for your interest in improving PWS / WSLink Weather Station for Home
Assistant.

## Code style and quality

- Python 3.14 only, strongly typed everywhere; every overriding method carries
  `@override`.
- No bare `except` and no `except Exception`; catch explicit exceptions and
  raise translated Home Assistant exceptions with `from err`.
- Docstrings for every module, class and function; comments explain why, in
  English.
- Prefer Home Assistant helpers to home-grown abstractions (`DataUpdateCoordinator`,
  entity descriptions, `icons.json`, translated exceptions).
- Never log the station credentials, and keep them out of the diagnostics.
- Keep `quality_scale.yaml` in sync: update the status of a rule in the same
  pull request that implements it.

## Static checks and linters

- Ruff, with the rules of Home Assistant core: `ruff check .` and `ruff format .`
- mypy, with the strict options of Home Assistant configured in
  `pyproject.toml`: `mypy`
- hassfest: `python3 -m script.hassfest --integration-path custom_components/pws_wslink`,
  from a Home Assistant core checkout

## Tests

- Tests use [`pytest-homeassistant`](https://pypi.org/project/pytest-homeassistant/),
  released with Home Assistant, and run on its latest stable version. The
  validation workflow also runs them on the minimum supported version
  (`homeassistant` in `hacs.json`), without comparing the snapshots.
- The station is simulated at the HTTP level: the `send_payload` fixture of
  `tests/conftest.py` pushes payloads to the real endpoints, so routing and
  authentication run as in production. Payloads live in `tests/fixtures`, with
  made-up credentials and values: never commit data from a real station.
- Entities and diagnostics are checked with snapshots (`tests/snapshots`); after
  an intended change or a new Home Assistant release, regenerate them with
  `pytest --snapshot-update` and review the diff.
- Run them in a dedicated virtual environment. The second installation brings
  every package to the version Home Assistant pins; repeat both for a new release:

  ```shell
  uv venv .venv --python 3.14
  VIRTUAL_ENV=.venv uv pip install -U -r requirements_test.txt
  VIRTUAL_ENV=.venv uv pip install -r requirements_test.txt \
    -c .venv/lib/python3.14/site-packages/homeassistant/package_constraints.txt
  .venv/bin/mypy
  .venv/bin/pytest --cov
  ```

- Branch coverage stays at 100% for the config flow, and above 95% for every
  other module.

## Supporting a new module

Fields the integration does not map yet are listed under `unmapped_fields` in
the diagnostics. To support them, map them in `const.py`, describe their
entities in `sensor.py` or `binary_sensor.py`, attach them to their module in
`device_map.py`, add their names to the files of `translations/`, extend the
payload fixtures and update the entity tables of the README.

## Translations

`translations/en.json` holds the English texts, each written in full: nothing
resolves a reference (`[%key:...%]`) in a custom integration, which has no
`strings.json` either. Every change of it updates all the files of
`translations/` in the same pull request, with natural wording following the
official Home Assistant translation of each language.

## Commit and pull request guidelines

- One feature or fix per pull request, with its tests and documentation (README,
  translations).
- Commit subject in the imperative mood, capitalized, without prefix nor final
  period; the body explains what changed and why.
- The `version` of `manifest.json` is raised in the commit changing the
  integration; its release then takes the matching `vX.Y.Z` tag.

## Reporting issues

Use the issue forms: they ask for the versions, the station model and firmware,
the protocol and the diagnostics file, which is what most issues need.
