# hreflint

SEO linter for static, multilingual websites. It reads the finished build folder (`dist`, `public`, `_site`), so it works with Astro, Hugo, Next.js export, Eleventy, Jekyll or plain HTML.

- **hreflang**: return links, self-reference, `x-default`, wrong codes such as `en-UK`, missing targets
- **canonical**: missing, duplicated, relative or broken
- **title, description, h1**: presence, length, duplicates; CJK characters count as double width
- **links and images**: broken internal links, images without `alt`
- **IndexNow**: submit the URLs of your sitemap to search engines

Python 3.10+, no dependencies. `check` never uses the network.

## Install

```bash
git clone https://github.com/cheesequakeapps/seo-validation-cli
pip install ./seo-validation-cli
```

## Check a site

```bash
hreflint check dist
```

Try it on the bundled example, which has mistakes on purpose:

```text
$ hreflint check examples/site
index.html
  error    hreflang-no-return      de/index.html (de) does not link back
  error    link-broken             broken link: /prices/
  warning  description-length      description width 10, expected 100-160
  warning  hreflang-x-default      no x-default

2 pages, 2 errors, 2 warnings
```

| Option | Meaning |
| --- | --- |
| `--site URL` | Site origin; by default it is taken from canonical links |
| `--strict` | Fail on warnings too |
| `--disable RULE` | Turn a rule off; `hreflint rules` lists them all |
| `--ignore-link GLOB` | Do not report these paths as broken, e.g. `'/api/*'` or server redirects |
| `--title-max`, `--description-min`, `--description-max` | Limits, 60 / 100 / 160 by default |
| `--format text\|json\|github` | Output format |

Exit codes: `0` clean, `1` problems found, `2` wrong usage.

Pages with `noindex`, `404.html` and meta-refresh redirects are skipped by the indexing rules. Links to other domains are not checked.

## GitHub Actions

```yaml
- run: npm run build
- uses: cheesequakeapps/seo-validation-cli@main
  with:
    path: dist
```

Problems appear as annotations in the pull request.

## IndexNow

Put your key file `<key>.txt` in the build folder and deploy it first.

```bash
hreflint indexnow dist --dry-run            # show the URLs, send nothing
hreflint indexnow dist --since 2026-01-31   # only pages with a newer lastmod
```

## Development

```bash
pip install -e .
python -m unittest discover -s tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
