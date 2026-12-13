# Releases

## Prepare a release

Repository setup alone leaves the original mod in place and does not start release preparation. The port starts with an untagged 2.1.0 baseline. Release Please uses the original 2.0.1 import as the history boundary and proposes 2.1.1 for the first patch. An ordinary merge into `main` can create or refresh a release PR. Only merging the release PR publishes a stable version.

1. Configure the repository Actions secret `RELEASE_PLEASE_TOKEN` with a dedicated token scoped to this repository. It needs read and write access to Contents, Issues and Pull requests. This lets CI run on bot commits. Keep default workflow permissions read-only.
2. Merge a conventional change into `main`. The **Release** workflow also supports manual dispatch from `main` with the tag field blank.
3. Review the PR from `release-please--branches--main`. Check the manifest, version file, `info.json`, GitHub notes in `docs/CHANGELOG.md` and player notes in `changelog.txt`. Allow the metadata step to finish before reviewing the final CI result.
4. Merge the release PR when ready. The workflow checks the merged commit and creates the GitHub release, then builds the tagged ZIP and attaches it with `SHA256SUMS`.

The configuration uses `"always-update": true` to refresh the release branch when main advances. The workflow reads player notes from verified main, merges them by category, removes consumed fragments and stamps the latest refresh day in America/Los_Angeles. If there are no player notes, it records “No player-facing changes.” The date on the tagged commit is retained for reproducible builds.

Use a clean checkout of the finalized release PR for a local check.

```sh
python3 tools/test_releases.py
python3 tools/package.py
python3 tools/validate_package.py --tag "v$(cat .github/version.txt)"
```

For ordinary work, follow the [fragment format](../../changelog/unreleased/README.md). The development ZIP previews pending notes under the next numeric patch. Stable validation rejects leftover fragments, inconsistent versions or dates, unexpected files and incorrect checksums.

## Optional Factorio Mod Portal publishing

The GitHub release completes without a Factorio key. Only connect the portal after confirming distribution permission for the portal and the correct terms for this mod. A public GitHub repository does not reserve a Mod Portal listing.

- Set the Actions variable `FACTORIO_LICENSE_ID` to the custom license identifier for **this mod** from [Factorio licenses](https://mods.factorio.com/licenses). The initial publication requires a `custom_` identifier.
- Set the Actions secret `FACTORIO_API_KEY` for the account managing `SchallPickupTowerContinued`. Grant Upload Mods and, for first publication, Publish Mods. Adding this key enables automatic publication after future stable releases.
- The publisher checks the listed version, file name and SHA1 against the GitHub ZIP. It refuses conflicting files or a downgrade.

To recover from a partial publication, dispatch **Release** from `main` with the existing stable tag. The workflow checks ancestry, rebuilds the tagged archive and compares any existing assets byte for byte. It never replaces a mismatched asset. A retry can also publish a previously released version after connecting the portal.

## Pullfrog

Grant the [Pullfrog app](https://github.com/apps/pullfrog) access to this repository and enable automatic PR reviews in the [Pullfrog console](https://pullfrog.com/). The workflow must be on the default branch. The owner can start a new issue or PR comment with `@pullfrog review this PR`. Automatic reviews accept only Pullfrog bot dispatches for PRs authored by jatmn and cannot push. Owner commands run with restricted shell and push settings. Provider credentials stay in Pullfrog.
