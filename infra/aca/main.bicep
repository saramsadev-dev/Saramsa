// Saramsa on Azure Container Apps: one environment (staging or production) per resource group.
//
//   Log Analytics workspace  <- logs of everything below
//   Key Vault (RBAC)         <- app secrets; read by the managed identity
//   user-assigned identity   <- Key Vault Secrets User on the vault
//   Container Apps environment (Consumption)
//     api      saramsa-backend image (default CMD startup.sh), external ingress :8000, probes
//              /health/live (+ startup /health/ready?deep=1)
//     worker   saramsa-backend image, command `python -m app.worker`; no ingress, Hatchet worker;
//              probes on its health server :8000 /health
//     migrate  manual-trigger job: `python -m app.cli migrate` with the backend image, run by the
//              deploy pipeline once per deploy BEFORE the apps roll (scripts/ci/aca.sh migrate)
//     web      saramsa-web image (Next.js) on :3000, external ingress; API_BASE_URL read at runtime.
//              Only when deployWeb (staging; production's frontend stays on Vercel for now)
//
// Images come from Azure Container Registry (acrLoginServer, resource group saramsa-shared),
// pulled with the user-assigned identity below: it needs AcrPull on the registry (granted once by
// the integrator, docs/deployment.md "ACR and the web app"). No registry password anywhere.
//
// Replicas and sizes (monthly cost: docs/deployment.md):
//   production  api min 1, worker min 1, web min 1 (when deployWeb)
//   staging     api min 0 (scale to zero), web min 0, worker min 1 (it holds the Hatchet listener)
//   worker      0.5 vCPU / 1Gi in both: right-sized for today's load; raise if CPU-bound
//
// Two-phase first deploy (docs/deployment.md, "First-time setup"):
//   1. deployApps=false: creates logs, identity, vault, role assignment, environment
//   2. put the secrets into the vault (az keyvault secret set ...)
//   3. deployApps=true: creates the apps and the job (their secrets resolve from the vault)
//
// Images: the deploy pipeline owns them after creation (az containerapp update --image ...@sha256).
// Re-running this template sets the images given here, so pass the ones running now:
//   BACKEND_IMAGE=$(az containerapp show -n <api> -g <rg> --query 'properties.template.containers[0].image' -o tsv)
//   WEB_IMAGE=$(az containerapp show -n <web> -g <rg> --query 'properties.template.containers[0].image' -o tsv)
// (WORKER_IMAGE only differs from BACKEND_IMAGE while moving over from the old per-app images.)
targetScope = 'resourceGroup'

@allowed([
  'staging'
  'production'
])
param environmentName string

param location string = resourceGroup().location

@description('Prefix of every resource name.')
param namePrefix string = 'saramsa'

@description('Short environment token used in resource names (derived; override only to match existing names).')
param envShort string = environmentName == 'production' ? 'prod' : 'stg'

param apiAppName string = '${namePrefix}-api-${envShort}'
param workerAppName string = '${namePrefix}-worker-${envShort}'
param migrateJobName string = '${namePrefix}-migrate-${envShort}'
param webAppName string = '${namePrefix}-web-${envShort}'
param containerAppsEnvName string = '${namePrefix}-cae-${envShort}'
param logAnalyticsName string = '${namePrefix}-logs-${envShort}'
param identityName string = '${namePrefix}-id-${envShort}'

@description('Globally unique, 3-24 characters.')
@maxLength(24)
param keyVaultName string = take('${namePrefix}-kv-${envShort}-${uniqueString(resourceGroup().id)}', 24)

@description('false = phase 1 (shared resources only); true = also the apps and the migration job.')
param deployApps bool = true

@description('Also the web Container App (with deployApps). Production: false while its frontend is on Vercel.')
param deployWeb bool = true

@description('ACR login server the images come from; the identity below needs AcrPull on it.')
param acrLoginServer string = 'saramsaacr.azurecr.io'

@description('Backend image (API, migrate job and, by default, the worker), by digest: saramsaacr.azurecr.io/saramsa-backend@sha256:...')
param backendImage string
@description('Worker image; defaults to the backend image (the worker runs it as python -m app.worker).')
param workerImage string = backendImage
@description('Web image, by digest: saramsaacr.azurecr.io/saramsa-web@sha256:... (required when deployApps and deployWeb).')
param webImage string = ''

param apiMinReplicas int = environmentName == 'production' ? 1 : 0
param apiMaxReplicas int = 3
param apiCpu string = '0.5'
param apiMemory string = '1Gi'
param apiGunicornWorkers string = '2'
@description('Concurrent HTTP requests per API replica before scaling out.')
param apiConcurrentRequests int = 50

param workerMinReplicas int = 1
param workerMaxReplicas int = 1
// Right-sized: the worker idles on the Hatchet listener most of the time and the clustering jobs
// fit in 1Gi today. Raise (1.0 / 2Gi) if jobs become CPU-bound or the replica is OOM-killed.
param workerCpu string = '0.5'
param workerMemory string = '1Gi'
param workerSlots string = '10'
@description('Seconds a worker replica gets between SIGTERM and SIGKILL when a deploy replaces it (Container Apps maximum: 600). The platform default of 30 kills in-flight Hatchet jobs.')
@minValue(30)
@maxValue(600)
param workerTerminationGraceSeconds int = 600

param webMinReplicas int = environmentName == 'production' ? 1 : 0
param webMaxReplicas int = 2
param webCpu string = '0.25'
param webMemory string = '0.5Gi'
@description('API URL the web app points the browser at (API_BASE_URL, read at runtime). Empty = the API app Container Apps URL.')
param webApiBaseUrl string = ''

@description('FRONTEND_BASE_URL of the backend (links in emails, redirects). Empty = the web app Container Apps URL.')
param frontendBaseUrl string = ''
@description('Extra CORS origins of the API; frontendBaseUrl (and the web app URL when deployWeb) are always allowed.')
param corsOrigins array = []

@description('Non-secret environment variables for the API, the worker and the migration job: [{name, value}].')
param appEnv array = []

@description('Secret environment variables, resolved from Key Vault: [{envName, secretName}] (secretName = Key Vault secret name, lowercase letters, digits and -).')
param secretEnv array = []

param logRetentionDays int = environmentName == 'production' ? 90 : 30
param keyVaultPurgeProtection bool = environmentName == 'production'
param tags object = {
  app: 'saramsa'
  environment: environmentName
}

// Built-in role: Key Vault Secrets User (read secret values).
// Built-in Azure role 'Key Vault Secrets User': a public, tenant-independent ID, not a secret.
var keyVaultSecretsUserRoleId = '4633458b-17de-408a-b874-0445c86b69e6' // gitleaks:allow
var vaultUri = 'https://${keyVaultName}${environment().suffixes.keyvaultDns}/'

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logAnalyticsName
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: logRetentionDays
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: location
  tags: tags
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: keyVaultName
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: keyVaultPurgeProtection ? true : null
    publicNetworkAccess: 'Enabled'
  }
}

resource secretsUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(vault.id, identity.id, keyVaultSecretsUserRoleId)
  scope: vault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUserRoleId)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: containerAppsEnvName
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    zoneRedundant: false
  }
}

// ── shared app configuration ─────────────────────────────────────────────────────────
var secrets = [for s in secretEnv: {
  name: s.secretName
  keyVaultUrl: '${vaultUri}secrets/${s.secretName}'
  identity: identity.id
}]
// Pull from ACR with the managed identity (AcrPull): no username, no password secret.
var registries = [
  {
    server: acrLoginServer
    identity: identity.id
  }
]
// An external ingress FQDN is <app>.<environment default domain>.
var apiDefaultUrl = 'https://${apiAppName}.${env.properties.defaultDomain}'
var webDefaultUrl = 'https://${webAppName}.${env.properties.defaultDomain}'
var effectiveFrontendBaseUrl = empty(frontendBaseUrl) ? webDefaultUrl : frontendBaseUrl
var effectiveCorsOrigins = union([effectiveFrontendBaseUrl], deployWeb ? [webDefaultUrl] : [], corsOrigins)
var secretEnvVars = [for s in secretEnv: {
  name: s.envName
  secretRef: s.secretName
}]
// Migrations are the pipeline's job (the migrate job below), never a replica's at startup.
var commonEnv = concat(appEnv, secretEnvVars, [
  {
    name: 'RUN_MIGRATIONS_ON_STARTUP'
    value: 'false'
  }
  {
    name: 'FRONTEND_BASE_URL'
    value: effectiveFrontendBaseUrl
  }
  {
    // JSON list: app.core.config reads it as list[str].
    name: 'CORS_ORIGINS'
    value: string(effectiveCorsOrigins)
  }
])
var userIdentity = {
  type: 'UserAssigned'
  userAssignedIdentities: {
    '${identity.id}': {}
  }
}

resource api 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: apiAppName
  location: location
  tags: union(tags, { component: 'api' })
  identity: userIdentity
  dependsOn: [
    secretsUser
  ]
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
        traffic: [
          {
            latestRevision: true
            weight: 100
          }
        ]
      }
      secrets: secrets
      registries: registries
    }
    template: {
      containers: [
        {
          name: 'api'
          image: backendImage
          resources: {
            cpu: json(apiCpu)
            memory: apiMemory
          }
          env: concat(commonEnv, [
            {
              name: 'GUNICORN_WORKERS'
              value: apiGunicornWorkers
            }
          ])
          // Probes and the database (Neon scales to zero after ~5 idle minutes; every query wakes
          // it and burns compute hours): only the startup probe queries the database, once per
          // replica start (/health/ready?deep=1). Liveness and readiness use /health/live, which
          // touches nothing, so an idle replica never keeps Neon awake. The pipeline's
          // post-deploy check also uses ?deep=1.
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/health/ready?deep=1'
                port: 8000
              }
              initialDelaySeconds: 5
              periodSeconds: 5
              timeoutSeconds: 15 // a suspended Neon compute takes a few seconds to wake
              failureThreshold: 30 // up to ~2.5 min to boot and reach the database
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/health/live'
                port: 8000
              }
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/health/live'
                port: 8000
              }
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: apiMinReplicas
        maxReplicas: apiMaxReplicas
        rules: [
          {
            name: 'http'
            http: {
              metadata: {
                concurrentRequests: string(apiConcurrentRequests)
              }
            }
          }
        ]
      }
    }
  }
}

resource worker 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: workerAppName
  location: location
  tags: union(tags, { component: 'worker' })
  identity: userIdentity
  dependsOn: [
    secretsUser
  ]
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      // No ingress: the worker pulls work from Hatchet Cloud.
      secrets: secrets
      registries: registries
    }
    template: {
      containers: [
        {
          name: 'worker'
          image: workerImage
          // Same image as the API; only the command differs. The deploy pipeline changes the image
          // only, so this override stays (and _deploy.yml refuses to deploy without it).
          command: [
            'python'
          ]
          args: [
            '-m'
            'app.worker'
          ]
          resources: {
            cpu: json(workerCpu)
            memory: workerMemory
          }
          env: concat(commonEnv, [
            {
              // The Hatchet SDK's health server: /health is 503 while the listener is unhealthy.
              name: 'HATCHET_CLIENT_WORKER_HEALTHCHECK_ENABLED'
              value: 'true'
            }
            {
              name: 'HATCHET_CLIENT_WORKER_HEALTHCHECK_PORT'
              value: '8000'
            }
            {
              name: 'HATCHET_WORKER_NAME'
              value: '${namePrefix}-worker-${envShort}'
            }
            {
              name: 'HATCHET_WORKER_SLOTS'
              value: workerSlots
            }
          ])
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/health'
                port: 8000
              }
              initialDelaySeconds: 10
              periodSeconds: 5
              failureThreshold: 36 // up to ~3 min to connect to Hatchet
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/health'
                port: 8000
              }
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      // A deploy replaces the replica: give running jobs time to finish before SIGKILL.
      terminationGracePeriodSeconds: workerTerminationGraceSeconds
      scale: {
        minReplicas: workerMinReplicas
        maxReplicas: workerMaxReplicas
      }
    }
  }
}

resource migrate 'Microsoft.App/jobs@2024-03-01' = if (deployApps) {
  name: migrateJobName
  location: location
  tags: union(tags, { component: 'migrate' })
  identity: userIdentity
  dependsOn: [
    secretsUser
  ]
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 1800
      replicaRetryLimit: 0 // a failed migration is investigated, not retried blindly
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      secrets: secrets
      registries: registries
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: backendImage
          command: [
            'python'
            '-m'
            'app.cli'
            'migrate'
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: commonEnv
        }
      ]
    }
  }
}

resource web 'Microsoft.App/containerApps@2024-03-01' = if (deployApps && deployWeb) {
  name: webAppName
  location: location
  tags: union(tags, { component: 'web' })
  identity: userIdentity
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 3000
        transport: 'auto'
        allowInsecure: false
        traffic: [
          {
            latestRevision: true
            weight: 100
          }
        ]
      }
      registries: registries
    }
    template: {
      containers: [
        {
          name: 'web'
          image: webImage
          resources: {
            cpu: json(webCpu)
            memory: webMemory
          }
          env: [
            {
              // Served to the browser as /runtime-config.js (saramsa-ai/src/lib/runtimeConfig.ts),
              // so the same image runs in every environment.
              name: 'API_BASE_URL'
              value: empty(webApiBaseUrl) ? apiDefaultUrl : webApiBaseUrl
            }
          ]
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/login/'
                port: 3000
              }
              initialDelaySeconds: 2
              periodSeconds: 5
              failureThreshold: 24
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/login/'
                port: 3000
              }
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: webMinReplicas
        maxReplicas: webMaxReplicas
        rules: [
          {
            name: 'http'
            http: {
              metadata: {
                concurrentRequests: '100'
              }
            }
          }
        ]
      }
    }
  }
}

output apiFqdn string = api.?properties.configuration.ingress.fqdn ?? ''
output webFqdn string = web.?properties.configuration.ingress.fqdn ?? ''
output environmentDefaultDomain string = env.properties.defaultDomain
output keyVaultName string = vault.name
output identityPrincipalId string = identity.properties.principalId
output apiAppName string = apiAppName
output workerAppName string = workerAppName
output migrateJobName string = migrateJobName
output webAppName string = webAppName
