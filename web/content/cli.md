These commands use the [installed eql CLI](/docs/installation). Run `eql` with no arguments to list common tasks. Use `--help` on a command to inspect its options.

Run `eql menu` to search common commands. Type `demo` to filter the list, use ↑ and ↓ to move, and press Enter to run a command or Esc to close the menu.

## First run

```sh
eql --version
eql doctor
eql demo
```

The [demo](/docs/lab) uses a small simulated instrument. No model or account is required.

## Interactive research sessions


Use `eql chat` for a keyboard-driven notebook. Starting a session requires no model or network connection. Type `/` and press Tab to complete a command, or filter the list with `/help mod`.

```text
/fit 4 2 6 16 32
/details
/fit 4 2 6 17 32
/chart 3 6 9 12
/demo
/history
/exit
```

`/models` lists local Ollama models. Select one with `/model NAME` or launch with `eql chat --model NAME`. Ask in plain language to include up to six recent exchanges as context. For a fresh independent investigation, use `/team QUESTION`. Two researchers work in parallel, then two reviewers and a synthesizer. Watch each checkpoint and inspect the latest team with `/agents`. Use `/details 1` to expand the first result. Treat model answers as unverified.

`/usage` shows reported tokens and elapsed turn time. The API charge is zero for local inference. A plus sign after the token count means usage is incomplete. Team campaigns also appear in `eql usage`. Standalone chat messages are counted within the chat session only.

Each completed turn saves the session in the current project's private, unencrypted state directory. Use `/new` for a fresh session or `/sessions` and `/resume 1` to switch. Outside chat, use `eql chat --list` and `eql chat --resume 1`. A team investigation also creates a separate SQLite notebook. Interrupt a team once to pause after the current batch. The notebook contains the saved checkpoints.

## Research

```sh
eql prior-art "All finite forests are bipartite."
eql investigate "Does n² always exceed n?" --swarm adaptive --plan
eql benchmark teams
```

The first command sends a [literature query](/docs/papers). The other two print plans without generating answers.

## Notebooks

Replace `study.sqlite` with a notebook path from your run.

```sh
eql study.sqlite report
eql study.sqlite health
eql study.sqlite backup study.dbackup
eql restore study.dbackup new.sqlite
```

Use a new destination for backups and restores. See [recovery](/docs/recovery) for limitations.

## Agents and usage

```sh
eql agents
eql agent A1 --full
eql usage --full
```

Use an ID from your own agent list. The [usage guide](/docs/usage) explains how missing token counts and costs are handled.

## Data and experiments

```sh
eql data --help
eql explore examples/measurements.csv --budget 1
eql benchmark --suite rediscovery
```

Run the second command in the extracted source directory or supply your own [dataset](/docs/data).
