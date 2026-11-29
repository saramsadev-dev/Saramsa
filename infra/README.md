# Infrastructure

## `aca/` (current)

Azure Container Apps for the v1 backend, one resource group per environment:
`main.bicep` with `staging.bicepparam` and `production.bicepparam`. It creates the Log Analytics
workspace, Key Vault, managed identity, Container Apps environment, the API app, the Hatchet
worker app and the migration job. Setup, deploy commands and the release process are in
[`docs/deployment.md`](../docs/deployment.md).

## Legacy (App Service, do not extend)

`main.bicep`, `asp.bicep`, `saramsa-backend.bicep`, `saramsa-backend-id.bicep` and
`saramsa-fe.bicep` in this folder describe the App Service setup
(`saramsa-api-prod`, `saramsa-celery-prod-2`, resource group `saramsa`) and the old
Static Web App frontend. They are exported snapshots, not what the pipeline deploys. They stay
until the Container Apps cutover is complete (docs/deployment.md, "Django -> v1 cutover"), then
they are deleted (the App Service workflows that used this stack are already gone).
