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
param apiMaxReplicas = 5
param apiCpu = '1.0'
param apiMemory = '2Gi'
param apiGunicornWorkers = '3'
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
  // Neon free plan: hold no idle connections, so the compute can scale to zero (docs/deployment.md).
  { name: 'DB_NULL_POOL', value: 'true' }
  { name: 'LLM_PROVIDER', value: 'azure' }
  { name: 'EMAIL_BACKEND', value: 'acs' }
  // FRONTEND_BASE_URL and CORS_ORIGINS come from frontendBaseUrl / corsOrigins above (main.bicep).
  { name: 'AZURE_OPENAI_ENDPOINT', value: 'https://<prod-openai>.openai.azure.com/' }
  { name: 'AZURE_OPENAI_DEPLOYMENT', value: 'gpt-5-mini' }
  { name: 'PII_MASKING_ENABLED', value: 'true' }
  { name: 'PII_LANGUAGE_ENDPOINT', value: 'https://<prod-language>.cognitiveservices.azure.com/' }
]

param secretEnv = [
  { envName: 'DATABASE_URL', secretName: 'database-url' } // Neon project saramsa-prod, default branch, pooled URL
  { envName: 'SECRET_KEY', secretName: 'secret-key' } // rotating it disconnects every integration
  { envName: 'HATCHET_CLIENT_TOKEN', secretName: 'hatchet-client-token' } // Hatchet Cloud tenant saramsa-production
  { envName: 'AZURE_OPENAI_API_KEY', secretName: 'azure-openai-api-key' }
  { envName: 'AZURE_EMAIL_CONNECTION_STRING', secretName: 'azure-email-connection-string' }
  { envName: 'APPLICATIONINSIGHTS_CONNECTION_STRING', secretName: 'applicationinsights-connection-string' }
  { envName: 'PII_LANGUAGE_KEY', secretName: 'pii-language-key' }
  { envName: 'STRIPE_SECRET_KEY', secretName: 'stripe-secret-key' }
  { envName: 'STRIPE_WEBHOOK_SECRET', secretName: 'stripe-webhook-secret' }
  { envName: 'SLACK_CLIENT_SECRET', secretName: 'slack-client-secret' }
]
