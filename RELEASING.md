# Releasing

A published version can't be replaced, only followed by a newer one.

## Once: the first release

1. **npm** needs the package to exist before it can trust GitHub, so publish
   the first version by hand from this folder:

   ```bash
   npm login
   npm publish
   ```

   Then on npmjs.com open the package's settings and add a trusted publisher:
   GitHub Actions, user `PyMite6941`, repository `schematool`, workflow
   `release.yml`, environment `release`.

2. **PyPI**: at <https://pypi.org/manage/account/publishing/> add a pending
   publisher: project `schematool`, owner `PyMite6941`, repository
   `schematool`, workflow `release.yml`, environment `release`.

3. Push the tag (see below). npm is skipped because that version is already
   there, and PyPI gets its first release.

## Every release

1. Change the version in `package.json`, `pyproject.toml` and
   `src/schematool/__init__.py`. `npm test` fails if they differ.
2. Commit and push, then tag it:

   ```bash
   git tag v0.2.0
   git push origin v0.2.0
   ```

GitHub runs every test, then publishes to npm and PyPI.
