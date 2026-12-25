# Documentation site

This folder holds the source of the `obsbot-tiny2` documentation site. The site address is
<https://doug.sh/docs/obsbot-tiny2/>. The site uses [Hugo](https://gohugo.io/), the
[hugo-book](https://github.com/alex-shpak/hugo-book) theme and
[doug-sh-docs](https://github.com/dougcalobrisi/doug-sh-docs), the shared look of the doug.sh docs
sites. This README is not a page of the site.

## Preview and build

Install **Hugo** 0.158.0 or later and **Go**. Hugo uses Go to get the theme.
Run these commands from the root of the repository:

```sh
make docs-serve    # live preview at http://localhost:1313/docs/obsbot-tiny2/
make docs-build    # the build that CI runs, then the link check
```

The first build downloads the theme modules. Git ignores the output folder, `docs/public/`.

## Structure

- `hugo.toml`: the Hugo configuration.
- `content/`: the pages. Each section folder is a group in the menu:
  - `_index.md`: the home page.
  - `get-started/`: installation and first commands.
  - `guides/`: common tasks.
  - `calibration/`: the board, the calibration steps, their files and their messages.
  - `servers/`: the HTTP server and the MCP server.
  - `reference/`: the command reference and the changelog.
  - `concepts/`: how the camera and the library operate.
  - Top-level pages, such as `troubleshooting.md` and `faq.md`, go in `content/` itself.

`weight` sets the order of the sections and of the pages in each section.
The `_index.md` file of a section has a `title`, a `description`, a `weight` and
`bookFlatSection: true`. When you add a page, add a line for it to the `_index.md` of its section.

## Page rules

- Write all text in ASD-STE100 Simplified Technical English. See `CONTRIBUTING.md`.
- The `title` in the front matter is the H1. Do not start a page with a `# Title` line.
- Use relative paths to `.md` files for links between pages. The build fails for a link to a page
  that does not exist. `scripts/check-docs-links.py` checks each `#anchor` after the build.
- If you move a page, put its old URL in `aliases:` in the front matter of the page. If you remove a
  page, put its URL in the `aliases:` of the nearest page. `published-urls.txt` lists all published
  page URLs. When you add a page, add its URL to the list. The link check fails if the site does not
  have a listed URL, or if a page is not in the list. Delete a line only to remove a URL on purpose.
- Use GitHub alerts for notes (`> [!NOTE]`, `> [!WARNING]`). Use a `mermaid` block for a diagram.

## Generated pages

- `content/reference/cli.md`: run `make docs-cli` after you change the CLI. CI fails if the page
  is out of date.
- `content/reference/changelog.md`: it shows the root `CHANGELOG.md` through the `changelog`
  shortcode in `layouts/_shortcodes/`. Use full URLs for links in `CHANGELOG.md`.

## Theme updates

Dependabot opens a pull request for each new release of the theme modules. To update by hand, run
these commands in `docs/`:

```sh
hugo mod get github.com/dougcalobrisi/doug-sh-docs@vX.Y.Z
hugo mod tidy
```

Then commit `go.mod` and `go.sum`, and run `make docs-build`.

## Deployment

`.github/workflows/docs.yml` builds the site and checks its links for each pull request that
changes the docs. It deploys the site to GitHub Pages from `main`, only if the repository variable
`DOCS_DEPLOY` is `true`. See [RELEASING.md](../RELEASING.md).
