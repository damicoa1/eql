# eql 1.0.0

Open-source release for macOS and Linux with Python 3.11+ under the MIT license. See the [quick start](HANDBOOK.md#eql-10-quick-start) for installation and optional features.

## What's included

The package installs `eql` directly. New research directories use `.eql/`. Existing projects keep their saved notebooks and settings. See the quick start for first-run instructions.

- Phase 25 adds paired prediction and reasoning experiments with separate solo and team costs. Run `eql benchmark teams` to preview the plan.
- Phase 26 adds offline notebook checks, private snapshots and restore to a new path. Notebook and catalog access rejects linked files. A dataset qualifier missing from the paper can now reduce a close-wording alert to topic overlap.
- Phase 27 packages the terminal app and portable skill. Run `eql doctor` for prerequisites and `eql demo` for a first experiment.

## Local validation

The earlier macOS validation run passed 285 tests with both Python 3.11 and Python 3.14 and the optional test dependencies installed. The source launcher, standalone skill and installed CLI report `eql 1.0.0`. A restored data exploration reproduced its saved checks. See [GitHub Actions](https://github.com/damicoa1/eql/actions) for current results and skips.

On macOS, `./eql benchmark --rust` passed **20 of 21** fixture cases with zero execution errors. All six formal checks produced the expected proof or refutation. The simulated lab recovered five laws on unseen inputs. The Rust and Python implementations agreed on all 3,840 cap-set scores and witnesses. The Rust comparison measured 10.62× the Python throughput on this machine.

Paper screening passed eight of nine cases on a four-paper offline corpus. A dataset mismatch produced a false alert in the initial 19/21 run. We tightened the scope check and reran the same fixtures, so the improvement is a regression check on known cases. The remaining paraphrase ranked the intended paper first but missed the wording alert. Always inspect the paper before making a priority claim.

### Solo versus team pilot

The local `qwen2.5-coder:14b` pilot used P1, P3, C2 and D3 with two advisers. It consumed all 16 reserved calls. An invalid adviser response excluded P3 and left three valid pairs. The team solved C2 where solo failed. Both missed P1 and D3.

| Mode | Correct on valid pairs | Calls | Reported tokens | Generation time |
| --- | ---: | ---: | ---: | ---: |
| Solo | 0/3 | 4 | 652 | 16.25 s |
| Team with advisers | 1/3 | 12 | 5,291 | 129.94 s |

Both modes used local inference with zero API charges. Costs include the excluded case. The team used about eight times the tokens. The pilot exercises interruption, resume and scoring. Three valid pairs are insufficient to recommend a default team size.

## Build and verify locally

Use a trusted checkout, Python 3.11+ and uv. Review `tools/release-files.txt` when adding files. The builder copies only those paths into a temporary tree and checks all packaged skill files against the wheel. It writes versioned archives and checksums under `dist/`. It never uploads anything.

```sh
uvx ruff check .agents/skills/eql tests examples tools
python3 -m unittest discover -s tests
python3 tools/release.py
(cd dist && shasum -a 256 -c SHA256SUMS)
```

- `eql-1.0.0.zip` includes the launcher, skill, examples, tests and build files.
- `eql-skill-1.0.0.zip` contains the standalone skill directory.
- `eql_cli-1.0.0-py3-none-any.whl` installs the CLI with bundled assets.
- `SHA256SUMS` checks local artifact integrity. It provides no publisher authentication.

For release testing, install the wheel in a fresh environment outside the checkout. Run `eql --version`, `eql doctor`, `eql demo` and `eql benchmark teams`. Test a backup and restore using a disposable notebook. The GitHub workflow runs tests and an installation check. Compare the version in the package metadata and citation before tagging a release. Attach the three artifacts and checksums to the matching GitHub release.
