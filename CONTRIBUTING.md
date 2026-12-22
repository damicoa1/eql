# Contributing to eql

A counterexample is as useful as a successful run. Start with a small input that someone else can run without access to your machine.

## Share a result

Use [Discussions](https://github.com/damicoa1/eql/discussions) for questions, proposed experiments and replications. Include the question, exact command, eql version, input source, seed, budget and what would count as failure. Separate training measurements from unseen checks. For model runs, include the model version, costs and failed attempts. If the result changes when you rerun it, describe how.

Use [Issues](https://github.com/damicoa1/eql/issues) for reproducible bugs. Never post tokens, personal data, unpublished datasets, private notebooks or unredacted logs. Use synthetic examples when possible.

## Propose a change

Fork the repository, branch from `main` and open a pull request. Anthony D'Amico (@damicoa1) reviews contributions and decides what to merge. Contributions are accepted under the [MIT license](LICENSE). Only submit work you have permission to share.

Run the following from the repository root with Python 3.11+ in a virtual environment.

```sh
python -m pip install ruff openpyxl defusedxml pyarrow google-cloud-bigquery
ruff check .agents/skills/eql/scripts tests examples tools
python -m unittest discover -s tests
./eql doctor
./eql demo
```

Add a regression test for a bug. For a new search method, compare against a baseline on the same inputs and budget. Keep the core demo offline and document optional dependencies. Add new distribution files to `tools/release-files.txt`. See [release checks](RELEASE.md) for packaging.

When editing guides or examples, update the root sources first. Run `npm ci`, `npm run sync`, `npm test`, `npm run lint` and `npm run build` inside `web/` using Node 22.13+ and commit the refreshed snapshots. See the [website guide](https://github.com/damicoa1/eql/tree/main/web).
