# Releasing

A release is a signed Git tag `vX.Y.Z` on `main`, a GitHub release with notes, and a
package version that matches the tag. The package version is not cosmetic: every domain
run writes it to its evidence as `framework_version`, and every composition run writes it
to its manifest. A tag without a version bump therefore produces results that name the
wrong release.

## Versioning

The project follows [Semantic Versioning](https://semver.org/):

- **Major** (`2.0.0`): a breaking change for users or for existing runs. Examples:
  a removed or renamed CLI command or option, a changed output layout that downstream
  tools read, or an analytical or composition contract change that makes existing
  validated runs unusable as dependencies.
- **Minor** (`1.3.0`): new capability that keeps existing runs and commands working.
  Examples: a new domain, a new publication section, or new evidence fields.
- **Patch** (`1.2.1`): corrections without new capability, such as bug fixes,
  documentation and dependency updates.

Analytical and composition contracts (for example composition contract `2.1.0`) have
their own versions. Change a contract version only when that contract changes, and
describe the change in the release notes.

## Version sources

Two values must equal the tag without the leading `v`:

- `version` in `pyproject.toml`
- `__version__` in `src/municipal_framework/__init__.py`

`tests/test_version.py` fails when these two differ, so a partial bump cannot pass CI.

## Procedure

1. **Check that `main` is ready.** CI runs on pull requests, so the pull request of every
   change merged since the last tag must have passed, and no merged change may be waiting
   for a follow-up fix. The release pull request in step 3 runs CI on the exact state that
   will be tagged.
2. **Choose the version** from the merged changes since the last tag:

   ```sh
   git fetch upstream --tags
   git log --oneline "$(git describe --tags --abbrev=0 upstream/main)"..upstream/main
   ```

3. **Bump the version on a release branch** and open a pull request:

   ```sh
   git switch -c release/vX.Y.Z upstream/main
   # edit pyproject.toml and src/municipal_framework/__init__.py
   python -m pytest tests/test_version.py
   git commit -S -am "Release X.Y.Z"
   git push upstream release/vX.Y.Z
   gh pr create --title "Release X.Y.Z" --body "Bump the package version to X.Y.Z."
   ```

   Merge the pull request after CI passes.
4. **Tag the merge commit with a signed tag** and push it:

   ```sh
   git fetch upstream
   git tag -s vX.Y.Z -m "X.Y.Z" upstream/main
   git push upstream vX.Y.Z
   ```

5. **Build the distribution and check the version:**

   ```sh
   rm -rf dist && python -m pip install build && python -m build
   python -m venv /tmp/release-check && /tmp/release-check/bin/pip install dist/*.whl
   /tmp/release-check/bin/python -c "from importlib.metadata import version; print(version('municipal-development-framework'))"
   ```

   The printed version must be `X.Y.Z`.
6. **Create the GitHub release** from the pushed tag, with generated notes. GitHub adds
   the source archives, so do not attach the built files:

   ```sh
   gh release create vX.Y.Z --verify-tag --title "X.Y.Z" --generate-notes
   ```

   Edit the generated notes when needed. Add contract version changes, breaking changes
   and required actions (for example, existing runs that must be regenerated) at the top.
7. **After the release**, regenerate reference publications such as Litovel 2040 from
   the tagged version when they should reflect it. External deployment is a separate
   step that needs explicit approval.

## Effect on existing runs

New runs record the new `framework_version` in their evidence and manifests, so their
analytical files and fingerprints differ from those of runs made with an earlier version
even when the inputs are the same. Existing validated runs keep their recorded version.
Regenerate them when a publication should be attributed to the new release.

## History

Releases `v1.0.0` to `v1.2.0` were created as GitHub releases only. The package metadata
stayed at `0.2.0`, so runs made with those releases record `framework_version: 0.2.0`.
The first release made with this procedure corrects the package version.
