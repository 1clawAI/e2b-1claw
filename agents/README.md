# Agents that run inside the sandbox

The examples start a sandbox from your machine (or CI) and run one of these inside it. They hold no credential:
model calls go through 1Claw Shroud, and E2B adds the sandbox's 1Claw token on the way out.

| | |
|---|---|
| [`data_analyst.py`](data_analyst.py) | Answers a question about a CSV by writing and running pandas code; 1Claw screens the data's free text first. Run by `05_data_analyst` (Python and TypeScript). Needs E2B's `code-interpreter-v1` template. |
| [`pr_reviewer.py`](pr_reviewer.py) | Reviews a pull request: screens its description, agent-instruction files and diff, runs its tests, returns a verdict and line-level findings. Run by `06_pr_review`. |
| [`github-action.yml`](github-action.yml) | A workflow that runs the PR reviewer on every pull request, forks included, and posts the review. |

Both write one JSON line per step (`STEP {...}`) so a host can show progress, and they are plain Python scripts you
can change: the prompts, the number of rounds, what gets screened.
