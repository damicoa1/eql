eql is a local research assistant for your terminal. Test a conjecture, search earlier papers and save the evidence in a notebook you can reopen with `eql`.

## Try it in your browser

Open the [equation lab](/try) and paste this command.

```sh
eql fit 4 2 6 16 32
```

The lab fits a quadratic to the first three values, checks it against the last two and predicts **54** for the next value. Change 16 to 17 to see the rule fail. This browser exercise runs entirely on your device.

## Start eql

[Install the open-source CLI](/docs/installation) to run experiments locally.

Open a project and check your installation. The command `eql --version` should print `eql 1.0.0`.

```sh
cd path/to/project
eql doctor
```

Run **eql demo** to recover five hidden equations. The lab starts with six measurements per equation. When more than one rule fits, it picks a new input where the predictions disagree. It checks the result against ten unseen inputs.

```sh
eql demo
```

Open the report printed by the command to inspect the measurements, candidate rules and predictions.

## Things to know

- Python 3.11 or later on macOS or Linux is required. The demo works offline.
- eql keeps project data under `.eql/`. Run commands from the same project directory to reuse its history.
- Paper searches send queries to external services. Review the [privacy guide](/privacy) before using private data.
- Run examples that reference files under `examples/` from the extracted source folder.

## Run one investigation

With a [local model](/docs/models) installed, you can ask several agents to challenge a claim.

```sh
eql setup
eql investigate "Is every sum of two odd numbers divisible by four?" --model qwen2.5-coder:14b --database sums.sqlite --steps 1
```

Substitute a model listed by `setup`. The first step saves a checkpoint. Inspect its evidence before drawing a conclusion.

## Resume

```sh
eql sums.sqlite status
eql sums.sqlite resume 1 --usage full
eql sums.sqlite report
```

Use the campaign number shown by `status`. Read about [campaign budgets](/docs/campaigns#bound-compute-and-pause-safely) and [notebook recovery](/docs/recovery).
