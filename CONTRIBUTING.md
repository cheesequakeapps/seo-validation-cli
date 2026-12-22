# Contributing

Bug reports and pull requests are welcome.

```bash
pip install -e .
python -m unittest discover -s tests
```

- Keep the package free of runtime dependencies.
- `check` must stay offline.
- A new rule needs an entry in `RULES` (`src/hreflint/checks.py`), a test for it, and a clean run on a correct site.

Contributions are accepted under the MIT License of this project.
