# Contributing

## Set up

```sh
uv sync --all-packages --all-extras
uv run pytest
uv run ruff check .
```

`uv sync` also installs the dependency groups `dev` and `build`, with the tools to test and to build.

The tests do not need a camera. They use fake transports and `obsbot_tiny2.testing.FakeCamera`.

CI also does these checks. Do them before you open a pull request:

```sh
make lint                      # ruff, and a compile check
make docs-cli                  # update the command reference after a change of an option or a help text
make docs-build                # build the documentation and examine its links (Hugo and Go are necessary)
./scripts/check-private.sh     # look for private data in the tracked files
```

To report a security problem, see [SECURITY.md](SECURITY.md).

## Writing standard

Write all English text in ASD-STE100 Simplified Technical English. This applies to the
documentation, code comments, docstrings, help text, error messages and commit messages.

- Use one word for one meaning. Use the same name for the same thing each time.
- Write short sentences: a maximum of 20 words in an instruction and 25 words in a description.
- Use the active voice. Give one instruction in each sentence.
- Do not use a noun cluster of more than three words.
- Names from the code, the USB Video Class and the camera are technical names. Examples: `pan`,
  `tilt`, `preset`, `extension unit`, `selector`.

## Commits

- Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`,
  `test:`, `ci:`, `chore:`, `refactor:`.
- Make one logical change in each commit. Put code and its tests in the same commit.
- Each commit must pass `uv run ruff check .` and `uv run pytest`.
- Write a body that tells the reader why the change is necessary.

## Private data

Do not commit pictures, calibration results, device serial numbers or paths from your computer.
