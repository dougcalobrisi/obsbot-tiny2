# Releasing

One release publishes two PyPI packages with the same version:
`obsbot-tiny2` and `obsbot-tiny2-mcp`. The Release workflow publishes `obsbot-tiny2` first,
because the MCP server requires that exact version.

## One-time setup

Do these steps on the repository `dougcalobrisi/obsbot-tiny2`.

### The repository

1. Set the description, the website (<https://doug.sh/docs/obsbot-tiny2/>) and the topics of the repository.
2. Open **Settings > Advanced Security**. Set **Private vulnerability reporting** to on. `SECURITY.md` sends
   reports there.

The repository is also the marketplace of the Claude Code plugin. No other step is necessary for it.

### GitHub environments

1. Open **Settings > Environments**.
2. Make the environment `pypi`.
3. Make the environment `pypi-mcp`.
4. In each environment, set **Deployment branches and tags** to `main` only.

Without this rule, a changed workflow on a different branch can publish to PyPI.

### The `main` branch

The Release and Version Bump workflows push commits to `main`. If you protect `main`, let the
workflows push to it. If they cannot push, the Release workflow fails after it publishes the packages.

### PyPI trusted publishers

Add one pending publisher for each package on <https://pypi.org/manage/account/publishing/>.

| PyPI project name  | Owner           | Repository     | Workflow name | Environment |
|--------------------|-----------------|----------------|---------------|-------------|
| `obsbot-tiny2`     | `dougcalobrisi` | `obsbot-tiny2` | `release.yml` | `pypi`      |
| `obsbot-tiny2-mcp` | `dougcalobrisi` | `obsbot-tiny2` | `release.yml` | `pypi-mcp`  |

The two environment names must be different. PyPI refuses two pending publishers that have the same
owner, repository, workflow and environment.

A pending publisher does not reserve the project name. Do the first release soon after this step.

A dry run does not use a publisher. Thus the first real run is the first test of the two publishers.
Compare the table with the two pending publishers before that run. If the second publisher is wrong,
`obsbot-tiny2` is on PyPI and `obsbot-tiny2-mcp` is not. Correct the publisher, then select
**Re-run failed jobs**.

### Documentation site

1. Open **Settings > Pages**. Set **Source** to **GitHub Actions**.
2. Open **Settings > Secrets and variables > Actions > Variables**.
3. Add the repository variable `DOCS_DEPLOY` with the value `true`.
4. On doug.sh, send the path `/docs/obsbot-tiny2/` to the GitHub Pages site of the repository.
5. Run the **Docs** workflow from `main`.

Without the variable, the Docs workflow builds and checks the site, but does not deploy it.

## Make a release

Before the first release, do the [one-time setup](#one-time-setup). Make sure that
<https://doug.sh/docs/obsbot-tiny2/> shows the documentation, because the PyPI pages link to it.

1. If the version on `main` is not the version to release, run the **Version Bump** workflow.
2. If `CHANGELOG.md` has no heading for this version, move the entries under `## [Unreleased]` to a
   new heading, `## [X.Y.Z] - YYYY-MM-DD`. Make sure that the date is the day of the release. At the end
   of the file, add the link for `[X.Y.Z]` and change the link for `[Unreleased]` to start at `vX.Y.Z`.
   Push this change to `main`.
3. Run the **Release** workflow from `main` with `dry_run` set.
4. Make sure that all jobs pass and that there is no "Already on PyPI" warning.
5. Run the **Release** workflow from `main` without `dry_run`.

The workflow then does these steps:

1. It makes sure that all six version values agree, that `CHANGELOG.md` has a heading for the
   version, and that the tag is free. A changelog date that is not today gives a warning.
2. It runs the CI workflow.
3. It publishes `obsbot-tiny2`, waits for PyPI, then publishes `obsbot-tiny2-mcp`.
4. It publishes `server.json` to the MCP Registry.
5. It makes the tag `vX.Y.Z` and the GitHub release.
6. It sets the next version on `main`. Use the `next_version` input to select a different one.
7. It sets the released version in the plugin, updates `plugin/uv.lock`, and pushes this change to `main`. It
   does not do this step for a pre-release.

Run `git pull` after a release, because the workflow adds two commits to `main`.

The run with `dry_run` does the full CI, with eight macOS jobs. On a private repository, these jobs
use paid minutes.

## Examine the release

Do these steps in a new terminal, after the Release workflow ends.

1. Make sure that the two PyPI pages show the README correctly:
   <https://pypi.org/project/obsbot-tiny2/> and <https://pypi.org/project/obsbot-tiny2-mcp/>.
2. Install the library in a new virtual environment, and run the command:

   ```sh
   python3 -m venv /tmp/obsbot-check && /tmp/obsbot-check/bin/pip install "obsbot-tiny2[vision]"
   /tmp/obsbot-check/bin/obsbot-tiny2 --version
   ```

3. Start the MCP server from PyPI:

   ```sh
   uvx --refresh --with "obsbot-tiny2[vision]" obsbot-tiny2-mcp --version
   ```

4. In Claude Code, install the plugin and make sure that `/mcp` shows the server:

   ```text
   /plugin marketplace add dougcalobrisi/obsbot-tiny2
   /plugin install obsbot-tiny2@obsbot-tiny2
   ```

5. Make sure that the GitHub release exists, that `main` has the next version, and that
   `plugin/.claude-plugin/plugin.json` has the released version.

## The plugin and the versions

The plugin is in the folder `plugin/`. A user installs it from the `main` branch. The plugin does not have
the version of `main`. It has the version of the last release, and it runs that version of the server from PyPI.
`plugin/uv.lock` holds the checksums of the files on PyPI, so it can change only after a release.

- A change of the plugin or of a skill on `main` must operate with the last released server.
- Do not add a setting to the plugin before the server that reads it is on PyPI. The server stops if it gets
  a variable that it does not know.
- A user gets a change of the plugin only when its version changes, thus after the next release.

If the last step of the Release workflow fails, do it by hand:

```sh
git switch main && git pull
./scripts/update-plugin.sh X.Y.Z --commit
git push origin main
```

`make check-plugin` starts the server from the lock file. CI does the same check.

## The plugin directory of Anthropic

The [plugin directory](https://claude.ai/directory) is a list of plugins on claude.ai. No workflow submits
the plugin. Compare these steps with the
[checklist](https://claude.com/docs/plugins/pre-submission-checklist) and the
[instructions](https://claude.com/docs/plugins/submit) first.

1. Examine the plugin: `claude plugin validate plugin --profile directory --strict`. This command does only
   some of the checks.
2. Open the [developer portal](https://claude.ai/directory/manage). A paid plan is necessary.
3. Select **Help and appeals**, then **Request verified**. The checklist lets a plugin run packages from PyPI
   if the organization has the Verified status. Anthropic decides this, and it needs a proven domain.
4. Select **Submit new**, then **Plugin bundle**. Give the repository `dougcalobrisi/obsbot-tiny2`, the path
   `plugin` and the branch `main`. Select **Validate** and correct each finding.
5. Make sure that the icon is final before you save. The portal can read `plugin/.claude-plugin/icon.png` only
   one time.

A reviewer examines each version, because the server is a package from PyPI.

## Remove a bad release

PyPI does not let you replace a file. To remove a bad release:

1. Yank the version of the two packages on PyPI. Do not yank only one: `obsbot-tiny2-mcp` requires the same
   version of `obsbot-tiny2`.
2. Mark the GitHub release as a pre-release, or delete it.
3. Let the plugin run the last good version: `./scripts/update-plugin.sh X.Y.Z --commit`. Push the change to
   `main`.
4. Correct the problem. Run the **Version Bump** workflow with the next patch version, for example
   `0.1.1`, and make a new release.

## The MCP Registry

The [MCP Registry](https://github.com/modelcontextprotocol/registry) holds only the data in
`packages/obsbot-tiny2-mcp/server.json`. The Release workflow publishes this file in the job
`publish-registry`, after `obsbot-tiny2-mcp` is on PyPI. The job logs in with the identity of the
workflow, so it needs no secret. A failure of this job does not stop the release: the job shows a
warning, and you can do the steps below by hand.

The registry examines the README of the package on PyPI for the line `mcp-name:`. The name in that
line must be the same as `name` in `server.json`. The name starts with `io.github.dougcalobrisi/`, so
only this repository or the GitHub user `dougcalobrisi` can publish it.

The version of the `mcp-publisher` tool is in `MCP_PUBLISHER_VERSION` in `release.yml`. Dependabot
does not change it. The registry is a preview: if the job fails with `invalid audience`, the tool is
too old.

To see the entry:

```sh
curl "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.dougcalobrisi/obsbot-tiny2"
```

To publish by hand:

1. Install the publisher tool, for example with `brew install mcp-publisher`.
2. Get the tag of the release. The `main` branch already has the next version.

   ```sh
   git fetch origin --tags
   git switch --detach vX.Y.Z
   ```

3. Log in, then publish:

   ```sh
   mcp-publisher login github
   mcp-publisher publish --skip-existing packages/obsbot-tiny2-mcp/server.json
   ```

4. Go back to `main`: `git switch main`.

## If a release fails part-way

Correct the cause, then open the failed run and select **Re-run failed jobs**. This keeps the same
commit.

If the failed job already uploaded a file to PyPI, a re-run of that job fails. Start a new run with
`resume_partial_release` set.

Use `resume_partial_release` only if `main` is still on the commit of the failed run.
If `main` has new commits, set a new version and make a new release.

## Versions

`./scripts/sync-version.sh X.Y.Z` sets the version in these places and updates `uv.lock`:

- `pyproject.toml`
- `src/obsbot_tiny2/__init__.py`
- `packages/obsbot-tiny2-mcp/pyproject.toml` (the version and the `obsbot-tiny2==` pin)
- `packages/obsbot-tiny2-mcp/src/obsbot_tiny2_mcp/__init__.py`
- `packages/obsbot-tiny2-mcp/server.json` (the server and the package)

`./scripts/update-plugin.sh X.Y.Z` sets the version of the Claude Code plugin. The version must be on PyPI. See
[The plugin and the versions](#the-plugin-and-the-versions).
