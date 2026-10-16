# Agents that run inside the sandbox

The examples start a sandbox from your machine (or CI) and run one of these inside it. They hold no credential:
model calls go through 1Claw Shroud, and E2B adds the sandbox's 1Claw token on the way out.

| | |
|---|---|
| [`data_analyst.py`](data_analyst.py) | Answers a question about a CSV by writing and running pandas code; 1Claw screens the data's free text first. Run by `05_data_analyst` (Python and TypeScript). Needs E2B's `code-interpreter-v1` template. |
| [`pr_reviewer.py`](pr_reviewer.py) | Reviews a pull request: screens its description, agent-instruction files and diff, runs its tests, returns a verdict and line-level findings. Run by `06_pr_review`, and by the studio (`07`) to sign off on the assembled program. |
| [`architect.py`](architect.py) | The studio's planner: screens the feature request, then decomposes it into a module graph (each module's API, examples and `depends_on`), validated to be an acyclic DAG. Run by `07_studio`. |
| [`engineer.py`](engineer.py) | A studio engineer: screens its task, proves its sandbox holds no secrets, writes one module (a function or small class) + a unittest building on the real source of the modules it depends on, runs the test, posts to the whiteboard. A `fix` mode applies a reviewer's requested changes. Run by `07_studio`. |
| [`integrator.py`](integrator.py) | The studio's integrator: given every finished module's source, writes a driver that wires them into one program, runs it, and captures the real output (for the maze toolkit, the rendered SVG) — proof the independently-built modules fit together. Run by `07_studio`. |
| [`github-action.yml`](github-action.yml) | A workflow that runs the PR reviewer on every pull request, forks included, and posts the review. |

Both write one JSON line per step (`STEP {...}`) so a host can show progress, and they are plain Python scripts you
can change: the prompts, the number of rounds, what gets screened.
