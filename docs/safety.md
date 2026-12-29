# Isolation and cost

## What runs on your computer

The tool tries a paper's LaTeX source first when it has one. Building it runs code that came with the paper. Use `--route pdf` to skip TeX.

On macOS, TeX tools and agent workers use Seatbelt, the system's own sandbox, when available. Agent workers are the AI agents that
`decompose` starts. Linux has no sandbox by default. Without one, LuaLaTeX and Biber are skipped and agents can read local files. `doctor`
can pass without a sandbox. Its `os-sandbox` line says whether you have one.

For Docker isolation, build the image with `docker build -t paper-extract .`. Set `PAPER_EXTRACT_SANDBOX=docker` and
`PAPER_EXTRACT_DOCKER_IMAGE=paper-extract` for the host command. This runs TeX tools and Ghostscript in a container without network
access. The main process stays on the host. The image lacks the Claude and Codex CLIs, so chart readers and agent workers can't run in
it. To run the whole CLI in Docker, mount a writable
folder and pass its container path to `--dir`.

## What can cost money

| Command | What it can call |
| --- | --- |
| `run` | Chart readers, if you set `PAPER_EXTRACT_READER`, `PAPER_EXTRACT_READER_2` or `PAPER_EXTRACT_READER_3`. The [command for one PDF](use.md#convert-one-pdf) turns them off and needs no subscription. |
| `decompose` (optional) | It converts a paper and has an AI agent write notes about it. It can start agents and select chart readers automatically. |
| `extract` (optional) | A paid model through OpenRouter. It builds one table of facts, with quotes, from several converted papers. |

Chart readers and `decompose` can send paper content to a provider and use your subscription or API credit.
