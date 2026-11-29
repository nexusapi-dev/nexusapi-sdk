# Releasing SDKs

Both SDKs are published by GitHub Actions when a tag is pushed. There are no
PyPI or npm tokens in the repository: publishing uses **Trusted Publishing
(OIDC)**. PyPI and npm trust a specific workflow of this repository, and the
workflow gets a one-time token for the duration of the run.

| Package | Directory | Tag | Workflow | Environment |
|---|---|---|---|---|
| PyPI `nexusapi-sdk` | `python/` | `python-sdk-v<version>` | `.github/workflows/publish-python.yml` | `pypi` |
| npm `nexusapi-sdk` | `node/` | `node-sdk-v<version>` | `.github/workflows/publish-node.yml` | `npm` |

## Releasing a version

```bash
# 1. The version: python/pyproject.toml + python/nexusapi/__init__.py (__version__)
#    and node/package.json + node/package-lock.json + VERSION in node/src/client.ts
#    (the "Versions in sync" CI job checks that they all match)
# 2. A "## <version> — <date>" section in CHANGELOG.md
# 3. A pull request to main; after CI is green, squash-merge it
#    ("Release 0.5.1 (#N)")

# 4. Tags on the merged commit; each one starts its own workflow
git switch main && git pull
git tag python-sdk-v0.5.1
git tag node-sdk-v0.5.1
git push origin python-sdk-v0.5.1 node-sdk-v0.5.1
```

Each publishing workflow:
1. runs the full CI (`ci.yml`: every Python and Node version, the version
   check);
2. checks that the tag matches the package version and that the commit is on
   `main`;
3. builds the package in a job without publishing rights;
4. waits for approval in the `pypi` / `npm` environment (Actions → the run →
   **Review deployments → Approve**) and publishes the built package.

The npm package gets provenance ("Built and signed on GitHub Actions"), the
PyPI one gets attestations. After publishing, the workflow creates a GitHub
Release with the notes from CHANGELOG.md and the package files. Only a
repository admin can create `python-sdk-v*` / `node-sdk-v*` tags.

**Checking without publishing:** Actions → the workflow → "Run workflow".
A manual run only builds and checks the package; it uploads nothing.

## Setting up Trusted Publishing (once)

### PyPI

1. pypi.org → the `nexusapi-sdk` project → **Manage** → **Publishing** →
   **Add a new publisher** → GitHub.
2. Owner and Repository name: this repository; Workflow name:
   `publish-python.yml`; Environment name: `pypi`.
3. After the first successful publish, delete the project's old API token
   (pypi.org → Account settings → API tokens).

### npm

1. npmjs.com → the `nexusapi-sdk` package → **Settings** → **Trusted
   Publisher** → **GitHub Actions**.
2. Organization or user and Repository: this repository; Workflow filename:
   `publish-node.yml`; Environment name: `npm`.
3. Under **Publishing access** you can turn on "Require two-factor
   authentication and disallow tokens", so that only this workflow can publish
   the package.
4. After the first successful publish, revoke the old granular token
   (npmjs.com → Access Tokens).

### GitHub

Settings → Environments: the `pypi` and `npm` environments are created on the
first run. To publish only after approval, add **Required reviewers** to them
and limit **Deployment branches and tags** to the `python-sdk-v*` /
`node-sdk-v*` tags.

## Versioning

[SemVer](https://semver.org/):

- **patch** (0.3.0 → 0.3.1): fixes, documentation;
- **minor** (0.3.0 → 0.4.0): new methods and parameters, backward compatible;
- **major** (0.x → 1.0.0): incompatible changes to the public API.

## Checklist before a release

- [ ] The version is bumped everywhere (see step 1), with a section in `CHANGELOG.md`
- [ ] New methods are described in the package README
- [ ] Locally: `python -m build && twine check dist/*`, `npm test && npm pack --dry-run`
- [ ] CI on main is green
- [ ] Smoke test against the live API: `python smoke/python_smoke.py --paid` and `node smoke/node_smoke.mjs --paid`
- [ ] The `python-sdk-v*` / `node-sdk-v*` tags are pushed
- [ ] The publishing workflow is green, the new version is on PyPI / npm
