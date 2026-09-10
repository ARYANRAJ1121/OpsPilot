# Deploy OpsPilot to AWS or GCP

OpsPilot ships as a single container (`Dockerfile`) serving `opspilot.server:app` on port **8000**. Remediations stay **simulated** unless you register real tool overrides.

## Prerequisites

- Image builds from the repo root Dockerfile
- Secrets via the cloud secret store (do **not** bake `.env` into the image):
  - `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`
  - `GROQ_API_KEY` (optional)
  - `OPSPILOT_APPROVAL_API_TOKEN` (recommended on public URLs)
  - `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` (optional)
- Persist `/data` if you want durable SQLite checkpoints across restarts (Cloud Run: volume or GCS-backed store; for demos memory/sqlite on ephemeral disk is OK)

## GCP — Cloud Run

```bash
# From repo root
gcloud builds submit --tag gcr.io/$GOOGLE_CLOUD_PROJECT/opspilot:1.1.0

gcloud run deploy opspilot \
  --image gcr.io/$GOOGLE_CLOUD_PROJECT/opspilot:1.1.0 \
  --region us-central1 \
  --platform managed \
  --allow-unauthenticated \
  --port 8000 \
  --set-env-vars "OPSPILOT_REMEDIATION_MODE=simulated,OPSPILOT_CHECKPOINT_BACKEND=sqlite" \
  --set-secrets "SLACK_BOT_TOKEN=slack-bot-token:latest,SLACK_SIGNING_SECRET=slack-signing-secret:latest,OPSPILOT_APPROVAL_API_TOKEN=opspilot-approval-token:latest"
```

Point Slack **Event Subscriptions** and **Interactivity** at:

- `https://<cloud-run-url>/slack/events`
- `https://<cloud-run-url>/slack/interactions`

Health check: `GET /healthz`

Helper YAML: `deploy/gcp/service.yaml` (edit project/image, then `gcloud run services replace`).

## AWS — App Runner (simplest)

1. Push image to ECR.
2. Create an App Runner service from that image, port **8000**.
3. Add the same env/secrets as above in the App Runner console or CLI.
4. Point Slack URLs at the App Runner HTTPS endpoint.

```bash
aws ecr create-repository --repository-name opspilot || true
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=${AWS_REGION:-us-east-1}
docker build -t opspilot:1.1.0 .
docker tag opspilot:1.1.0 $ACCOUNT.dkr.ecr.$REGION.amazonaws.com/opspilot:1.1.0
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$REGION.amazonaws.com
docker push $ACCOUNT.dkr.ecr.$REGION.amazonaws.com/opspilot:1.1.0
```

Then create the App Runner service (console) or use `deploy/aws/apprunner.json` as a starting template.

## AWS — ECS Fargate (optional)

Use `deploy/aws/ecs-task-definition.json` as a template. Attach:

- Application Load Balancer → target group port 8000
- Secrets from AWS Secrets Manager / SSM
- Task role only if you later add real AWS tool overrides

## After deploy

1. `curl https://<url>/healthz`
2. Update Slack Request URLs (no Cloudflare tunnel needed)
3. Set `OPSPILOT_SLACK_SKIP_REQUEST_VERIFICATION=false` (signing must work on real HTTPS)
4. Optional: `pip install 'opspilot[observability]'` is already in the image only if you change the Dockerfile install line — for Langfuse in cloud, rebuild with:

```dockerfile
RUN pip install --no-cache-dir -e ".[observability]"
```

## Local parity

```bash
docker build -t opspilot:local .
docker run --rm -p 8000:8000 --env-file .env opspilot:local
```
