# Render deployment

Deployment steps and environment variables are in the README's
[Deploying](../README.md#deploying) section. Both services are described in
[`render.yaml`](../render.yaml).

To check a deployed backend from the repository root:
`python scripts/smoke_live.py <BASE_URL>`. It runs the MCP order flow and
leaves one eval user and one cancelled order in the target database.

The backend runs on Render's free plan. A free service sleeps after 15 minutes
with no requests, and the first request after that gets a 502 or waits about
40 seconds while it starts again. An external pinger (for example cron-job.org)
sends `GET /health` every 5 minutes to keep it awake.

Search text that looks like SQL (for example `' OR 1=1 --`) can be stopped by
Render's edge before it reaches the app. The reply is then a Cloudflare 403 HTML
page, not the app's JSON error.
