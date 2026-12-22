# eql

Investigate a scientific question in Codex and keep the evidence across sessions. The [eql skill](.agents/skills/eql/SKILL.md) guides an investigation from a first conjecture through competing explanations, adversarial review and independent checks. A Python notebook records the work in SQLite.

## eql 1.0 quick start

Use macOS or Linux with Python 3.11 or newer, SQLite and XML support. Run `./eql` for a short overview or `./eql --help` for the full reference.

Open `./eql menu` to browse common commands. Type to filter, use ↑ and ↓ to move, press Enter to run the highlighted command, or Esc to leave. The menu shows a plain list when piped. Set `NO_COLOR=1` for unstyled command output.

From the source directory, try a complete offline experiment before configuring anything.

```sh
./eql doctor
./eql demo
```

The demo recovers five hidden equations and tests each against ten unseen inputs. Open the printed report path to inspect the measurements. The experiment writes to `.eql/` in your current directory. It needs no model, API key or internet connection.

To use `eql` from any project, run `uv tool install .` from the source directory. Alternatively, use a virtual environment and install the source or the downloaded wheel.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
eql --version
eql doctor --json
```

For a wheel, replace the dot with the path to `eql_cli-1.0.0-py3-none-any.whl`. From source, request optional dependencies with `python -m pip install '.[tables,databases,cloud]'`. Pick only the groups you use. Run the installed command inside the environment. The examples below use the source launcher `./eql`.

- **Agents** use a local Ollama service. Run `eql doctor --ollama` to check connectivity or `eql setup` to list installed models. A detected binary alone doesn't establish readiness.
- **Portable skill** users can extract `eql-skill-1.0.0.zip` under a project's `.agents/skills/` and run `python3 .agents/skills/eql/scripts/eql.py doctor`. Keep the entire skill directory together. The source already includes it.
- **Optional tools** include [Lean for proof verification](#verify-a-theorem) and Rust for native comparisons. See [local release checks](RELEASE.md) for measured results and packaging instructions.

### Interactive research sessions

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

### Compare a solo model with a research team

Phase 25 measures whether extra agents help on the same questions. Previewing a plan makes no model calls. Choose an installed model and explicitly start the run. The last two commands assume the first saved benchmark in this directory.

```sh
./eql benchmark teams
./eql benchmark teams --run --model qwen2.5-coder:14b --cases P1,P3,C2,D3 --steps 4
./eql benchmark teams --show 1 --json
./eql benchmark teams --resume 1
```

Each case gets one solo answer and a separate team answer from the same model. Two to four independent advisers send suggestions to the team coordinator. Solo and team go first on alternate cases. Answer keys stay outside the prompts. Change the adviser count with `--researchers 3`. Four prediction problems (P1–P4) are the default. R1–R4, C1–C4 and D1–D4 add reasoning, counterexample and experimental design questions.

Each case uses the adviser count plus two calls. `--max-calls` caps the plan at 40 or fewer. `--steps` limits new calls in this invocation. The per-call timeout defaults to 180 seconds and can go up to 600. A changed model digest blocks resumption. Invalid responses pause the run with a nonzero exit. Resuming skips reserved calls, including interrupted ones. Inspect the saved run even if it finishes with incomplete pairs.

Compare correct answers, cases rescued or lost, elapsed generation time and reported tokens. Only complete pairs count toward accuracy. Costs include **all** attempts, with missing measurements flagged. Local API charges exclude electricity and hardware. Team runs have more compute, and this small fixed suite cannot establish a general advantage. Benchmark records live separately in `.eql/team-benchmarks/`. Use `--show` for their usage. Campaign totals remain under `eql usage`.

### Check and recover a notebook

Phase 26 adds offline integrity checks and consistent SQLite snapshots. Choose an existing eql notebook and new destinations.

```sh
./eql study.sqlite health
./eql study.sqlite backup study.dbackup
./eql restore study.dbackup recovered.sqlite
./eql recovered.sqlite health --json
```

Health checks cover SQLite integrity, foreign keys, attachment digests, campaign assignments and replay of recorded exploration and experiment-loop checks where present. If a coordinator is active, backup exits with an error. Pause the run and retry. Restore validates the archive and notebook before publishing a new file. Existing destinations are preserved. Use a local filesystem supporting hard links. The notebook size limit is 2 GiB.

Keep notebooks, reports and backups private. A backup contains one notebook, including embedded evidence and any saved prompts or data samples. Separately preserve any needed external files, data catalogs, model installations, project memory, benchmark history and linked notebooks. The checksum detects corruption. Archives are unencrypted and unauthenticated. Restore only trusted files. Structural checks cannot establish scientific validity.

Paper searches may send queries to external providers. Remote data connectors contact the selected service. Review the relevant command and dataset permissions before using private material. The offline demo, default doctor and notebook checks require no such access.

## Existing projects

The installed command is `eql`. If you previously defined an alias for it, remove that line from your shell profile and open a fresh terminal.

New projects use `.eql/`. For projects with only a legacy `.discovery/` directory, eql keeps using that directory so existing notebooks, data catalogs and checkpoints remain in place. If both directories exist, `.eql/` takes precedence. Use your existing notebook path for a resume. Keep both directories private. Older environment variables with the `DISCOVERY_` prefix still work when the equivalent `EQL_` variable is unset. Previously exported notebook backups and lemma libraries remain readable.

## Quick start for agents

eql uses its own Python coordinator, SQLite records and local Ollama models. Its optional swarm, monitoring and evaluation commands run without a hosted orchestration service. To see existing work, run `./eql usage`. Reports work offline without starting a model.

```sh
./eql setup
./eql investigate "Is every sum of two odd numbers divisible by four?" --model qwen2.5-coder:14b --swarm auto --usage
./eql agents
./eql agent A1 --full
./eql usage --full
```

Choose an installed model listed by `setup`. To save a default for this project, run `./eql setup --model NAME`. The explicit `--model` option takes precedence over `EQL_MODEL`, then the local default in `.eql/agent-model`. Setup lists models without downloading them or changing settings unless you supply a name. See [research campaigns](#run-a-research-campaign) for team and budget controls.

### Optional research evolution

Phase 24 adds multiple generations to [research tournaments](#optional-research-tournaments). Use `--generations 2` through `--generations 6` with `--tournament` on `investigate`, notebook `run` or `explore`. Omitting the flag keeps the one-round tournament. The agents revise hypotheses within a single campaign. Model weights and project defaults stay unchanged.

Preview a three-generation budget, then pause after the first round and inspect its lineage.

```sh
./eql investigate "∀ n : Nat, n * n ≤ 225" --tournament 2 --generations 3 --patience 1 --max-calls 21 --plan
./eql investigate "∀ n : Nat, n * n ≤ 225" --tournament 2 --generations 3 --patience 1 --max-calls 21 --database rounds.sqlite --steps 6
./eql rounds.sqlite standings
./eql rounds.sqlite resume 1 --usage full
./eql rounds.sqlite agent G2-B1 --full
./eql rounds.sqlite logs --agent G1-R2
```

Each generation repeats drafting, submission and rival review. G2-B1 is team 1's submission agent in generation 2. New drafts get the team's retained entry, the latest attempt and a leading strategy from the previous rounds when available. The coordinator includes the objections attached to those entries and removes duplicate excerpts. Teams cannot see competing drafts from the current generation before submissions close.

| Problem | What carries forward |
| --- | --- |
| Arithmetic | Local evaluation checks the submitted integer bindings. Each team retains its smallest valid counterexample by sum of absolute input values. This is a search preference. It establishes no global minimum. |
| Predictions | The first round assigns frozen predictions from the existing exploration. Later rounds can switch to another frozen prediction with the same target and usable training rows. Selection uses leave-one-out training gain. Only after the last round are retained nominations scored against the saved withheld results. |
| Other questions | Teams revise their own previous ideas using rival objections. The coordinator declares no winner without a measurable test. |

An improvement replaces a team's retained entry. Equal scores preserve the earlier entry. Teams can share a leading strategy without its becoming evidence. Repeated predictions use the same observations. A tournament does not train a new predictor or supply independent replication.

**Stopping and cost controls**

- `--patience N` stops after N consecutive rounds without improvement to the best score in any comparable group. A first qualifying entry counts as an improvement.
- `--stop-on-result` stops after the first round with a team-submitted counterexample or eligible training nomination. A nomination may still fail the final withheld check.
- One round uses 3 × teams calls. Add one synthesis and any optional red-team roles once for the entire campaign. Two teams over three generations need 19 calls before retries, or 22 with a standard red team. The default allows two extra attempts up to the existing 40-call ceiling. `--max-calls` counts retries and interruptions. The initial limit must fund at least two rounds. eql checks the remaining budget before each new round and reserves the shared calls. Failures during a round can still exhaust the limit.
- `--max-output-tokens N` imposes a conservative ceiling. Each attempt reserves the full `--tokens` allowance, default 512. Unused capacity stays reserved. For example, 7,680 output tokens at 512 per call allow at most 15 attempts. Input tokens are counted separately. Local API charges exclude machine costs.
- `standings --json` shows the generation history, source entries, scores, stop reason and costs. Per-generation costs exclude shared final calls. The team and generation tables are two views of the same usage.

### Optional research tournaments

Phase 23 lets two to five teams investigate the same question under one call limit. Add `--tournament` for three teams or specify the count. Omit it to keep the usual campaign. Preview the matchups without generating responses or creating a notebook.

```sh
./eql investigate "∀ n : Nat, n * n ≤ 100" --tournament 2 --max-calls 7 --plan
./eql investigate "∀ n : Nat, n * n ≤ 100" --tournament 2 --max-calls 7 --database square.sqlite
./eql square.sqlite standings
./eql square.sqlite agent B1 --full
./eql square.sqlite logs --agent R2
```

Each team works in separate local conversations. In T1, A1 drafts a hypothesis and B1 checks the draft and submits a test. Only after all submissions are saved does R1 challenge T2. The last team challenges T1. The coordinator receives the advancing entries, measured results and every rival objection. If none qualify, it compares unresolved ideas and proposes a next test. Reviews and ratings have no weight in advancement.

**Try a prediction contest** with two predictors that look promising in training. The first tracks the outcome on the withheld rows. The second fails.

```sh
./eql explore examples/exploration.csv --output reading --tournament 2 --database reading.sqlite --usage full
./eql reading.sqlite standings --json
./eql reading.sqlite run --tournament 2 --swarm adaptive --red-team light --max-calls 8
./eql reading.sqlite standings 2
```

| Question | How entries advance |
| --- | --- |
| Supported integer comparison | Every submission that falsifies the displayed target under local evaluation advances. An independent sample can flag counterexamples without giving credit to any team. Check the translation. Finite samples cannot prove a universal claim. |
| Dataset exploration | The coordinator replays saved checks and assigns frozen predictions in training order, cycling if necessary. Teams see training summaries and may submit their assigned prediction or abstain. Only predictions meeting the original threshold qualify. For matching targets and withheld rows, the best relative reduction in RMSE against the training mean advances, including ties. When supported predictions cover different targets or rows, they advance without a ranking. |
| Other questions | The tournament remains unresolved. Team arguments and the coordinator's answer are provisional. |

Read **Computed result** for the outcome of the checked test. The coordinator's commentary can disagree with it. The prediction contest evaluates the assigned formulas. The agents' explanations remain unverified. Repeated nominations of the same prediction share the same evidence. Withheld results stay out of team prompts through peer review. Dataset tournaments exclude `--memory` to avoid leaking saved results. Reusing a split is exploratory. Use fresh observations for replication.

**Controls and costs**

- Use `--tournament N` on `investigate`, notebook `run` or `explore`. Use `run --hypothesis 1 --tournament 2` for a recorded hypothesis. Each new run has its own budget.
- Plan for 3 × N + 1 calls, plus one per optional [red team](#optional-red-team) role. The default `--max-calls` allows two extra attempts. Retries and interruptions count. Use `--steps` to pause and `./eql NOTEBOOK resume` to continue. Inspect the saved standings offline with `standings [CAMPAIGN]`, `status`, or `report`.
- Use `--model NAME` for research and synthesis and `--review-model NAME` for submissions and rival challenges. Without a configured model, tournaments choose an eligible local installation, preferring a coder model. Separate conversations using one model can share mistakes.
- Add `--swarm adaptive` for optional role and model selection. Tournaments fix the team count. Omit `--agents`, `--swarm auto` and numeric `--swarm` values. Use `--usage full` for the per-agent breakdown. The shared line covers synthesis and optional red-team calls.

### Optional red team

Phase 22 adds `--red-team` to `investigate`, notebook `run`, `explore` and `research`. Start with a preview, then run the same plan by dropping `--plan`.

```sh
./eql investigate "Is the sum of two odd integers always divisible by four?" --swarm adaptive --red-team --max-calls 8 --plan
./eql investigate "Is the sum of two odd integers always divisible by four?" --swarm adaptive --red-team --max-calls 8 --database parity.sqlite --usage full
./eql parity.sqlite agent RT1 --full
./eql parity.sqlite logs --agent RT3
./eql parity.sqlite red-team --checks-only
```

| Option | Extra roles | What they test |
| --- | ---: | --- |
| `--red-team light` | 1 | Falsification searches for a concrete counterexample. |
| `--red-team` or `--red-team standard` | 3 | Adds a check of assumptions and an independent attempt to reconstruct the result. |
| `--red-team deep` | 5 | Adds a rival explanation and a robustness audit. |

After ordinary reviews and any team expansion, each challenger gets a separate conversation. Reproduction works from the problem and recorded checks without seeing proposals. Other challengers get short proposal excerpts. None sees the current referees' or other challengers' opinions. The coordinator receives the objections and computed checks for synthesis. Each RT number links to the same task in `agents`, `logs`, `rate` and usage reports. The same model can repeat an error across roles. Choose a distinct installed model with `--red-team-model NAME`.

**Budget.** For K challengers, the minimum `--max-calls` is 2 × researchers + 1 + K for fixed teams and 5 + K for expanding teams. Expansion reserves the K challenges and synthesis. The overall limit includes retries. Set `--red-team-calls N` to cap challenger attempts within that budget, default K + 1. Use `--steps` and notebook `resume` to pause and continue with the saved limits. Local Ollama usage reports $0 in API charges and records tokens and call time separately.

**Existing notebooks.** Run `./eql parity.sqlite red-team --campaign 1 --intensity deep --model NAME --max-calls 5` to challenge C1 in a new campaign without repeating its research or synthesis. Use `--hypothesis 1` instead to focus on H1, or omit both selectors for the notebook question. This also works after `loop`. In `research`, the red team runs as a separate campaign before the novelty summary. Its attempt cap is independent of the optional five-call research panel.

**Reading the result.** The report separates model opinions from local calculations. For supported integer comparisons the checker samples inputs and evaluates proposed bindings against the displayed target. In the example, `a=0, b=0` represents the two odd integers 1 and 1. Their sum leaves remainder 2 modulo 4. Check that the translation matches your claim. A finite search with no counterexample cannot prove it. Unsupported prose still needs independent verification.

Use `red-team --checks-only --json` for a read-only check without a model. This tests the selected question or hypothesis and replays applicable saved exploration, experiment loop and evolution results. When a loop has a final error score, a second calculation checks the frozen model and training-mean baseline using decimal arithmetic. Replay uses the original data. Replication on fresh observations remains a separate step. Neither a clean review nor an objection changes the evidence ledger or formal verdict.

### Agent evaluation lab

Phase 21 gives installed local models the same 12 short scientific challenges. Each call sees one question and a fixed response format. Local Python code checks the answers. No campaign, private notebook content, literature search or judge model is needed. This is a small test of direct answers with a 256-token output limit. It cannot establish general research ability.

```sh
./eql setup
./eql eval run --model qwen2.5-coder:14b
./eql eval
./eql eval show B1
```

Substitute an installed model name and the printed B number. Omit `--model` to use your configured default. To test the model assigned to a specific researcher, referee or coordinator, use `./eql eval run --database "$db" --campaign 1 --agent R1`. eql checks that the installed model digest matches the saved assignment. It tests that model with the standard prompt, leaving the original notebook and role instructions out of the test.

| Command | Purpose |
|---|---|
| `./eql eval run --model NAME --steps 3` | Start a new scorecard and pause after three challenges |
| `./eql eval resume B1` | Continue from the saved checkpoint with the same model |
| `./eql eval show B1 --json` | Regrade offline and inspect each question, accepted answers, response, confidence, latency and token counts |
| `./eql eval compare B1 B2` | Compare completed runs on the same suite |
| `./eql eval usage --rates 2 10` | Total evaluation usage with illustrative USD prices per million input and output tokens |
| `./eql eval use B1` | Enable the scorecard for future adaptive selections in this project |
| `./eql eval disable B1` | Stop using it and preserve the report |

**Reading the scores.** Four reasoning tasks require exact numeric answers. Four counterexample tasks accept any valid witness in a finite domain, or zero when the claim holds throughout. The report separates witnesses found from true claims recognized, so answering zero repeatedly is easy to spot. Four experiment design tasks test randomization, leakage, discriminating measurements and independent validation. Higher accuracy is better. The confidence gap is mean stated confidence minus accuracy on valid replies, shown in percentage points. A positive gap indicates overconfidence on this sample. The Brier score averages squared differences between stated probabilities and actual correctness. Lower is better. Four questions per domain offer limited precision, and repeated exposure to fixed questions can inflate results.

**Budgets and recovery.** A run allows one generation per challenge with a 180-second socket timeout per request by default. Set `--timeout` from 1 to 600 seconds. A failed request pauses further calls. A reserved attempt is never sent twice. Missing, invalid or truncated replies count against accuracy and are excluded from confidence calculations. Only runs with all 12 valid responses can be compared or enabled. Start a new run after fixing an incomplete evaluation. Use `--json` with any evaluation command. The local catalog at `.eql/evaluations/catalog` is separate from campaign usage, scientific evidence and memory. Local API charges are zero. Hardware costs are excluded.

**Using scores.** Evaluation alone leaves routing unchanged. Enable one scorecard per installed model digest with `eval use`, then preview `./eql investigate "Question" --swarm adaptive --plan`. A newer selection for the same digest replaces the previous one. Fixed teams and `--swarm auto` ignore scorecards. The adaptive planner uses reasoning for general researchers, counterexamples for skeptics and general referees, design for dataset panels and experiment loops, and overall accuracy for synthesis. It blends 65% domain accuracy with 35% overall accuracy, then adds `0.5 × (blended accuracy − 0.5) + 0.1 × (0.25 − Brier)` to the existing ranking score. This heuristic gives unevaluated models a neutral adjustment. They can outrank models with weak scores. The preview labels that situation. Only aggregate results enter scheduling. New ratings or evaluation changes do not alter a frozen plan.

### Optional adaptive agent selection

Phase 20 adds `--swarm adaptive`. Preview the assignments, local models and output limits first. The preview checks the local Ollama inventory and reads saved performance without generating a response or creating a notebook.

```sh
./eql investigate "Is every odd integer a sum of three squares?" --swarm adaptive --plan
./eql investigate "Is every odd integer a sum of three squares?" --swarm adaptive --max-calls 7 --usage full
```

| Mode | How the team forms |
|---|---|
| Default or `--agents N` | Fixed roster, three researchers by default |
| `--swarm auto` | Starts with two standard roles, then adds specialists in response to objections |
| `--swarm adaptive` | Selects roles for the problem, ranks local models separately for each assignment and adapts to objections within budget |

Only `adaptive` uses agent history and enabled [evaluation scorecards](#agent-evaluation-lab) for scheduling. It reads the studies you explicitly saved with `memory add`. Findings from previous studies enter prompts only when you separately request `--memory`. Both flags can be combined.

**Choosing roles.** On `investigate` and notebook `run`, eql starts with a specialist and a skeptic. Keywords from the question and target favor relevant roles, such as Invariants for parity or Constructive for an algorithm. A challenged or unresolved review can trigger another specialist and referee if at least three calls remain, including one for synthesis. Five initial calls cover two researchers, two reviewers and the coordinator. Use `--agents N` for the researcher ceiling and `--max-calls N` for the total attempt ceiling, including retries.

**Selecting models.** For each role and stage, the selector considers saved assignments with the same installed model digest. Its heuristic gives the most weight to usefulness ratings, then completions and failures. Recorded time and token use break close ties. Small samples have less influence. Missing measurements earn no efficiency bonus. Reviewer agreement earns no credit. Completing a task says nothing about whether its conclusion is true.

When scores tie, the selector favors the configured default, then a local model with “coder” in its name, then alphabetical order. Set `--model NAME` to pin the team or `--review-model NAME` to pin just the reviewers. With both flags, the review model takes precedence for reviews. No models are downloaded. Use an installed model that supports structured responses.

**Budgeting and inspection.** After at least three successful single-attempt assignments with complete token counts and no failures for that role, stage and digest, eql can reduce the output allowance to 1.5 times the previous peak, rounded up to 64 tokens with a 256-token floor. Your `--tokens` ceiling always wins. `--plan --json` includes the scores for potential specialists. The actual plan is frozen when the campaign starts. Check `"$db" status --json`, `"$db" agents --full` or `"$db" logs` for the saved decisions and usage. Resume uses that plan even if you change ratings later. A changed model digest blocks reuse.

**Other commands.** Use `explore FILE --swarm adaptive` to preserve independent Patterns and Anomalies assignments while selecting their models and later specialists. `loop FILE --swarm adaptive` selects a planner and reviewer using past loop assignment metrics and any enabled design scores. It preserves the numerical checks and withheld-data rules. `research "Question" --offline --swarm adaptive` selects a team if the investigation reaches its five-call fallback panel. The panel has its own budget, separate from other investigation stages.

### Inspect agents and costs

| Command | What it shows |
|---|---|
| `./eql usage` | Brief campaign totals under the current project's `.eql/` |
| `./eql usage --full` | Model breakdown, campaigns, individual assignments, ratings and budgets |
| `./eql usage --full --json` | Structured report suitable for dashboards or comparisons |
| `./eql usage --rates 2 10` | Hypothetical cost at $2 per million input tokens and $10 per million output tokens |
| `./eql agents --watch` | Latest team and progress, refreshed every two seconds while running. Ctrl-C leaves the campaign running |
| `./eql agent A1` | Assignment, model, output allowance, socket timeout, usage, feedback and timeline |
| `./eql logs` | Chronological starts, outcomes, retries, ratings and specialist assignments |
| `./eql logs --agent R1 --full` | One referee's history including the recorded response |

Add `--usage` or `--usage full` to `investigate`, notebook `run`, `resume` or `status` for an inline summary. Existing commands keep their original output when you omit it. Inspection commands accept `--brief` (default), `--full` or `--json`. Full logs contain model output. Private notes can appear in full usage reports.

The workspace scan reads local `.sqlite`, `.sqlite3` and `.db` notebooks. Identical campaign snapshots count once. Divergent copies count separately, including any shared early calls. Unreadable files are flagged. Team and log commands select the most recently created campaign by default. To pin a run or include a notebook outside that folder, use `./eql usage --database "$db" --campaign 1` or `./eql "$db" agents --campaign 1`.

**Accounting scope.** Totals cover recorded agent campaigns, including research panels created by `research`. Standalone proof, literature, translation and other model calls outside the campaign ledger are excluded. Input and output tokens come from model responses. Failed attempts count toward the call budget. Missing usage is flagged and disables cost estimates for that subtotal. Active time counts overlapping call intervals once and excludes pauses. Summed call time includes parallel work. Timing is measured from reservation to checkpoint, with second precision in older notebooks. Unfinished or interrupted work has no reliable duration. Local Ollama has no external API charge. Hardware and electricity costs are excluded. `--rates` applies the same illustrative USD prices to every model in the report and never changes routing or billing.

### Evaluate individual contributions

Within each campaign, `A1` is the first researcher, `R1` is its independent referee and `S1` synthesizes the results. A retry belongs to the same assignment. Review labels describe the referee's assessment of a proposal. To add your own usefulness rating, choose a completed assignment in an explicit notebook.

```sh
./eql "$db" rate A1 4 --campaign 1 --note "Suggested a useful test but missed a boundary case."
./eql "$db" agent A1 --campaign 1 --full
```

Scores range from 1 to 5. Add `--evidence 1` to link an existing E1. Each rating preserves the previous ones. These notes stay out of model prompts and the standard evidence report. Record a scientific finding separately with `check`.

## Remember earlier investigations

Phase 19 adds optional scientific memory. Choose which notebooks to save with `memory add`. Add `--memory` to a new investigation to read that collection. Both operations work locally, without additional packages, API keys or a background indexer.

Try this offline example. The first run checks five candidates and pauses **before** touching the withheld rows. The second has room for just two training checks and one final test.

```sh
db=.eql/memory-demo/training.sqlite
./eql loop examples/loop.csv --output y --budget 6 --steps 5 --database "$db"
./eql memory add "$db"
./eql memory search --effect challenges
./eql loop examples/loop.csv --output y --budget 3 --memory
```

The first run finds a useful line using `v` and a stronger additive model using `x` and `v`. Memory brings those candidates forward in the second run. eql refits both models before making a selection. Only the second run should perform validation in this example. Use new test rows if you have already used these outcomes to guide decisions.

| Command | Purpose |
|---|---|
| `./eql memory` | List saved studies, outcome counts and snapshot fingerprints |
| `./eql memory add "$db"` | Save a trusted notebook or refresh it after more checks or ratings |
| `./eql memory search "quadratic" --effect challenges` | Find earlier negative results, with methods and findings |
| `./eql memory show M1` | Inspect a study, its source, evidence, reviews and assignments |
| `./eql memory agents` | Compare saved agent histories by role, stage, model and model digest |
| `./eql memory forget M1` | Remove a study from future recall while preserving its notebook |

Use the M number printed by `add`. All commands accept `--json`. Search ranks matching words in questions, scope, claims, approaches, methods and findings. Use `--limit N` for 1–100 results. Effects include `supports`, `challenges`, `inconclusive`, `untested` and `unverified`. A challenge can be a missed threshold. A refutation appears separately as a notebook review and is shown only while that review covers the latest check for its hypothesis.

### What future runs can use

- **Local teams** can use `investigate "Question" --memory`, `"$db" run --memory` or `explore FILE --swarm auto --memory`. They receive up to four matching excerpts from other notebooks. A reference such as `M1/E3` identifies check E3 in study M1. H denotes an untested hypothesis, X an evolutionary experiment and C a coordinator's unverified suggestion for a next test. Earlier work consumes no checks. Confirm it independently and check whether the assumptions still apply.
- **Coordinated research** with `./eql research "Question" --memory --offline` includes the matches in the report and passes them to a local panel if one is needed. Public literature queries never use these excerpts. Without `--offline`, the usual public search rules for the original question still apply.
- **Experiment loops** use a separate selection rule. Only replayed training scores with identical complete training values, row order, predictor names and order, target and gain threshold qualify. The built-in planner tries qualifying candidates first, then untried alternatives, then earlier misses. Eligibility rules and the current budget still apply. An optional AI planner sees scores only for eligible menu entries. No prior final test, agent text or raw rows enter this channel. With no match, the standard menu applies.
- **Agent history** includes attempted assignments, completions, failed calls, recorded tokens, summed call time, API charges, referee judgments and the latest usefulness rating per assignment. Missing usage and time are flagged. Use `memory show M1 --json` to inspect individual assignments. Ratings stay out of prompts. They can guide selection only with [adaptive mode](#optional-adaptive-agent-selection).

### Privacy and reproducibility

The private SQLite catalog lives in `.eql/memory/catalog` under the working directory. It keeps local source paths, snapshot checksums and selected notebook text and metrics. It omits source annotations, attachments, sample tables, full agent responses and private rating notes. Review free text before saving it. Selected text can reach local models and appear in downstream reports. Import replays loop and exploration checks and completed evolutionary runs. Other notebook claims retain their recorded status.

Identical snapshots count once. Re-adding the same source updates its entry. Separate snapshots with shared history can include overlapping calls. Saved entries remain available if the source moves or goes offline. A run freezes its own excerpts or training hints when it starts. Refreshing or forgetting memory leaves those earlier notebooks and exports intact. Resume and replay use the frozen context.

## Run an autonomous experiment loop

Use `loop` when you want each training result to inform the next experiment. Use [explore](#explore-a-dataset) for a broader screen of patterns and unusual observations. Start with the [synthetic two-input example](examples/loop.csv), which has 48 training rows and 12 withheld rows.

```sh
./eql loop examples/loop.csv --output y --budget 6
```

The default runs locally with a built-in planner and numerical checks. To let local AI agents propose and challenge each experiment, add `--swarm auto` or choose an installed Ollama model with `--model NAME`. This example starts a new notebook, runs two training rounds and pauses.

```sh
db=.eql/loop-demo/notebook.sqlite
./eql loop examples/loop.csv --output y --swarm auto --budget 4 --max-calls 6 --steps 2 --database "$db" --usage
./eql "$db" loop
./eql "$db" loop --resume --usage
./eql "$db" loop --replay
./eql "$db" logs --full
./eql "$db" report
```

Choose a fresh notebook path for each new run. Use a local file, folder or `@dataset:version`. Register a remote source first with `data add`. Specify `--columns x,v,y` to select up to 12 columns, including the output. The default target is the last eligible numeric column. Specify `--output` when the target matters. The loop uses the same [sampling limits and split rules as exploration](#how-the-checks-work). Plan the split before starting, especially for grouped, time-dependent or sorted data. Use a fresh holdout for a new study after looking at any prior test outcomes.

### How the loop makes decisions

1. The planner starts with single-input lines. Once a predictor has been tested, the planner can try its quadratic or combine it with a second predictor in an additive model. Each round offers up to eight untried candidates. The planner selects one of these IDs. eql executes only its built-in numerical routines.
2. The evaluator uses at least nine distinct, complete training rows across the eligible inputs and target. It divides them into three contiguous blocks. Each block is predicted from the other two using a fresh fit, scaling and training mean. Each test compares root mean squared error against that mean baseline. These blocks do not simulate a forward-only forecast.
3. The reviewer can prioritize a different predictor, curvature or a combination. The next planner sees the recent results and critiques. A model must meet the gain threshold both overall and in at least two of the three blocks to qualify. The numerical evaluator makes that decision independently of the reviewer's opinion.
4. The loop freezes a qualifying model when the training budget runs out or the candidate menu is exhausted. It prefers fewer terms within one percentage point of the best qualifying gain. With no qualifying model, the loop stops without testing the withheld rows.
5. eql tests the frozen model once against the full training mean. It excludes incomplete or repeated predictor/target tuples. A disappointing result stays in the notebook. Further training on that run is closed.

| Control | Meaning |
|---|---|
| `--budget 5` | Maximum numerical evidence records, from 2 to 20. One is reserved for the final test |
| `--min-gain 0.2` | Required relative reduction in RMSE, default 20% |
| `--min-test 3` | Minimum usable withheld observations. Fewer give an inconclusive result |
| `--max-calls 6` | Separate cap on AI calls. Each funded training round needs a planner and a reviewer. An odd spare call stays unused |
| `--tokens 384 --timeout 180` | Per-call output limit and socket timeout in seconds |
| `--review-model NAME` | Optional separate installed referee model |
| `--steps 1` | Advance by one numerical check. On a saved run, use `loop --resume --steps 1` |

Agents see column labels, training counts, candidate descriptions, and training metrics and critiques. Raw rows and withheld results stay out of their prompts. An invalid or interrupted response consumes its reserved attempt. The built-in rule supplies the missing decision, which the report flags. The ledger records calls under A1 and R1 for the first round, A2 and R2 for the next, and so on. `agents`, `agent`, `logs`, `rate` and `usage` use the existing campaign commands. Agent text is unverified.

The private SQLite notebook retains the bounded sample and decisions. `loop --replay` recomputes the recorded path offline, including the final evaluation if already performed. It verifies stored evidence without creating new checks or contacting a model. `export` includes a Markdown report and `loop.json` without the raw sample. Keep the notebook for replay. These results describe the selected sample and do not establish novelty or causality.

## Explore a dataset

Run `./eql explore examples/exploration.csv` for a local numerical investigation. The [synthetic example](examples/exploration.csv) contains a stable signal, a proxy that changes direction after training, and two unusual sensor readings. To add the optional AI panel, register the sample and run the following commands.

```sh
./eql data add examples/exploration.csv --name experiments
./eql explore @experiments --swarm auto --budget 5 --max-calls 7 --usage
```

The example produces five checks. E1 tests how well `signal` predicts `reading`. E2 shows how a promising proxy can fail on withheld data. E4 flags sensor observations in source rows 6 and 28, one in each split. Row IDs count data rows from 1, excluding the header. These checks demonstrate the workflow on synthetic data.

### Choose what to investigate

Pass a local file, folder or saved `@name:version`. Register remote files and tables first with [data add](#import-from-cloud-storage-and-databases). Use `--sheet` or `--table` to select a local sheet or SQLite table. For a focused check, specify a target and set thresholds before seeing any test results.

```sh
./eql explore @experiments:1 --columns signal,proxy,reading --output reading --min-gain 0.25 --min-test 6 --budget 2 --json
```

| Option | What it controls |
|---|---|
| `--budget 5` | Up to five numerical evidence records, adjustable from 1 to 20. Unused checks remain available in the notebook |
| `--min-gain 0.2` | A predictive model must reduce root mean squared error by at least 20% against the training mean. Choose a fraction greater than zero and at most one |
| `--min-test 3` | Minimum usable withheld count per check. Smaller counts yield an inconclusive result. A small test set provides limited evidence |
| `--columns x,y` | Select up to 12 columns. Without a target, earlier columns predict later ones. Specify `--output y` to compare other selected predictors against one target |
| `--swarm auto` | Start two local researchers with independent assignments. Add specialists for challenged or unresolved reviews within the call limit |
| `--swarm adaptive` | Use saved performance to choose models and prioritize additional specialists |
| `--max-calls 7` | Separate limit on local model attempts including reviews, retries and synthesis. Auto mode requires at least five calls and defaults to 13 with five allowed researchers |
| `--steps 2` | Pause the panel after two calls. Numerical checks are already saved |

Without `--swarm`, `--agents`, `--model` or `--review-model`, exploration runs without Ollama. The panel uses the configured [campaign model](#quick-start-for-agents). If none is set, exploration chooses an installed local model alphabetically, preferring names containing `coder`. Set `--model NAME` to choose explicitly. No model is downloaded. The initial pattern and anomaly researchers have separate briefs. Referees challenge their proposals and the coordinator summarizes the competing interpretations. The panel receives column names, aggregate statistics, example row IDs and a bounded summary of recorded checks. It cannot change any numerical result. Inspect E numbers before relying on any agent statement.

### Inspect and reproduce

Use the notebook path printed by the command. The last four commands below apply when a panel was started.

```sh
./eql "$db" explore --replay
./eql "$db" report
./eql "$db" export .eql/exploration-export
./eql "$db" agents
./eql "$db" logs --full
./eql "$db" usage --full
./eql "$db" resume 1
```

Each notebook holds a private numeric sample, the source fingerprint, settings, hypotheses and evidence. Replay checks the sample checksum and recomputes the numerical evidence without the source, registry or model. Export writes the summary to `exploration.json` alongside the report. Keep the SQLite notebook for replay. Model proposals remain unverified and are accounted for in the existing campaign ledger.

### How the checks work

- **Sampling.** A `split` column with `train` and `test` preserves an explicit split, up to 3,072 training and 1,024 test rows. Otherwise the explorer retains at most 4,096 rows, restores source order and reserves the last fifth rounded down or the requested minimum, whichever is larger. It samples by a hash of source row position, independently of measured values. Use a planned split for grouped observations, time series and database snapshots that have been sorted during import.
- **Screening.** Each eligible pair needs at least six complete numeric training rows and four distinct input values. Text, missing and invalid cells, booleans and magnitudes above 10⁴⁰ are excluded from numeric calculations. Automatic predictor selection skips common ID headers. The fitter compares a line and a quadratic using leave-one-out RMSE. It favors the line unless curvature reduces that error by at least 5%. It ranks qualifying candidates by improvement over the leave-one-out mean baseline and freezes the selection before evaluation.
- **Testing.** For predictions, repeated test pairs and exact matches to training pairs are excluded. The comparison uses a fixed training mean. Remaining checks test whether withheld values fall outside training quartiles extended by 1.5 interquartile ranges, prioritizing columns with the highest training flag rates. Flags need domain review. The result is exploratory, with no significance, causality or novelty determination. Use fresh independent data to confirm a selected pattern.

## Work with local data

Start with the [sample measurements](examples/measurements.csv). You can pass a file directly or register a version for reuse. Local files and saved snapshots work offline. You can also import from [GitHub](#import-from-github) or [cloud storage and databases](#import-from-cloud-storage-and-databases). All `data` commands support `--json` and run without model calls.

```sh
./eql data preview examples/measurements.csv --limit 5
./eql data validate examples/measurements.csv
./eql data add examples/measurements.csv --name measurements
./eql data profile @measurements
./eql lab run --data @measurements:1 --tolerance 0.05
```

| Command | Result |
|---|---|
| `./eql data` | List saved versions, local origins and short fingerprints |
| `./eql data inspect FILE` | Full row count, column types, missing and invalid values, SHA-256 |
| `./eql data preview FILE` | First five rows, adjustable from 1 to 100. Later rows may still contain errors |
| `./eql data profile FILE` | Numeric counts, range, mean and population standard deviation |
| `./eql data validate FILE` | Check missing or invalid values, mixed types and repeated rows. An issue or malformed input returns exit code 1 |
| `./eql data diff @measurements:1 FILE` | Compare fingerprints, row counts, columns, types and statistics |
| `./eql data usage` | Number of versions, unique snapshots and normalized storage bytes, excluding the catalog |

### Import from GitHub

Public repositories on GitHub.com need no setup. Browse a folder or paste a file link directly into `data add`. This example reads a small table from [Rdatasets](https://github.com/vincentarelbundock/Rdatasets).

```sh
./eql data github vincentarelbundock/Rdatasets/csv/datasets
./eql data add github://vincentarelbundock/Rdatasets/csv/datasets/women.csv --name github-women
./eql data preview @github-women
./eql data validate @github-women
./eql lab run --data @github-women:1 --inputs height --output weight --tolerance 2
```

- **Choose a revision.** The short form uses the default branch. Add `--ref main`, a tag or a full commit ID to select another revision. For a branch containing slashes use the short form with `--ref feature/data`. Standard `https://github.com/OWNER/REPO/blob/REF/path.csv` and `https://raw.githubusercontent.com/OWNER/REPO/REF/path.csv` links work without query parameters. Browse using `data github OWNER/REPO[/folder] --json` to get a pinned URL for each file.
- **Compare before saving.** Use a file link with `preview`, `inspect`, `profile`, `validate` or `diff`. Each fetch downloads the full file to temporary storage and verifies it. Only `add` registers it. Use `./eql data diff @github-women:1 github://vincentarelbundock/Rdatasets/csv/datasets/women.csv` to compare the saved version to the current default branch.
- **Reuse offline.** Pass the saved `@name:version` to `lab run`, `evolve fit` or `research --offline`. The catalog retains the pinned URL. Reports include the commit ID and normalized SHA-256. Importing a new commit creates a version even when the file is unchanged. Identical rows share storage.
- **Private access is optional.** Use a fine-grained token restricted to the intended repository with [Contents read access](https://docs.github.com/en/rest/git/trees#get-a-tree). Supply it through the `EQL_GITHUB_TOKEN` environment variable and add `--auth` to the command. Without that flag the connector sends no credentials. Keep the token out of commands, URLs and notebooks. Keep the catalog and exported rows private.
- **Scope.** eql reads one regular file at a time, up to 64 MiB and 16 path components. It uses read-only requests to GitHub's [Git trees](https://docs.github.com/en/rest/git/trees#get-a-tree) and [blobs](https://docs.github.com/en/rest/git/blobs#get-a-blob) APIs. It rejects redirects, symlinks, submodules, Git LFS pointers and incomplete directory listings. It never clones or runs repository code. The file format requirements below still apply. Use trusted sources for binary files.

### Import from cloud storage and databases

Run `./eql data setup` for driver availability or `./eql data setup supabase` for one connector. Setup prints an example and checks local packages without connecting. Driver availability says nothing about access to a specific source. The commands below use `uv` for one invocation. When a driver is already installed in your Python environment, start at `./eql`.

| Source | Browse with `data browse` | Import with `data add` | Access |
|---|---|---|---|
| Amazon S3 | `s3://bucket/prefix/` | `s3://bucket/path.csv` | Public by default. Add `--auth` to use AWS credentials |
| Google Cloud Storage | `gs://bucket/prefix/` | `gs://bucket/path.csv` | Public by default. Add `--auth` to use Google Application Default Credentials |
| BigQuery | `bigquery://project/dataset` | `bigquery://project/dataset/table` | Requires `--auth` and Google Application Default Credentials |
| PostgreSQL | `postgres://public` | `postgres://public/readings` | `EQL_POSTGRES_URL` |
| MySQL | `mysql://lab` | `mysql://lab/readings` | `EQL_MYSQL_URL`, with the same database name |
| Supabase Postgres | `supabase://public` | `supabase://public/readings` | `EQL_SUPABASE_URL` |

#### Try public data

```sh
uv run --with boto3 ./eql data add s3://sagemaker-sample-files/datasets/tabular/anomaly_benchmark_taxi/NAB_nyc_taxi.csv --name s3-taxi
uv run --with google-cloud-storage ./eql data add gs://cloud-samples-data/bigquery/us-states/us-states.csv --name gs-states
./eql data profile @s3-taxi
./eql data preview @gs-states
```

Use `browse --limit 25` to list up to 25 entries, adjustable from 1 to 100. Bucket listings include all object types. Use a narrower prefix for a large bucket. A direct import only needs access to the object. For restricted sources, configure a read-only [AWS profile](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html) or [Google Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc) and pass `--auth`. Keep credentials and signed links out of dataset URIs.

Object imports accept one supported file up to 64 MiB. Preview also downloads the entire object. eql records the [S3 version ID](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) or an `etag:VALUE` precondition for unversioned objects, or the [Google Cloud Storage generation](https://cloud.google.com/storage/docs/request-preconditions). Pass the recorded value with `--revision` to request it again. An ETag checks the current object and cannot retrieve an overwritten copy. Use a saved snapshot to keep an offline copy. Revisions with the same normalized content share storage.

#### Import selected columns

```sh
uv run --with google-cloud-bigquery ./eql data preview bigquery://my-project/lab/readings --auth --columns x,y --limit 5
uv run --with 'psycopg[binary]>=3.2' ./eql data browse postgres://public
uv run --with 'psycopg[binary]>=3.2' ./eql data add postgres://public/readings --columns x,y,split --max-rows 25000 --name samples
uv run --with 'pymysql[rsa]>=1.2.4' ./eql data preview mysql://lab/readings --columns x,y
uv run --with 'psycopg[binary]>=3.2' ./eql data add supabase://public/readings --columns x,y --name observations
./eql data validate @samples
./eql lab run --data @samples:1 --inputs x --output y
```

- **Connections.** Supply database URLs via the environment variables in the table. Use the form `postgresql://USER:PASSWORD@HOST:5432/DATABASE` or `mysql://USER:PASSWORD@HOST:3306/DATABASE` with percent-encoded credentials. Use a dedicated login with SELECT access to the intended data. For [Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres), choose a direct or session pooler connection. Permissions follow the database role. Use a role subject to the intended row policies. eql opens a read-only transaction and rolls it back on exit.
- **TLS.** Remote database connections verify the server certificate and host. For a private CA, set `EQL_POSTGRES_CA`, `EQL_MYSQL_CA` or `EQL_SUPABASE_CA` to its certificate file. Only connections to literal `127.0.0.1` or `::1` may opt into `?sslmode=disable` for local testing.
- **Table limits.** Provide simple identifiers and a comma-separated `--columns` list for selected fields. Omit it to read all columns. Choose flat scalar values. Preview reads at most `--limit` rows. Other operations reject tables over 10,000 rows by default, adjustable with `--max-rows` up to 100,000. The normalized JSONL limit is 64 MiB total and 4 MiB per row. An oversized table fails without saving a partial version.
- **Order and validation.** Preview follows the source's row order. Complete table imports sort serialized rows locally for stable fingerprints. Preserve time or group membership explicitly in columns and use a planned `split` for experiments. `data add` saves a point-in-time local copy of the returned rows. Later imports of a live table may differ.
- **Cost and privacy.** BigQuery uses the [table row API](https://cloud.google.com/bigquery/docs/reference/rest/v2/tabledata/list) on native tables. eql submits no BigQuery SQL jobs and accepts no raw SQL. Provider request, transfer and database resource costs may still apply. Use `@name:version` for repeat work. The private catalog records object paths, revisions and table selections. Database passwords and connection URLs stay out of saved records. Keep snapshots, previews and reports private.

### Supported inputs

- **CSV and TSV** use a UTF-8 header and one record per row. Quoted cells are supported. Preview preserves the original strings. Numeric statistics use floating-point values.
- **JSON** accepts an array of flat objects up to 16 MiB or the existing eql train/test formats. Use **JSONL** or **NDJSON** for larger datasets. Each line must be one object with matching fields.
- **SQLite** opens a local file read-only. Choose an ordinary table with `--table readings` when the file contains multiple tables. The reader accepts table names only.
- **Folders** combine supported files in filename order. Columns must match by name. Headers may be reordered. Subfolders, hidden files, temporary Excel files and symlinks are skipped.
- **Excel XLSX** uses `openpyxl` and `defusedxml`. Select a worksheet with `--sheet "Run 1"`. Export formulas as plain values first. The maximum unpacked workbook size is 512 MiB.
- **Parquet, Arrow IPC files and Feather V2** use `pyarrow`. Keep columns flat. Nested and binary cells are unsupported.

Use distinct, nonempty column names. Each record supports up to 512 columns and 4 MiB of normalized JSON. CSV and TSV also use the Python CSV reader's field size limit. Profiling processes rows or columnar batches incrementally. Validation and experiment import use a temporary SQLite index for duplicate checks. Empty fields and nulls count as missing. `validate` compares whole normalized records, while experiment import separately checks uniqueness of the selected inputs.

Check optional dependencies with `./eql data setup`. With `uv` installed, you can load an optional format once, then use its registered snapshot without the extra packages. The first invocation may download dependencies.

```sh
uv run --with openpyxl --with defusedxml ./eql data add results.xlsx --sheet "Run 1" --name results
uv run --with pyarrow ./eql data add observations.parquet --name observations
./eql data profile @observations --rust
```

The optional `--rust` flag on `profile` or `validate` compiles a local statistics worker with Rust 2021. The default uses Python. Both use the same file readers and type rules.

### Reproducible investigations

`data add` saves normalized rows in `.eql/data/` and records the original local path or pinned GitHub link, timestamp and version in a private SQLite catalog. The SHA-256 covers column order, row order and normalized values. Registering the same data from the same source under the same name reuses its latest version. Changed data creates a new version. Use `@name` for the latest or `@name:1` to pin the first. A registered snapshot is checked against its fingerprint on read. Keep the catalog and snapshots private. Neither is required to replay an experiment once it has its own notebook.

Use `--inputs` and `--output` to select columns. By default the last column other than `split` is the output, and the other columns are inputs. For a table with extra columns or nonnumeric identifiers, specify the selection explicitly.

```sh
./eql lab run --data readings.csv --inputs position velocity --output acceleration --tolerance 0.05
./eql research "Fit an integer rule" --data sequence.tsv --inputs n --output result --offline
./eql evolve fit --data @observations --inputs n --output result
```

The lab accepts one or two numeric controls. Integer research and evolutionary fitting accept one integer input. The existing numeric bounds apply to every projected row. Missing, nonnumeric or repeated inputs fail the import. The notebook records the fingerprint, original column selection, split method and selected row numbers. Where a header cannot be used in an equation the lab assigns short aliases. Public literature searches remain a separate choice for `research`. Use `--offline` for private questions.

**Full-file profiling and bounded experiments.** Profiles use the entire table. For flat files, use a column named `split` with `train` or `test` on each row to preserve a planned split. Otherwise the importer ranks unique input values by SHA-256, reserves one fifth of the rows rounded down (at least one, subject to the test cap), then takes training candidates. The output values never determine selection. Use an explicit split for time series or related groups. Each pool is capped by the same input ranking and restored to source order. The lab keeps at most 128 training candidates and 16 withheld checks, and spends its measurement budget on that pool. Integer fitting keeps up to 256 rows per split. Inspect the selected counts before interpreting results. Changing data or sampling after inspecting test results requires fresh validation data.

## Discover a hidden equation

The measurement lab runs locally and offline. A simulation starts only through an explicit `lab run` on a synthetic system or a request to replay or reveal that system. Ordinary research, recorded measurements and the default benchmark work without a Rust compiler.

### Try a blind investigation

With a Rust 2021 compiler on PATH, run this from the repository root.

```sh
./eql lab run --blind --universe random
```

The scientist chooses a position x and a velocity v and measures the acceleration a. It builds equations from the observations, predicts what each candidate would report at other inputs, and chooses the next input that best separates them. Once a single equation fits at least four readings, eql saves every test prediction before requesting the first test result.

For a reproducible demonstration, use a new notebook path.

```sh
db=.eql/spring/notebook.sqlite
./eql lab create --physics classical --seed 23 --database "$db"
./eql "$db" lab run --blind --steps 4
./eql "$db" lab status --json
./eql "$db" lab run
./eql "$db" lab replay
./eql "$db" lab reveal
./eql "$db" export .eql/spring/evidence
```

In this example the first four readings produce `a = -x - 1.875 v`. Inspect the five frozen predictions with `status` before continuing. The next run checks three unseen accelerations and predicts position and velocity at two future times. The Rust worker uses RK4 while Python integrates the fitted equation with an extrapolated midpoint method. For a position-only law the report also measures the change in the inferred mechanical energy at the observed endpoints. All quantities are in simulation units with unit mass.

| Option | System |
|---|---|
| `--physics classical` (default) | Seeded choice among the four classical families below |
| `--physics motion` | Uniform acceleration |
| `--physics oscillator` | Linear restoring force |
| `--physics damped` | Restoring force with linear damping |
| `--physics gravity` | One-dimensional inverse-square attraction away from the singularity |
| `--universe random` | A generated combination of cubic restoring force, a linear or constant term, and linear or quadratic drag |
| `--data FILE.json` | Recorded scalar measurements, no simulation |

### Watch the optional visual lab

Add `--visual` to a lab run to open a local browser view. Without it the CLI stays in the terminal. These commands start separate investigations.

```sh
./eql lab run --universe random --seed 0 --visual
./eql lab run --data examples/lab.json --visual
```

- Each live step saves one new reading in the same SQLite notebook. Pause or play with Space, step with the arrow keys or select a measurement on the timeline. Revisiting a saved reading spends no budget. The experiment list explains the choice of input. Crossed-out equations missed the new reading. New fits can appear as more terms become identifiable.
- In physics runs, the moving dot and gray field preview a fitted equation. After each trajectory check, switch between phase space, position and velocity. Orange shows the frozen prediction and white dots show the simulated motion. The viewer reconstructs both paths and verifies their endpoints against the notebook. Intermediate points never reach the scientist or count as independent evidence. Recorded tables use a scatter plot and require no Rust.
- **Reveal universe** becomes available after a physics run finishes. **Save replay** downloads a standalone HTML file with the readings saved so far. It includes the simulator law only if you revealed it first. Treat the file as private. Playback uses saved results. Use `lab replay` for an independent rerun.
- The server listens on a random loopback port. Keep the printed link private. With `--visual --no-open`, open the link yourself to start playback. Use the exit button or Ctrl-C to release the notebook. Closing the tab stops new steps and the server expires after 15 minutes of inactivity.
- Use `--steps 4` to pause after four new measurements. Resume with `./eql "$db" lab run --visual` or omit `--visual` for terminal mode. A finished notebook opens at the result, ready to replay.

### Use your own measurements

```sh
./eql lab run --data examples/lab.json
```

The [example table](examples/lab.json) has one control. You can supply one or two controls and a single output. Each row lists the controls in the declared order, followed by the measured value. Use 4–128 training rows and 1–16 test rows with distinct inputs across both splits. Inputs must be finite with magnitude at most 1,000. Readings must be finite with magnitude at most 1,000,000. Direct pre-split JSON files retain their 64 KiB limit. For larger tables see [local data](#work-with-local-data).

The controller snapshots the table in SQLite. The scientist sees the menu of training inputs and only the readings it requested. The holdout labels stay with the controller. The [instrument interface](.agents/skills/eql/scripts/instruments.py) lets another trusted adapter supply controls, candidate inputs, reserved inputs and a measurement function. Dynamical adapters can additionally provide trajectory checks. The bundled adapters never send data to a network or control equipment.

### Fit noisy recorded measurements

Choose an acceptable absolute prediction error in the output's units **before** looking at the withheld results. On a new recorded-data notebook, pass it with `--tolerance`. Leave it off for the original exact search. The [example](examples/noisy-lab.json) contains deliberately perturbed readings of a quadratic.

```sh
./eql lab run --data examples/noisy-lab.json --tolerance 0.05
./eql lab run --data examples/noisy-lab.json --tolerance 0.05 --visual
```

The example selects six training readings and estimates `y ≈ 0.99755 + 0.50010 x²`. All four withheld errors are below 0.05. In the optional Visual Lab, switch to **Residuals** to see observed minus predicted values against the dashed limits. The fitted curve is available for one control when the equation is defined across the plotted range. With two controls the horizontal axis is measurement order.

1. Supply at least six distinct training inputs and reserve one budget slot per test. Use a finite positive tolerance up to 1,000,000. The lab saves the tolerance in the notebook. Resume using the notebook path alone.
2. The [noisy fitter](.agents/skills/eql/scripts/noisy.py) tries least-squares equations with one, two, then three terms. For each structure it estimates how far each training reading would miss if omitted from the fit, using the [leave-one-out formula for linear models](https://robjhyndman.com/hyndsight/loocv-linear-models/). It rejects unstable solves and requires every omitted reading to fall within the limit.
3. The lab seeks inputs where the simplest remaining fits disagree beyond their error bands. Otherwise it samples distant inputs. After at least six readings it freezes a unique simplest passing structure and its predictions. Ties or missing fits at the budget limit stay unresolved and leave the test readings untouched.
4. The report separates training, leave-one-out and withheld root mean square error (RMSE). Only the last uses independent test readings. Every withheld prediction must be defined and meet the absolute limit. One miss falsifies the frozen equation for this run. Use fresh test data if you change the tolerance after seeing the results.

This mode assumes accurate controls and bounded prediction errors. It does not estimate the noise distribution, discard outliers, or establish that the selected equation is the true underlying law.

### Interpret and reproduce results

- The [scientist](.agents/skills/eql/scripts/scientist.py) searches equations with up to three nonzero terms. The vocabulary includes a constant, linear, square, cubic, absolute value, signed square, signed inverse square and cross-product terms. The default search solves for coefficients and checks every observed row.
- A matched result means the frozen predictions passed finite tests. By default, scalar checks allow absolute or relative error of 10⁻⁷. For noisy tables, the declared absolute limit replaces that rule. Both physics endpoint coordinates must be within 10⁻⁶. A failed test falsifies the candidate for this run. The scientist never refits on held-out readings. If the fit is ambiguous, unsupported or underfunded, the outcome stays unresolved.
- The default measurement budget is 14, raised for large test splits to reserve at least six training slots. Use `--budget` up to 64. Validation consumes one slot per scalar reading or trajectory pair and is reserved before exploration. A completed validation adds one numerical evidence record when a notebook evidence slot is available.
- `--steps` pauses after a number of new measurements. Ctrl-C requests a checkpoint. Continue with the printed notebook path, using `./eql "$db" lab run` or `./eql lab run --database "$db"`. Without a path, `lab run` creates a fresh notebook. Running a finished notebook returns the saved result. Replay repeats the decisions and readings against the original table or seeded simulator.
- Blind operation is always enabled. The fitter receives no simulator family, seed or coefficients. Rust runs in a separate process. `reveal` prints the true simulation equation and seed only after completion. The notebook owner can inspect the private configuration and source code. Use trusted local notebooks. Keep the notebook private. Export writes `lab.json` and `report.md` including observed data, without the seed or unqueried table rows.

## Choose the next measurement

Six readings from a hidden system give 0, 3, 6, 9, 12 and 15 for inputs 0 through 5. Both `3x` and `3|x|` fit perfectly. Give eql the [readings and the allowed next inputs](examples/probe.json). It searches for other formulas and recommends a measurement before seeing its value.

```sh
./eql probe examples/probe.json
./eql probe examples/probe.json --reading -2 6
```

The first command found 56 exact fits in a local run. It grouped them into six distinct patterns across the allowed inputs and chose x = −2 to minimize the largest group that could survive. A reading of 6 leaves one pattern, represented by `3|x|`. Try a reading of −6 instead. Two patterns survive, including `3x`. Inspect all representatives with `--json`.

Use a JSON file with `observations` containing 1–256 integer [x, y] pairs and `candidates` containing 1–64 unmeasured integer x values. Inputs must be distinct, |x| ≤ 10,000 and |y| ≤ 10⁹. Supply only measurements appropriate to your experiment. The CLI runs a local fixed-seed search, never operates equipment and leaves the file unchanged. A pattern describes agreement on the supplied inputs. It cannot establish a universal law. Formulas that overflow on a candidate input are excluded from the comparison.

## Measure eql

```sh
./eql benchmark --suite rediscovery
./eql benchmark --output .eql/baseline
./eql benchmark --compare .eql/baseline/results.json
```

The default suite runs 20 offline cases. It disables model calls, even when `EQL_MODEL` is set. For formal checks install the [Lean toolchain](#verify-a-theorem). Each run writes to a fresh directory with a Markdown scorecard, `results.json`, per-case `cases.jsonl`, and proof notebooks, logs and accepted Lean files. Use `--json` for structured stdout.

| Suite | What gets measured |
|---|---|
| `proofs` | Six fresh investigations. Compare the generated target and the polarity of the checked theorem with the grader's expectations. Count failed attempts, unresolved questions and false proofs separately. |
| `rediscovery` | Five simulated integer laws. Search on six observations per case, allow at most one extra measurement from a fixed menu and score the selected rule on ten unseen inputs. Compare against the first fit before probing. |
| `novelty` | Nine labeled claims against four fixed, paraphrased paper summaries. Measure first-result retrieval separately from close-wording alerts. Controls change quantities, qualifiers or subject matter. See the [cases and arXiv identifiers](.agents/skills/eql/scripts/benchmark_cases.py). |
| `speed` | Optional Rust comparison. Check every score and selected point set against Python on the same 3,840 candidates in five dimensions. Report median timings over three runs and separate compile and warmup costs. |

These are small development benchmarks. The paper cases exercise offline ranking and screening. They cannot measure live index coverage, priority, or model comprehension. The overall pass count gives each case one vote. Compare within suites when deciding where to improve. The report records elapsed and CPU time, candidate counts, code and case fingerprints, and tool versions. Timing varies with machine load. A missed case remains visible in the report. Execution errors, a false proof or any previously passing case that regresses under `--compare` produce a nonzero exit. Compare matching suites and case versions.

### Try Rust scoring

```sh
./eql benchmark --suite speed
./eql benchmark --rust
./eql evolve cap-set --dimension 5 --population 100 --generations 100 --rust
```

The opt-in scorer needs `rustc` with Rust 2021 support and uses the standard library. It compiles in a private temporary directory for each command. For small jobs the build can cost more time than scoring saves. Python still manages evolution, independently reconstructs the winner and checks every triple. Use `evolve replay` for a full Python replay. Resuming a paused search uses Python. The speed ratio covers candidate scoring, including communication with the worker. It does not measure theorem proving or full research time.

## Research one question

Run from the repository root with Python 3.11+ and the [Lean setup](#verify-a-theorem) for formal checks. This example runs without a model or a network connection.

```sh
./eql research 'Is n² + n + 1 odd for every natural number n?' --offline
```

eql creates a private notebook and prints a Markdown investigation report. For this question it samples five small inputs, tries a direct proof and learns that the remainder is exactly one. It uses that lemma to prove the original nonzero remainder claim and rechecks the stored proof. For a false statement such as `∀ n : Nat, n ≤ 2`, the sampler instead finds n = 3 and sends the negation to the verifier. A failed search leaves the claim open.

### Search and choose a test

**Privacy.** For a new English question, eql sends derived keywords to arXiv, OpenAlex and Crossref by default. Use `--offline` to skip those requests or `--query 'public phrase'` up to three times to replace the keywords. Starting from an existing notebook or a question beginning with ∀ requires explicit `--query` to search. The coordinator never builds public queries from the stored notebook, generated proposals or dataset. An enabled local model still runs with `--offline`.

```sh
./eql research 'Is n ≤ 2 for every natural number n?' --offline
./eql research 'Which integer rule fits these examples?' --data examples/sequence.json --offline
./eql research 'Construct a cap set in dimension 3' --query 'cap set constructions'
./eql research 'How could a pendulum experiment distinguish two damping models?' \
  --query 'pendulum damping experiments' --model qwen2.5-coder:14b
```

- **Formal questions.** Supply a restricted universal comparison as the question or pin a trusted Lean Std statement with `--expect`. The built-in English parser accepts simple comparisons and parity questions ending with “for every natural number n” or “for every integer n”. With a local model, a constrained translator can propose other one-variable arithmetic comparisons. Check the displayed domain and assumptions. “Proved” and “refuted” apply only to the formal target. The coordinator tries up to four helper candidates before switching to decomposition with up to four attempts per leaf.
- **Experiments.** Supply a fixed train/test split with `--data`, or choose a cap-set search with `--dimension 3`, `4` or `5`. A direct request like “Construct a cap set in dimension 3” also selects that experiment. Both use seed 1 and 30 generations of 36 candidates. eql replays the experiment and checks exact fits against the finite table in Lean. A construction gives a lower bound. A fit says nothing about unseen inputs.
- **Other questions.** Choose an installed Ollama model with `--model NAME` or set `EQL_MODEL` for future research commands. If translation fails, two proposals, two critiques and one synthesis inform a second translation attempt. Unverified answers remain provisional. Without a supported evaluator or a model, the report lists search leads and explains what remains open.
- **Prior work.** The first scan keeps at most three papers. With a model, eql compares available abstracts to the resulting claim or proposed formal target. Inspect the cited passage and original paper before judging priority. Missing abstracts, failed indexes and inconclusive comparisons leave uncertainty. A successful proof never establishes novelty.

### Pause, resume and export

```sh
db=.eql/induction/notebook.sqlite
./eql research '∀ n : Nat, (n * n + n + 1) % 2 = 1' --database "$db" --steps 4
./eql "$db" research --status 1 --json
./eql "$db" research --resume 1
./eql "$db" export .eql/induction/evidence
```

I1 is the investigation number in this notebook. Here the first four stages finish without a useful helper. Resume chooses induction. `--steps` counts coordinator stages, each with its own bounded work. Press Ctrl-C once to pause at a checkpoint. Restore missing tools and resume with the same notebook and settings. A completed run returns its saved answer on resume. Run `./eql "$db" research` to open a separate investigation using the notebook question.

The process can finish successfully with an open question. For automation, read `state`, `outcome`, `next` and `events` from `--json`. Export writes the complete report, `I1.json`, proofs and experiment histories to a fresh directory. Inspect the notebook and any data snapshots before sharing.

## Discover and reuse a lemma

Use `learn` when a direct proof stalls and you need a stronger bound or an intermediate identity. With the [Lean setup below](#verify-a-theorem), try this offline example in a new notebook.

```sh
db=.eql/bounds/notebook.sqlite
./eql learn '∀ n : Nat, n + 5 ≤ 2 ^ n + 6' --database "$db"
./eql "$db" lemmas
./eql "$db" learn '∀ k : Nat, k + 2 ≤ 2 ^ k + 4'
./eql "$db" export .eql/bounds/evidence
```

The first direct attempt stalls. The offline search removes the additive constants and proposes `∀ n : Nat, n ≤ 2 ^ n`. Lean and Nanoda check this bound independently. eql then supplies it to the original solver and checks the full theorem. The second search recognizes the bound even though the variable changed to k.

### AI proposals

With an installed local Ollama model, try the following in a fresh notebook. A model can propose a different statement each time.

```sh
./eql learn '∀ n : Nat, (n * n + n + 1) % 2 ≠ 0' \
  --model qwen2.5-coder:14b --model-calls 3 --attempts 5
```

One local run discovered the identity `n * n + n + 1 = 2 * (n * (n + 1) / 2) + 1` using natural number division. The verified identity gave the solver a way to establish the remainder. A different proposal, `n * n + n = n * (n + 1)`, passed its own check but did not close the target. Only the useful identity entered the library. The admission test measures usefulness to these tactics on this target. It makes no claim of mathematical novelty or logical necessity.

The model sees the goal, a few small arithmetic examples when available and recent diagnostics. It supplies two expressions and a comparison. The program validates that vocabulary, generates proof code from fixed templates, and tries arithmetic, simplification and induction. Numerical hints never count as formal evidence. Without a model, the search can tighten bounds and suggest constant values from examples.

### Library and checkpoints

- **R** identifies a run, **V** a verification and **K** a reusable lemma. Run `./eql "$db" lemmas --search '2 ^'` to find statements and the checks that admitted them. Numbers are local to each notebook.
- For a rejected V1, try `./eql "$db" learn --from-verification 1 --model qwen2.5-coder:14b`. This inherits the original target, hypothesis and effect. It reruns a direct check with the same closing tactics used to test a candidate. If that check succeeds, the search stops without adding a lemma. Only a verified linked conclusion spends an evidence slot.
- Each run tries up to three compatible library entries first. Remaining slots go to model proposals, then offline generation. The default is five candidates and up to three model calls with `--model`. Choose 1–10 total candidates and at most six calls within that limit. Interrupted calls still count. Use `--steps 1` to pause after a candidate, then `learn --status 1` and `learn --resume 1` in the same notebook. Add `--json` for structured output. An inconclusive or exhausted run exits with status 1 and leaves the target unresolved.
- Each notebook keeps its own library. Export writes the run histories, proof files and a checksummed `lemmas.json` containing statements only. Pass `--library .eql/bounds/evidence/lemmas.json` to a later `learn` command to consider those statements. Every selected statement is proved again before reuse. Review exported material before sharing it.
- **Scope.** Use a trusted closed proposition with a single explicit group of one to three lowercase variables of type `Nat`, `Int` or `List Nat`. The candidate language supports small integer literals, arithmetic, comparison, concatenation, length and reversal. Each attempt uses a single helper. The default effect is `supports`. The optional `--effect challenges` tries a counterexample with all arguments zero or empty lists. Use `decompose` for structured splits and `prove` for direct tactic refinement.

## Break a theorem into lemmas

Run this from the project root with the [Lean setup below](#verify-a-theorem). No model or API key is needed.

```sh
./eql decompose '∀ n : Nat, (n * n + n + 1) % 2 = 1'
```

This asks whether the polynomial n² + n + 1 is always odd on the natural numbers. eql proves the base case at zero and separately proves that if the property holds at n, it holds at n + 1. It assembles those proofs using induction and submits the complete theorem to Lean, the axiom audit and Nanoda. The last V number identifies the self-contained proof.

### Inspect and resume

```sh
db=.eql/parity/notebook.sqlite
./eql decompose '∀ n : Nat, (n * n + n + 1) % 2 = 1' --database "$db" --plan-only
./eql "$db" decompose --resume 1 --steps 1
./eql "$db" decompose --status 1
./eql "$db" decompose --resume 1
./eql "$db" export .eql/parity/evidence
```

- **D1** identifies a saved decomposition. Its L numbers identify the lemmas and final target. Each independent lemma gets a [P search](#find-and-refine-a-proof) and each checked candidate gets a V number. Use `--json` to read the graph programmatically. Export includes `D1.json`, search histories and checked Lean files. Use `recheck` with the final V number to replay the complete proof.
- **Planning** uses Lean's interpretation of the proposition. The planner splits conjunctions, equivalences and negated disjunctions under universal quantifiers and assumptions. For a single goal starting with an explicit natural number, list or integer binder, it tries natural number induction, list induction or integer sign cases. Other goals use a single proof search. Plans are limited to 15 distinct nodes and five levels of logical splitting. The planner uses fixed rules and the supported Lean Std subset.
- **Dependencies** are checked in order. Identical printed subgoals share one search. Every intermediate assembly is checked against its own goal. Failure blocks only the branches that need that result. A blocked or rejected conclusion leaves the question open and exits with status 1. The final proof must establish the original proposition even when every lemma passed.
- **Budgets** default to four attempts per independent lemma. Choose 1–8 with `--attempts`. Optional `--model MODEL --model-calls 3` distributes three local Ollama calls across the searches in advance, subject to available revisions and an overall cap of eight. Models can suggest restricted tactics for individual lemmas. The program controls the targets and assembly. Use `--steps N` to pause after N nodes or Ctrl-C once to pause after the current check.
- **Existing work** can start with `./eql "$db" decompose --from-verification 1` for a rejected V1. This preserves its target, hypothesis and effect. For a fresh linked goal, use `./eql "$db" decompose 'PROPOSITION' --hypothesis 1`. Add `--effect challenges` to target its negation. Only a verified final theorem adds evidence to the hypothesis. Review its translation before drawing a conclusion.

## Find and refine a proof

With the [Lean setup below](#verify-a-theorem), run this example from the project root. It needs no model or API key.

```sh
./eql prove '∀ xs ys : List Nat, (xs ++ ys).length = ys.length + xs.length'
```

The first candidate uses `simp`. Lean reduces the list operation to addition and reports an open goal. The search keeps that simplification and adds `omega` to prove the arithmetic identity. Lean checks the original target, the verifier audits axioms and Nanoda independently checks the exported proof. The search stops at the first verified proof.

Each search gets a P number in the printed notebook. Each checked candidate gets a V number with its own source and diagnostic. Add `--json` for machine-readable output. To try a local Ollama model for revisions, substitute a name from `ollama list` in this example.

```sh
db=.eql/list-length/notebook.sqlite
./eql prove '∀ xs ys : List Nat, (xs ++ ys).length = ys.length + xs.length' \
  --model qwen2.5-coder:14b --attempts 5 --model-calls 2 --steps 1 --database "$db"
./eql "$db" prove --status 1
./eql "$db" prove --resume 1
./eql "$db" export .eql/list-length/evidence
```

- **Scope.** Supply a trusted, closed Lean Std proposition up to 2,048 characters. Check that it expresses your question. The generator controls the theorem header. The model can propose up to eight tactics from a restricted grammar, including rewrites with named Std lemmas. It receives the goal and recent tactics and diagnostics. Unsupported or repeated plans and failed inference calls trigger a local alternative.
- **Bounds.** The default is six attempts, configurable from 1 to 12. A fresh search starts locally. With `--model`, the default is up to three revision calls. Set `--model-calls` to at most eight within the available revisions. Each call allows 90 seconds and 384 output tokens. Exhaustion exits with status 1 and leaves the claim open.
- **Recovery.** Use `--steps N` or press Ctrl-C once to pause after a checkpoint. Reserved attempts and model calls count even if the process stops abruptly. Resuming keeps the original target and limits. A finished search never repeats its checks. Status and export work offline. Export includes `P1.json` and the V folders. Replay the winning V number with `recheck`.
- **Evidence.** In an existing notebook, use `./eql "$db" prove 'PROPOSITION' --hypothesis 1`. Add `--effect challenges` to prove its negation. Only a verified linked candidate spends an evidence slot. The hypothesis then needs review.
- **Repair.** Start a new search from a rejected V number with `./eql "$db" prove --from-verification 1`. This inherits the original target, effect and hypothesis. It can reuse compatible tactics and diagnostics from the failed attempt. A finite formula check stays separate from theorem search.

## Verify a theorem

Try either of these from the project root with the full [Lean 4.37.0 release](https://github.com/leanprover/lean4/releases/tag/v4.37.0) installed. The first checks a [proof by contradiction](examples/three_squares.lean). The second asks Lean to find a proof using `rfl`, `decide`, `omega` or `grind`.

```sh
./eql verify examples/three_squares.lean
./eql verify --auto --expect '∀ a b : Nat, a + b = b + a'
```

Each creates a private notebook and prints its location. Use `--database PATH` to select a new file. Add `--json` for structured output. A rejected attempt exits with status 1 and retains its diagnostic. A failed search leaves the mathematics open.

**Setup.** The verifier looks for `EQL_LEAN`, then a matching unpacked release directory inside `.eql/toolchains/`, then `lean` on PATH. With elan, install the toolchain using `elan toolchain install leanprover/lean4:v4.37.0`. For a custom installation set `EQL_LEAN` to the absolute path of the release's `bin/lean`. The same directory must contain `leanexport` and `nanoda_bin`. Once installed the check runs locally. All proof workflows, including lemma discovery, require the toolchain.

### Check the intended proposition

In a notebook where H1 claims every positive integer is a sum of three integer squares, pin its translation with `--expect`. Choose `challenges` to require a proof of the negation. The example instantiates the universal claim at 7 and rules out every possible triple using residues modulo 8.

```sh
./eql "$db" verify examples/three_squares.lean --hypothesis 1 \
  --expect '∀ n : Int, 0 < n → ∃ a b c : Int, a^2 + b^2 + c^2 = n' \
  --effect challenges
./eql "$db" recheck 1
./eql "$db" export .eql/verified-evidence
```

- A linked proof requires `--expect`. The default effect is `supports`. The theorem's statement must match the target text, ignoring repeated spaces. A challenge must use `¬ (TARGET)`. The first verified translation fixes the target for that hypothesis. For a changed claim, propose a revision.
- A successful linked proof adds one formal evidence record and requests a fresh review. `verify`, `prove`, `decompose` and `learn` use the same verification checks. Review the domain, quantifiers and assumptions before accepting the translation. A verified theorem by itself says nothing about novelty.
- Each attempt gets a V number. `recheck 1` checks the saved source for V1 without changing the record or spending another check. Export includes the source and verification details under `V1/`. Verify the checksum before relying on a copy. Treat notebooks and proof files as trusted local code. Inspect them before running or rechecking.
- In a notebook with a completed formula experiment, `./eql "$db" verify --fit 1` replays X1 and constructs a Lean equality over every training and test pair. It checks the winner's values on those inputs only and never changes a hypothesis verdict.

### What passes

Supply one closed theorem of up to 64 KiB with an optional `import Std`, a one-line `theorem NAME : PROPOSITION := by` header and a space-indented proof. Put quantified variables inside the proposition. The accepted subset excludes comments, extra commands, custom imports, Mathlib, admissions and native evaluation. Use the checked-in example as a template.

Lean checks a fresh binding to the target with implicit variable creation disabled and warnings treated as errors. The verifier audits the [axioms](https://lean-lang.org/doc/reference/latest/Axioms/) and permits only `propext`, `Classical.choice` and `Quot.sound`. Nanoda then independently type-checks the exported theorem and its dependencies with the same axiom policy. Both checks must pass.

Each tool runs in a temporary directory with a 20-second timeout and a 64 MiB file limit. On macOS the verifier also uses `sandbox-exec` to restrict writes and network access. The filters and resource limits are intended for trusted local inputs. Keep untrusted code outside this workflow.

## Evolve a solution

The quickest demo needs Python 3.11+ on macOS or Linux. Run either command from the repository root. Both work offline.

```sh
./eql evolve cap-set --dimension 5 --seed 1
./eql evolve fit --data examples/sequence.json --seed 1
```

Each command creates a private local notebook under `.eql/`. Add `--database PATH` to specify a new file. You can also run an experiment inside an existing notebook with `./eql "$db" evolve cap-set --dimension 4`. Add `--hypothesis 1` there to associate the result with H1. This association leaves the evidence budget and scientific verdict unchanged.

### What the engine measures

| Task | Candidate | Score | Independent check |
| --- | --- | --- | --- |
| `cap-set` | An expression that prioritizes grid points | Number of points selected without a line | Check bounds, uniqueness and every triple of points |
| `fit` | An integer-valued expression in x | Negative total absolute training error | Recompute with a scalar interpreter and test unseen examples |

**Cap sets.** Each coordinate is 0, 1 or 2. The variables in order are x, y, z, w, v. Choose dimension 3, 4 or 5. A greedy builder visits points in descending priority, breaking ties in dictionary order. It blocks points completing a line by modular addition. The checker takes a different route, looking for triples whose entries in each coordinate are all the same or all different. The result is a lower bound. For context, [Edel and colleagues](https://doi.org/10.1006/jcta.2002.3261) established the maximum of 45 in five dimensions.

**Formula fitting.** Replace the [sample data](examples/sequence.json) with a JSON file up to 64 KiB containing `train` and `test` arrays of 1–256 integer pairs each. Inputs must be distinct across both splits, with |x| ≤ 10,000 and |y| ≤ 1,000,000,000. Only training results influence selection. The final winner is evaluated once on the test split at completion and again during replay. Keep additional unseen data if tuning across runs. An exact fit to finitely many examples does not establish a general law.

### How selection works

Generation zero uses the constant zero rule. A small tournament selects parents from the best surviving behaviors. Mutation replaces subexpressions, crossover transfers a subtree from another parent, and random proposals maintain exploration. All candidates compete against the incumbents. Ties prefer shorter expressions. Exact expressions are evaluated at most once. Distinct formulas producing the same training predictions or selected set share a single survivor slot.

The search evolves programs in a small postfix language. For example, `x x * 1 +` means x² + 1. The interpreter accepts variables, constants from −5 through 5, binary addition, subtraction and multiplication, absolute value and remainder modulo 3. It rejects malformed programs, more than 31 tokens and intermediate magnitudes above 10⁹. It never executes supplied Python or shell code.

The design draws on [AlphaEvolve's use of automated evaluators](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/) and [FunSearch's search over programs](https://deepmind.google/blog/funsearch-making-new-discoveries-in-mathematical-sciences-using-large-language-models/). This implementation fixes the evaluator and bounds the search language.

### Optional local model

```sh
./eql evolve cap-set --model qwen2.5-coder:14b --model-calls 2
```

Use an installed Ollama model with structured outputs. The model receives the objective, up to three leading parents with their scores and, for fit, up to 24 training pairs. It selects operands and operations from a restricted template. A failed or invalid proposal is recorded and ordinary search continues. A valid suggestion has to earn its place by the same scoring rules. Model proposals can vary across new runs. Replay uses the recorded expressions and makes no network requests.

### Pause, inspect and reproduce

```sh
db=.eql/my-search/notebook.sqlite
./eql evolve fit --data examples/sequence.json --database "$db" --steps 5
./eql "$db" evolve status 1 --json
./eql "$db" evolve resume 1
./eql "$db" evolve replay 1
./eql "$db" export .eql/my-search/results
./eql replay .eql/my-search/results/X1.json
```

Use the numeric part of the experiment ID (X1 above). Omit it for the latest experiment. Each generation commits atomically. Ctrl+C requests a pause after the current generation. Interrupted model calls consume their slot and are never sent twice. Use a new export directory each time. The JSON archive includes both data splits, settings, candidate programs, scores, parent IDs, survivors, model suggestions and the final check. Review private inputs before sharing. Replay recomputes the search to detect discrepancies. It cannot authenticate who produced a file.

| Setting | Default | Limits |
| --- | --- | --- |
| `--generations` | 30 | 1–200 |
| `--population` | 36 | 4–128 new candidates per generation, at most 10,000 total |
| `--seed` | 1 | Integer controlling the genetic operators |
| `--model-calls` | 1 with a model | At most 8, distributed over the generations |
| `--steps` | To completion | Maximum generations for this invocation |

## Run a research campaign

From the repository root on macOS or Linux, use Python 3.11+ and a locally installed Ollama model that supports structured output. Check `ollama list` and replace the example model name if needed. eql does not install models.

```sh
./eql investigate "Can every positive integer be expressed as the sum of three integer squares?" \
  --scope "Zero and repeated summands are allowed." \
  --success "Give a proof or one valid counterexample." \
  --model qwen2.5-coder:14b --agents 3 --parallel 2
```

eql creates a fresh notebook under `.eql/` and prints the path immediately. Use `--database PATH` to choose a new file. Three researchers take analytical, counterexample and computational approaches in separate conversations. Each receives the same frozen notebook context. After every proposal is saved, a fresh referee call challenges each one separately. A final call weighs the arguments and objections and proposes the next check.

All roles default to the same model and may repeat the same mistakes. Use `--review-model NAME` for a different local referee. The CLI sends prompts only to the local Ollama service, with no tools or generated code execution. It does not automatically send a research question to paper indexes. Use the prior-art command separately for public searches.

**A completed campaign means the calls finished.** Inspect the arguments and check the most decisive one independently. For the example, each square in a sum of 7 must be 0, 1 or 4. No triple of these values totals 7. Model outputs stay separate from recorded evidence, even when all reviewers agree.

### Optional team expansion

Use `--swarm auto` on `investigate` or notebook `run` to start with two independent researchers and their referees. After review, a challenged proposal triggers a computational or assumptions check. Unresolved reviews prioritize decomposition or transfer. Each added specialist receives the original problem and frozen evidence in isolation, with a separate referee. Later rounds depend on the latest specialist's review. The coordinator stops adding roles when the current reviews are plausible, the researcher cap is reached, or fewer than three calls remain for another pair and synthesis. This is a scheduling rule. It cannot certify the answer.

Both `auto` and [`adaptive`](#optional-adaptive-agent-selection) default to a cap of five researchers. Change it with `--agents N`. For a fixed team, use `--swarm N` or `--agents N` alone. Omit both to keep the fixed three-researcher team. Use `--max-calls` for a hard attempt budget including retries, with a minimum of five in either expanding mode. Use `--steps` to pause. Resume preserves the original plan, completed roles and delegation history.

### Keep working in the same notebook

Substitute the printed notebook path. Campaign IDs are numeric in commands. Omitting the ID selects the latest campaign.

```sh
db=.eql/YOUR-RUN/notebook.sqlite
./eql "$db" status 1
./eql "$db" resume 1
./eql "$db" report
```

- `status --json` includes the saved inputs, individual responses, model digests and reported token counts. It works offline. Progress goes to standard error.
- `resume` keeps the original question, notebook snapshot and model identities. Already completed tasks are skipped. A completed campaign can be reopened without generating anything. Failed requests pause the campaign. Check the cause and resume to retry within budget.
- `run --model NAME` starts a **new** campaign in that notebook. Add `--hypothesis 1` to focus on H1. It sees a bounded summary of the latest four matching checks, three source notes, the most recent relevant literature scan and the last completed synthesis for the same target. It also sees a summary of the latest matching completed evolutionary experiment. It cannot access attached files. New evidence added mid-run becomes visible on the next campaign.
- `export NEW_DIRECTORY` writes the campaign report alongside saved evidence. Keep the SQLite file to resume.

### Bound compute and pause safely

| Option | Default | Effect |
| --- | --- | --- |
| `--agents` | 3 | 2–10 researchers. Each adds a proposal and a review. Synthesis costs one further call. |
| `--parallel` | 2 | At most 1–4 simultaneous requests. Ollama can queue them depending on local resources. |
| `--max-calls` | 2 × agents + 3 + optional challenger count | Hard limit per campaign, including failed and interrupted attempts. Challenger retries also respect `--red-team-calls`. |
| `--tokens` | 512 | Maximum output tokens requested per call. Input tokens are separate. |
| `--timeout` | 180 | Socket timeout per call in seconds. |
| `--steps` | All remaining | Pause after at most this many calls in the current invocation. Also works with `resume`. |

Press Ctrl+C once to pause after the current batch. Use `status` to inspect the checkpoints. An abrupt exit can leave a request without a recorded response. Its attempt is charged before dispatch, and `resume` can repeat that unfinished work. Only one coordinator can run per notebook. An exhausted campaign remains available for inspection. Start another only when you want to spend a fresh budget.

## Check a discovery in the terminal

Run from the project root on macOS or Linux with Python 3.11+.

```sh
./eql prior-art "The ternary Goldbach conjecture is true. Every odd integer greater than 5 is the sum of three primes."
```

eql constructs a focused query and a broader one, searches [arXiv](https://info.arxiv.org/help/api/user-manual.html), [OpenAlex](https://help.openalex.org/api/authentication/) and [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/), and ranks matching papers. It uses public access without keys. Public quotas and network failures can reduce coverage. Failed lookups appear in the report.

**For automatic claim comparison**, use the Codex skill or add an installed [Ollama model](https://docs.ollama.com/capabilities/structured-outputs) that supports structured output.

```sh
./eql prior-art "The ternary Goldbach conjecture is true. Every odd integer greater than 5 is the sum of three primes." \
  --model qwen2.5-coder:14b --limit 3 --before 2025-01-01
```

The model compares assumptions and results, then selects supporting passages from indexed abstracts. The program copies the selected text from the source record. A likely precedent warrants reading the original. In the example, compare [Helfgott's proof](https://arxiv.org/abs/1312.7748v2) with [his later overview](https://arxiv.org/abs/1404.2224v2). The distinction matters for priority.

Without a model the CLI screens wording only. No search proves originality. A paper can state a conjecture, use it as an assumption or address a narrower case. Check versions and publication history before claiming priority. Dates are index metadata, using the retrieved revision for arXiv. Other indexes may carry newer text under older dates.

### Privacy and limits

- Automatic search sends extracted terms to the three public indexes. For private work, supply one to three safe `--query "public phrase"` overrides. They replace all automatic search terms. The claim remains in the local notebook. Command arguments may also appear in shell history.
- Only `--model` sends the claim and abstracts to the Ollama service on 127.0.0.1. Use a trusted local model. eql never installs models. The CLI retrieves bibliographic records and abstracts. The Codex skill can additionally inspect primary papers.
- Each index returns up to 12 records per phrase. eql merges likely duplicates by DOI, URL or title and first author, then ranks by word overlap. Use `--limit 1` through `--limit 10` to control the shortlist (default 5). A title without an abstract gets no model assessment.
- Complete searches with identical settings are reused for up to 24 hours within the same UTC cutoff. Use `--refresh` for a new snapshot, or `papers` to read a saved one offline. A complete run means the requested calls succeeded. Literature coverage is always limited.

### Resume and record a citation

Use the notebook path printed by the first command. Search L1 and paper P1 are examples. Inspect the actual IDs and source before recording a comparison.

```sh
db=.eql/YOUR-RUN/notebook.sqlite
./eql "$db" papers 1 --json
./eql "$db" compare 1 1 same --locator "Section 1.1, page 2" \
  --reason "The odd integers, threshold of five and three prime summands all match."
./eql "$db" report
```

For an existing investigation run `./eql "$db" prior-art 1` to search the claim in H1. Searches and cited comparisons are saved separately from experimental checks. They do not consume the evidence budget. `--json` includes abstract text and the query log. Reports and exports include the shortlist, coverage and reviews. Repeated comparisons preserve the history and the latest one takes precedence within that search.

## Start an investigation

Open this repository in Codex with Python 3.11 or newer available. Try this prompt.

> Use $eql to investigate whether every positive integer is a sum of three integer squares. Try competing approaches, check the boundary cases and save reproducible evidence. Use at most six checks.

The skill lives in the [repository's skill directory](https://learn.chatgpt.com/docs/build-skills). To reuse it in another project, copy the entire `.agents/skills/eql` directory into that project's `.agents/skills/`. The notebook and demo use the Python standard library. No additional model API key is needed.

To resume, give Codex the saved notebook path and ask it to review open questions before spending more checks. A check is one evidence record. Its budget does not limit tokens, execution time, or cost.

## Run the scripted cap-set example

```sh
python3 examples/run_demo.py
```

This offline, scripted example starts a fresh notebook under `.eql/` and prints its location. Open `evidence/report.md` in that directory. The experiment runs on every invocation. The hypotheses and review commentary are scripted so the example doubles as a repeatable test.

How many points fit in a 3 × 3 × 3 grid without a line, using arithmetic modulo three? The first greedy arrangement stops at eight. No point can be added to it. Changing which point goes first finds nine. Here is the resulting set, sliced by the last coordinate. Rows give the first coordinate and columns give the second, each from 0 to 2.

```text
  z = 0       z = 1       z = 2
  ● · ·       ● · ·       · ● ●
  ● ● ·       ● ● ·       · · ·
  · · ·       · · ·       · ● ·
```

The [experiment](examples/cap_sets.py) checks all 84 triples, then conducts a separate exhaustive search for ten points. Every larger valid set would contain a valid ten-point subset. That search finds none, reproducing [Hillary Fairbanks, Proposition 9](https://www.math.ucdavis.edu/~anne/WQ2023/set_game.pdf#page=13).

The split between generating and evaluating candidates draws on [DeepMind's FunSearch](https://deepmind.google/blog/funsearch-making-new-discoveries-in-mathematical-sciences-using-large-language-models/). This small benchmark varies point orderings and uses a fixed evaluator. It makes no claim of novelty.

## Inspect the evidence

Substitute the actual notebook path printed by the demo.

```sh
tool=.agents/skills/eql/scripts/eql.py
python3 "$tool" --help
python3 "$tool" .eql/YOUR-RUN/notebook.sqlite report
```

- Keep `notebook.sqlite` to resume. New evidence marks the associated hypothesis for a fresh review.
- Use `export NEW_DIRECTORY` in place of `report` to write Markdown and the attached files. Export checks each snapshot's SHA-256 digest. Review sensitive data before sharing. The project ignores local run directories in Git.
- A verdict records the reviewer's judgment. Formal verification applies only to the displayed Lean statement. Source quality, interpretation and novelty require separate assessment. The notebook never executes commands from evidence notes. Review any exported code before running it.

## Verify the project

```sh
python3 -m unittest discover -s tests -v
```

The tests cover the benchmark, export and replay, persistence across processes, review rules, rollback and simultaneous writes. Offline tests also exercise paper parsing, deduplication, date cutoffs, cached searches, unavailable indexes and model evidence selection. Campaign tests cover branch isolation, simultaneous requests, review ordering, interrupted attempts, budgets and offline recovery. Evolution tests cover mutation and crossover lineage, scoring, held-out data isolation, invalid model proposals, pause and resume, offline replay and corrupted archives. Proof tests cover the source format, axiom audit, target mismatch, failure handling, evidence budget and replay. Search tests also exercise diagnostic feedback, model fallback, interrupted attempts, resumption, fixed targets and atomic evidence writes. Decomposition tests cover scopes, shared dependencies, blocked branches, cycle rejection, induction and replaying an exported proof in a fresh notebook. Lemma tests cover constrained proposals, direct controls, independent checks, usefulness, interrupted calls, rollback, library integrity and transfer to a fresh notebook. Investigation tests cover routing, privacy, interrupted model calls, evidence limits, failed rechecks and recovery from unsuccessful proof strategies. The live proof tests run when the full Lean toolchain is available.
