// Production. Deploy (docs/deployment.md, "First-time setup" and "ACR and the web app"):
//   BACKEND_IMAGE=saramsaacr.azurecr.io/saramsa-backend@sha256:... \
//   az deployment group create -g <production resource group> -f infra/aca/main.bicep -p infra/aca/production.bicepparam
// After the first deploy, pass the images that are RUNNING (the pipeline owns them).
using './main.bicep'

param environmentName = 'production'
param deployApps = bool(readEnvironmentVariable('DEPLOY_APPS', 'true'))
// The production frontend (agent.saramsa.ai) stays on Vercel for now: no web Container App. The
// definition is ready (DEPLOY_WEB=true + WEB_IMAGE, then vars.ACA_WEB_APP) for a later move.
param deployWeb = bool(readEnvironmentVariable('DEPLOY_WEB', 'false'))
param acrLoginServer = '${readEnvironmentVariable('ACR_NAME', 'saramsaacr')}.azurecr.io'
param backendImage = readEnvironmentVariable('BACKEND_IMAGE', '')
param workerImage = readEnvironmentVariable('WORKER_IMAGE', readEnvironmentVariable('BACKEND_IMAGE', ''))
param webImage = readEnvironmentVariable('WEB_IMAGE', '')

// Always one warm replica of the API and the worker (and of the web app once it moves here);
// the API scales out on concurrent requests. Worker size: main.bicep default 0.5 vCPU / 1Gi
// (right-sized; raise workerCpu/workerMemory if jobs become CPU-bound).
param apiMinReplicas = 1
param apiMaxReplicas = 3
// API size: main.bicep default 0.5 vCPU / 1Gi, 2 gunicorn workers (~$12/month idle at min 1).
param workerMinReplicas = 1
param workerMaxReplicas = 2
param webMinReplicas = 1
param webMaxReplicas = 3

// The frontend is Vercel on agent.saramsa.ai: FRONTEND_BASE_URL and an allowed CORS origin.
param frontendBaseUrl = 'https://agent.saramsa.ai'
param corsOrigins = []

param appEnv = [
  { name: 'ENVIRONMENT', value: 'production' }
  { name: 'OTEL_SERVICE_NAME', value: 'saramsa-production' }
  { name: 'JOB_RUNNER', value: 'hatchet' }
  // Staging and production share one Hatchet Cloud tenant for now: the namespace prefixes every
  // workflow, run and event ("prod_..."), so production jobs only reach the production worker.
  // Keep it when production moves to its own tenant (renaming it orphans queued runs).
  { name: 'HATCHET_CLIENT_NAMESPACE', value: 'prod_' }
  // Neon free plan: hold no idle connections, so the compute can scale to zero (docs/deployment.md).
  { name: 'DB_NULL_POOL', value: 'true' }
  { name: 'LLM_PROVIDER', value: 'azure' }
  // GO-LIVE: emails (sign-up verification, password reset, invites) only reach the log until Azure
  // Communication Services is set up: then 'acs' + the azure-email-connection-string secret below.
  { name: 'EMAIL_BACKEND', value: 'console' }
  // FRONTEND_BASE_URL and CORS_ORIGINS come from frontendBaseUrl / corsOrigins above (main.bicep).
  { name: 'AZURE_OPENAI_ENDPOINT', value: 'https://testingresource-resource.cognitiveservices.azure.com/' } // Saramsa-Credits Azure OpenAI (East US 2)
  { name: 'AZURE_OPENAI_API_VERSION', value: '2025-04-01-preview' }
  { name: 'AZURE_OPENAI_DEPLOYMENT', value: 'gpt-4.1-mini' }
  // GO-LIVE: PII masking needs an Azure AI Language resource: then 'true',
  // PII_LANGUAGE_ENDPOINT and the pii-language-key secret below.
  { name: 'PII_MASKING_ENABLED', value: 'false' }
]

// Key Vault secret names -> environment variables. Every secret listed must exist in the vault
// before deployApps=true (a missing one fails the revision).
param secretEnv = [
  { envName: 'DATABASE_URL', secretName: 'database-url' } // Neon project saramsa-prod, default branch, pooled URL
  { envName: 'SECRET_KEY', secretName: 'secret-key' } // rotating it disconnects every integration
  { envName: 'HATCHET_CLIENT_TOKEN', secretName: 'hatchet-client-token' } // shared tenant for now (namespace prod_); rotate into a saramsa-production tenant
  { envName: 'AZURE_OPENAI_API_KEY', secretName: 'azure-openai-api-key' }
  // GO-LIVE, add each once the secret is in the production vault:
  // { envName: 'AZURE_EMAIL_CONNECTION_STRING', secretName: 'azure-email-connection-string' }
  // { envName: 'APPLICATIONINSIGHTS_CONNECTION_STRING', secretName: 'applicationinsights-connection-string' }
  // { envName: 'PII_LANGUAGE_KEY', secretName: 'pii-language-key' }
  // { envName: 'STRIPE_SECRET_KEY', secretName: 'stripe-secret-key' }
  // { envName: 'STRIPE_WEBHOOK_SECRET', secretName: 'stripe-webhook-secret' }
  // { envName: 'SLACK_CLIENT_SECRET', secretName: 'slack-client-secret' }
]
