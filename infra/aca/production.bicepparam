// Production. Deploy (docs/deployment.md, "First-time setup"):
//   API_IMAGE=docker.io/saramsa/saramsa-api@sha256:... WORKER_IMAGE=docker.io/saramsa/saramsa-worker@sha256:... \
//   az deployment group create -g <production resource group> -f infra/aca/main.bicep -p infra/aca/production.bicepparam
// After the first deploy, pass the images that are RUNNING (the pipeline owns them).
using './main.bicep'

param environmentName = 'production'
param deployApps = bool(readEnvironmentVariable('DEPLOY_APPS', 'true'))
param apiImage = readEnvironmentVariable('API_IMAGE', '')
param workerImage = readEnvironmentVariable('WORKER_IMAGE', '')

// Always one warm API replica; scale out on concurrent requests.
param apiMinReplicas = 1
param apiMaxReplicas = 5
param apiCpu = '1.0'
param apiMemory = '2Gi'
param apiGunicornWorkers = '3'
param workerMinReplicas = 1
param workerMaxReplicas = 2
param workerCpu = '1.0'
param workerMemory = '2Gi'

param registryUsername = ''

param appEnv = [
  { name: 'ENVIRONMENT', value: 'production' }
  { name: 'OTEL_SERVICE_NAME', value: 'saramsa-production' }
  { name: 'JOB_RUNNER', value: 'hatchet' }
  // Neon free plan: hold no idle connections, so the compute can scale to zero (docs/deployment.md).
  { name: 'DB_NULL_POOL', value: 'true' }
  { name: 'LLM_PROVIDER', value: 'azure' }
  { name: 'EMAIL_BACKEND', value: 'acs' }
  { name: 'FRONTEND_BASE_URL', value: 'https://app.saramsa.ai' }
  { name: 'CORS_ORIGINS', value: '["https://app.saramsa.ai"]' }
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
