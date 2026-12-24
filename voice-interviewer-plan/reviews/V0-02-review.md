# Ticket review: V0-02 - Scaffold the minimal new application

- **Status:** accepted.
- **Prerequisites and scope:**
  - V0-01 was accepted on 2026-12-10.
  - The app location was decided as a new subfolder of this workspace, [voice-interviewer/](../../voice-interviewer/), with its own git repository.
  - Included: Python project, dependency manifest, configuration example without credentials, settings loader, tests, and README with the working rules.
  - Excluded: interview logic, model or speech providers, web service, UI, CI and deployment.
  - The backlog change proposal (tenancy, question banks, resumes, feedback setting, modes, hackathon priority order) is still waiting for a decision. Nothing in this ticket depends on it.

## Problem

Later tickets need a project that anyone can set up the same way, that runs its tests offline without credentials, and that makes clear where settings belong and where secrets do not.

## Concepts

- **Project layout:** this ticket uses the `src/` layout, with the code under `src/voice_interviewer/`. Tests must import the installed package rather than files that happen to sit next to them, which catches packaging mistakes early ([Python Packaging Guide: src vs flat layout](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/)).
- **Dependency isolation:** a virtual environment (`.venv`) keeps this project's packages apart from the system Python. `pyproject.toml` is the single place that declares dependencies and tool settings.
- **Configuration vs secrets:** configuration (which environment, and later which provider or model) can be documented and versioned. Secrets (keys, tokens) cannot. Here only configuration is handled. Secrets will come from an approved secret store when a provider is approved, never from files in the repository.
- **Fail loudly on bad configuration:** an unknown setting raises an error instead of quietly using a default. This applies the "no silent fallbacks" principle from the start.

## Approach

- The package has no runtime dependencies. The only development dependency is pytest, pinned to an exact version (`9.2.0`).
- [config.py](../../voice-interviewer/src/voice_interviewer/config.py):
  - `load_settings(environ)` takes the environment as a plain mapping, so tests pass a dictionary and nothing reads global state.
  - It returns a frozen `Settings` object.
  - It raises `ConfigError` when `VOICE_INTERVIEWER_ENV` is not one of `local` or `test`.
- Nothing loads `.env` files automatically. Settings come from shell environment variables, and [.env.example](../../voice-interviewer/.env.example) documents them. A loader can be added when a real need appears.
- [.gitignore](../../voice-interviewer/.gitignore) excludes the virtual environment, build output, `.env` and `.env.*`, but keeps `.env.example`.

## Code walkthrough (reading order)

1. [README.md](../../voice-interviewer/README.md): purpose, setup and test commands, layout, and working rules. The rules cover one ticket at a time with an approved review, synthetic data only, fake models in tests alongside a real evaluation dataset, and no silent fallbacks.
2. [pyproject.toml](../../voice-interviewer/pyproject.toml): metadata, the pinned development dependency, package discovery and pytest settings.
3. [config.py](../../voice-interviewer/src/voice_interviewer/config.py): the settings loader.
4. [test_config.py](../../voice-interviewer/tests/test_config.py): the three behaviors it guarantees.

## Tests and evaluations

Commands were run on Windows 11 with Python 3.12.0 and pip 23.2.1, from inside `voice-interviewer/`:

```text
git init
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest
```

| Check | Result |
|---|---|
| Clean setup from the README steps | Ran successfully in a fresh `.venv`. Installed pytest 9.2.0, pluggy 1.7.0, iniconfig 2.3.1, packaging 26.4 and Pygments 2.21.0 |
| Test suite | **3 passed** in 0.07 s: default to `local` with no variables set, read the variable, reject an unknown value |
| No secrets or network in tests | The tests use only in-memory dictionaries. No credentials are needed |
| No credentials in the repository | Scanned every file git would track (7 files) for key, token, secret, password, URL-embedded credentials and artifact-registry patterns. The only matches were warning text telling people not to store secrets |
| Ignored files | `git status` shows only the 7 source files. `.venv`, `*.egg-info` and `.pytest_cache` are excluded |

**Gaps:**

- Installing the packages needed network access to the package index. Only the tests run offline.
- The setup steps were not tried on macOS or Linux; the README lists the activation command for them.
- No commit has been made yet.

## Alternatives and trade-offs

- **uv or Poetry instead of venv and pip:** both give a full lock file that pins every indirect dependency, which is more reproducible. uv is not installed here, and venv and pip need no extra tools. Adopt uv or a lock file once there are real runtime dependencies or when CI is added. For now, only pytest is pinned and its own dependencies are not.
- **unittest instead of pytest:** unittest needs no installation at all. Pytest makes tests shorter and clearer and is the usual choice, and the cost is one development dependency.
- **A settings library (pydantic-settings) or python-dotenv:** not worth a dependency for one setting. Reconsider when provider configuration arrives (V1-03 and V2).
- **Having no settings code at all:** the ticket asks for a configuration example. A ten-line loader makes the configuration-versus-secrets split and the fail-loudly rule concrete and testable, at little cost.

## Security, privacy and accessibility

- There are no credentials, real data or external services.
- `.env` files are git-ignored as a safety net.
- **Found during setup, outside this repository:** your global pip configuration contains an artifact-registry access token in plain text. It appeared in command output during the PyPI check. It was not copied into any project file. Consider moving it to a credential store or keyring and rotating it.
- Accessibility does not apply yet because there is no UI.

## Limitations and follow-ups

- The lock file is partial, as described under alternatives.
- There is no CI, linter or type checker. Add them only when they pay for themselves; that is not part of this ticket.
- The `local` and `test` environment names are placeholders until real provider configuration exists.
- The `.claude/` folder in the workspace is git-ignored, so the model-testing rule written there is restated in the app README, where it will be shared.

## Interview-ready explanation

"I started with the smallest Python project that could hold everything else: a `src/` layout, one `pyproject.toml`, a virtual environment and pytest. Configuration comes from environment variables through a small validated loader that fails loudly on unknown values, and secrets are kept out of the repository by design. I checked that the setup steps work from scratch, that the tests pass offline, and that nothing committed contains credentials. I chose plain venv and pip over a full lock-file tool for now and noted when that should change."

## Review questions

1. Are you fine with venv and pip for now, with uv or a lock file added later?
2. Should I make the first git commit of this skeleton? I haven't committed anything.
3. Is the review location fine (`voice-interviewer-plan/reviews/`), or should future reviews live inside the app repository?
4. Do you want to decide on the backlog change proposal before V0-03? It affects which modes the V0-03 test cases cover.

## Approval

Approved by the user on 2026-12-10. This approves the ticket workflow only. It does not approve real data, external processing or deployment.

Feedback and decisions on 2026-12-10:
- The review location (`voice-interviewer-plan/reviews/`) is fine.
- The user asked for the first commit. It was made as `b8c7f90` and pushed to `https://github.com/Rohan0203/IntervAI-prod.git` (`main`), using the GitHub noreply identity the user chose.
- Using venv and pip for now was not objected to.
- The backlog change proposal is still undecided.
