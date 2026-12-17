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
python ask.py "How do I add a YouTube video?"
pytest -q                              # offline tests: converter, chunker, delta planner
docker build -t kbsync . && docker run --rm -e API_KEY=... kbsync   # runs once, exits 0
```

## How it works
- **Scrape → Markdown** (`scraper/`): Help Center API, body HTML cleaned with BeautifulSoup, converted with markdownify.
  Keeps headings, code blocks, tables and links (relative → absolute, Zendesk anchors → GitHub heading anchors);
  drops inline styles, empty tags and author-added nav/promo ("Related Articles", tagline). One file per article:
  `articles/<slug>.md` with YAML front matter + an `Article URL:` line.
- **Chunking** (`scraper/chunk.py`): split at `##` sections; a section over **300 words** is split at `###`, then by
  paragraph with one short paragraph of overlap; sections under 60 words merge into the next. Code fences and tables
  are never cut (oversize ones are split by line with the fence/table header repeated). Every chunk starts with
  `# Title — Section` and `Article URL: …`, so any retrieved chunk can be cited. Chunks are uploaded as **one
  document each** with Gemini chunking set to 512 / overlap 0, so Gemini doesn't re-split them and our chunk
  count is exact. Image URLs are dropped from chunks (alt text kept) — they add noise to embeddings.
- **Delta** (`kb/sync.py`): each store document carries `article_id` and `chunk_sha` (sha256 of the chunk text).
  Each run compares local chunk hashes with the store: new article → **added**; some hashes differ → **updated**
  (only changed chunks uploaded, stale ones deleted); identical → **skipped**; article no longer published in
  Zendesk → **deleted**. The store itself is the state, so the container needs no disk. Uploads are sent in
  parallel and polled together.
- **Daily job** (`deploy/`): ECS Fargate task (this Docker image) started by EventBridge Scheduler at 02:00 UTC,
  key injected from SSM Parameter Store, logs in CloudWatch, `last_run.json` written to S3.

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
System prompt: verbatim from the brief (`ask.py`). Model: `gemini-3.5-flash` with fallbacks.

![OptiBot answering "How do I add a YouTube video?"](docs/screenshot.png)
