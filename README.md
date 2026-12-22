# eql

**An open-source scientific discovery framework you can run locally, inspect, reproduce and extend.**

Which measurement would tell two competing explanations apart? eql searches for candidate equations, chooses a test where their predictions disagree, and records the evidence so you can check the result yourself.

[Try the browser demo](https://eql.sh/try) · [Handbook](HANDBOOK.md) · [Benchmarks](RELEASE.md) · [Roadmap](ROADMAP.md) · [MIT license](LICENSE)

## Run your first experiment

On macOS or Linux, use Python 3.11 or newer with SQLite and XML support. After cloning, the demo runs offline with the Python standard library. No API key or model is required.

```sh
git clone https://github.com/damicoa1/eql.git
cd eql
./eql doctor
./eql demo
```

![Terminal showing how four extra measurements take the simulated benchmark from three to five passing cases](docs/demo.svg)

For positive inputs, both `3x` and `3|x|` fit the same measurements. At **x = −2**, one predicts **−6** and the other **+6**. In the demo, eql asks the simulator for that reading and rules out one explanation.

Across five simulated equations, four extra measurements take the result from **3/5 to 5/5**. Each recovered equation matches ten unseen inputs. This finite test leaves open the possibility that another equation also fits. Open the printed report to inspect the candidates, the readings and the test results.

## Experiment gallery

For the first two examples, start `./eql chat` and type the commands at the prompt. Use `/exit` to return to the shell.

| Question | Command | What to look for |
| --- | --- | --- |
| Which value comes next? | `/fit 4 2 6 16 32` | The quadratic predicts 54 after two extra checks. |
| What breaks the rule? | `/fit 4 2 6 17 32` | The fourth reading contradicts the prediction of 16. |
| Can I repeat an analysis? | `./eql explore examples/measurements.csv --database run.sqlite --budget 1` | Replay it with `./eql run.sqlite explore --replay`. |
| Where does the method fail? | `./eql benchmark --suite novelty` | Compare case outcomes and limitations with the [recorded checks](RELEASE.md). |

## How it works

```mermaid
flowchart TD
    A[Observations] --> B[Fit candidate equations]
    B --> C{Do predictions disagree?}
    C -->|Yes, within budget| D[Request a measurement]
    D --> B
    C -->|No or budget spent| E[Check unseen inputs]
    E --> F[Save results and limitations]
```

Explore the [equation search](.agents/skills/eql/scripts/scientist.py), [instrument interface](.agents/skills/eql/scripts/instruments.py) and [benchmark cases](.agents/skills/eql/scripts/benchmark_cases.py). The [Codex skill](.agents/skills/eql/SKILL.md) guides longer investigations. Local models can propose and challenge ideas. Optional Lean checks can verify formal claims.

## Work locally

Run `./eql chat` for an interactive session, or use `uv tool install .` to install the command for other projects. See the [installation guide](HANDBOOK.md#eql-10-quick-start) for pip, optional dependencies and the portable skill.

Research notebooks use SQLite. Keep your local `.eql/` and legacy `.discovery/` directories, databases and backups private. Some optional features, including literature searches and remote data imports, contact external services. Review the [privacy guide](https://eql.sh/privacy) before using confidential data.

## Contribute and cite

Share a replication in [Discussions](https://github.com/damicoa1/eql/discussions), [report a bug](https://github.com/damicoa1/eql/issues) or [submit a change](CONTRIBUTING.md). Anthony D'Amico maintains the official repository and reviews proposed changes.

If eql contributes to your research, cite the version you ran using [CITATION.cff](CITATION.cff). Include your data source, settings and checks so others can reproduce the work.
