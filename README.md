# kbsync — help-center → Gemini File Search, daily

Scrapes every OptiSigns help-center article (Zendesk API), converts it to clean Markdown, chunks it,
and keeps a Gemini File Search store in sync. The **OptiBot** assistant answers from that store with citations.

## Setup
```bash
python -m venv .venv && .venv/Scripts/activate      # (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt -r requirements-dev.txt
cp .env.sample .env                                  # set GEMINI_API_KEY (or API_KEY)
```

## Run locally
```bash
python main.py                         # scrape all articles + upload only the delta
python main.py --limit 35 --no-upload  # scrape/convert only (writes articles/*.md)
python ask.py "How do I add a YouTube video?"   # one question (or no argument: interactive)
pytest -q                              # offline tests: converter, chunker, delta planner
docker build -t kbsync . && docker run --rm -e API_KEY=... kbsync   # runs once, exits 0
```

## How it works

```mermaid
flowchart LR
    Z["🌐 OptiSigns Help Center<br/>Zendesk API"] -->|"399 articles"| M["🧹 Clean Markdown<br/>one .md per article"]
    M --> C["✂️ Chunks<br/>split by heading, ≤ 300 words"]
    C --> D{"🔍 Chunk hash<br/>already in store?"}
    D -->|"no: new or changed"| U["⬆️ Upload chunk"]
    D -->|"yes"| S["⏭️ Skip"]
    U --> G[("🧠 Gemini File Search<br/>2,056 chunks")]
    Q["🙋 Question"] --> B["🤖 OptiBot"]
    G -.->|"best matching chunks"| B
    B --> A["💬 Answer: ≤ 5 bullets<br/>+ Article URL"]
```

| Step | What happens | Code |
|---|---|---|
| 🧹 Scrape | Fetch every article, keep headings, code, tables and links; drop nav, ads, "Related Articles" | `scraper/convert.py` |
| ✂️ Chunk | Split at headings; each chunk starts with `# Title — Section` + `Article URL:` so it can be cited | `scraper/chunk.py` |
| 🔍 Delta | Compare each chunk's SHA-256 with the store: upload only new/changed, delete stale, skip the rest | `kb/sync.py` |
| 🤖 Answer | Gemini + File Search answers only from the docs, citing up to 3 Article URLs | `ask.py` |

**Every day, on AWS:**

```mermaid
flowchart LR
    T["⏰ EventBridge Scheduler<br/>daily 02:00 UTC"] --> R["🐳 Docker container<br/>ECS Fargate runs main.py"]
    K["🔐 SSM Parameter Store<br/>API key, encrypted"] -.-> R
    R --> G2[("🧠 Gemini File Search")]
    R --> L["📜 CloudWatch Logs<br/>added / updated / skipped"]
    R --> J["📄 S3<br/>last_run.json"]
```

<details>
<summary><b>✂️ Chunking strategy (details)</b></summary>

- Split at `##` sections; a section over **300 words** is split at `###`, then by paragraph with one short paragraph of overlap.
- Sections under 60 words merge into the next one. Code fences and tables are never cut (oversize ones are split by line, repeating the fence/table header).
- Each chunk is uploaded as **one document** (Gemini chunking 512 / overlap 0), so Gemini doesn't re-split it and the chunk count is exact.
- Image URLs are dropped from chunks (alt text kept): they only add noise to embeddings.
</details>

<details>
<summary><b>🔍 Delta rules (details)</b></summary>

| Article state | Result | What is sent |
|---|---|---|
| Not in the store yet | **added** | all its chunks |
| Some chunk hashes differ | **updated** | only the changed chunks; stale ones deleted |
| All hashes match | **skipped** | nothing |
| No longer published | **deleted** | its chunks removed |

The store itself is the state (each document carries `article_id` + `chunk_sha`), so the container needs no disk.
</details>

## Deploy (AWS, `ap-southeast-2`)
`bash deploy/deploy.sh` stores the key in SSM (SecureString), deploys `deploy/aws.yaml` with CloudFormation
(ECR, ECS Fargate task, EventBridge Scheduler `cron(0 2 * * ? *)` UTC, CloudWatch Logs, private S3 bucket)
and pushes the image. `bash deploy/run-now.sh` triggers a run immediately. `deploy/bootstrap.sh` (called by
deploy.sh) creates the scoped role CloudFormation deploys with, plus the ECS service-linked role.

## CI/CD (CodePipeline + CodeBuild, `deploy/pipeline.yaml`)
Push to `main` → **Test** (ruff, pytest, cfn-lint, secret scan) → **Build** (image pushed to ECR as `:<commit>`)
→ **Deploy** (CloudFormation updates the `kbsync` stack to that tag) → **Smoke test** (runs the task once, needs exit 0).
Pull requests run the Test step and report status to GitHub. Commits that only touch `*.md`/`articles/` don't redeploy.
Set up once with `bash deploy/pipeline-deploy.sh --enable-pr-builds`, then approve the GitHub connection in the console.

## Last run / logs
- Daily job logs: [CloudWatch `/kbsync/daily`](https://ap-southeast-2.console.aws.amazon.com/cloudwatch/home?region=ap-southeast-2#logsV2:log-groups/log-group/$252Fkbsync$252Fdaily)
- Last run artefact: `s3://kbsync-artefactbucket-dolc1cyrqmpc/last_run.json`. Example (first cloud run):
  `articles=399 chunks=2056 added=0 updated=0 skipped=399 deleted=0 chunks_uploaded=0 failed=0 duration_s=104.6`
- First full build: 399 articles → 2,056 chunks embedded (one store document each). A one-chunk edit uploads 1 chunk.

## Assistant (sanity check)
System prompt: verbatim from the brief (`ask.py`). Model: `gemini-3.5-flash` with low thinking (~5 s per answer),
falling back to `-flash-lite` / `2.5-flash` if a model is busy or slow. If no doc matches, it says so instead of guessing.

![OptiBot answering "How do I add a YouTube video?"](docs/screenshot.png)
