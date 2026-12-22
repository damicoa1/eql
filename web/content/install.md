eql runs on macOS and Linux with Python 3.11 or newer, SQLite and XML support.

## Source

SOURCE_LINK

Extract the archive, then open the folder containing `eql-1.0.0` in a terminal.

```install
uv tool install ./eql-1.0.0
```

This installs the `eql` executable directly. If you previously added an alias for `eql`, remove it from your shell profile and open a new terminal. If your shell cannot find the installed command, run `uv tool update-shell` and open a new terminal.

## First run

```sh
eql --version
eql doctor
eql demo
```

The demo runs offline without an API key or a model. Look for **5/5 cases passed** and the path to a Markdown report. New projects save their reports under `.eql/`. Existing projects with only a `.discovery/` directory continue using it.

## Python environment

If you prefer pip, start in the same parent folder.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ./eql-1.0.0
eql doctor
```

## Run from source

You can also use the launcher directly. Many guides assume this working directory.

```sh
cd eql-1.0.0
./eql doctor
./eql demo
```

## Optional tools

- Install [local models](/docs/models) for campaigns.
- Set up [Lean](/docs/verification) for formal proof checks.
- Install Rust for native scoring comparisons.
- In a Python environment, add table, database and cloud drivers with `python -m pip install './eql-1.0.0[tables,databases,cloud]'` from the parent directory. Select only the groups you need.

## Portable skill

The extracted source includes `.agents/skills/eql/`. Copy that directory into another project's `.agents/skills/` to use the [research skill](/docs/skill) there. Keep its scripts and visual assets together.
