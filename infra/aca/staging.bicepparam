// Staging. Deploy (docs/deployment.md, "First-time setup" and "ACR and the web app"):
//   BACKEND_IMAGE=saramsaacr.azurecr.io/saramsa-backend@sha256:... WEB_IMAGE=saramsaacr.azurecr.io/saramsa-web@sha256:... \
//   az deployment group create -g <staging resource group> -f infra/aca/main.bicep -p infra/aca/staging.bicepparam
// WORKER_IMAGE defaults to BACKEND_IMAGE. The web app is created/updated only when WEB_IMAGE is set
// (DEPLOY_WEB=true/false overrides), so a backend-only re-run never touches it.
using './main.bicep'

param environmentName = 'staging'
param deployApps = bool(readEnvironmentVariable('DEPLOY_APPS', 'true'))
param deployWeb = bool(readEnvironmentVariable('DEPLOY_WEB', empty(readEnvironmentVariable('WEB_IMAGE', '')) ? 'false' : 'true'))
param acrLoginServer = '${readEnvironmentVariable('ACR_NAME', 'saramsaacr')}.azurecr.io'
param backendImage = readEnvironmentVariable('BACKEND_IMAGE', '')
param workerImage = readEnvironmentVariable('WORKER_IMAGE', readEnvironmentVariable('BACKEND_IMAGE', ''))
param webImage = readEnvironmentVariable('WEB_IMAGE', '')

// API and web scale to zero when idle (cold start of a few seconds on the first request); the
// worker keeps one replica (Hatchet listener). Worker size: main.bicep default 0.5 vCPU / 1Gi.
param apiMinReplicas = 0
param apiMaxReplicas = 2
param workerMinReplicas = 1
param workerMaxReplicas = 1
param webMinReplicas = 0
param webMaxReplicas = 2

// The web app calls the API's Container Apps URL (default of webApiBaseUrl), and the backend's
// FRONTEND_BASE_URL is the web app's URL (default of frontendBaseUrl). Both are allowed by CORS;
// these are the extra origins.
param corsOrigins = [
  'https://staging.saramsa.ai' // Vercel staging alias, if vars.STAGING_FRONTEND_VERCEL=true
  'http://localhost:3002' // test the staging API from a local UI
]

param appEnv = [
  // Same safety rules as production (app.core.config: is_deployed); seed-demo is allowed.
  { name: 'ENVIRONMENT', value: 'staging' }
  { name: 'OTEL_SERVICE_NAME', value: 'saramsa-staging' } // api, worker and migrate share it; RELEASE tells versions apart
  { name: 'JOB_RUNNER', value: 'hatchet' }
  // Neon free plan: hold no idle connections, so the compute can scale to zero (docs/deployment.md).
  { name: 'DB_NULL_POOL', value: 'true' }
  { name: 'LLM_PROVIDER', value: 'azure' }
  { name: 'EMAIL_BACKEND', value: 'console' } // no Azure Communication Services for staging yet: emails go to the log
  // FRONTEND_BASE_URL and CORS_ORIGINS come from frontendBaseUrl / corsOrigins above (main.bicep).
  { name: 'AZURE_OPENAI_ENDPOINT', value: 'https://testingresource-resource.cognitiveservices.azure.com/' } // Saramsa-Credits Azure OpenAI (testingresource-resource, East US 2)
  { name: 'AZURE_OPENAI_API_VERSION', value: '2025-04-01-preview' }
  { name: 'AZURE_OPENAI_DEPLOYMENT', value: 'gpt-4.1-mini' }
  { name: 'PII_MASKING_ENABLED', value: 'false' }
]

// Key Vault secret names -> environment variables. Every secret listed must exist in the vault
// before deployApps=true (a missing one fails the revision).
param secretEnv = [
  { envName: 'DATABASE_URL', secretName: 'database-url' } // Neon project saramsa-staging, default branch, pooled URL
  { envName: 'SECRET_KEY', secretName: 'secret-key' }
  { envName: 'HATCHET_CLIENT_TOKEN', secretName: 'hatchet-client-token' } // Hatchet Cloud tenant saramsa-staging
  { envName: 'AZURE_OPENAI_API_KEY', secretName: 'azure-openai-api-key' }
  // Add when set up: { envName: 'AZURE_EMAIL_CONNECTION_STRING', secretName: 'azure-email-connection-string' }
  //                   { envName: 'APPLICATIONINSIGHTS_CONNECTION_STRING', secretName: 'applicationinsights-connection-string' }
  // Add when the feature is configured for staging (Stripe test mode, Slack app):
  // { envName: 'STRIPE_SECRET_KEY', secretName: 'stripe-secret-key' }
  // { envName: 'STRIPE_WEBHOOK_SECRET', secretName: 'stripe-webhook-secret' }
  // { envName: 'SLACK_CLIENT_SECRET', secretName: 'slack-client-secret' }
]
