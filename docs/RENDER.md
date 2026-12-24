# Render deployment

Deployment steps and environment variables are in the README's
[Deploying](../README.md#deploying) section. Both services are described in
[`render.yaml`](../render.yaml).

To check a deployed backend from the repository root:
`python scripts/smoke_live.py <BASE_URL>`. It runs the MCP order flow and
leaves one eval user and one cancelled order in the target database.
