# Research roadmap

These are open questions for the community. Each proposal includes a way to evaluate it.

| Question | Experiment | What to report |
| --- | --- | --- |
| When is the next measurement worth taking? | Compare the current probe selection rule with random and fixed schedules on the same hidden equations. | Accuracy on unseen inputs at each measurement budget, across seeds. |
| How robust is a fit to a faulty sensor? | Increase noise on the training rows of the [noisy lab](examples/noisy-lab.json) while keeping the evaluation rows fixed. | Prediction error, rejected fits and the point where the preferred model changes. |
| When do local advisers earn their cost? | Extend the [paired pilot](RELEASE.md#solo-versus-team-pilot) to a larger task set fixed in advance. | Correct answers gained and lost, invalid responses, tokens and elapsed time. |

Share a replication in [Discussions](https://github.com/damicoa1/eql/discussions). To propose an entry for the [example gallery](README.md#experiment-gallery), include a redistributable input, a command and a check another person can run.
