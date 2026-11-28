// Saramsa on Azure Container Apps: one environment (staging or production) per resource group.
//
//   Log Analytics workspace  <- logs of everything below
//   Key Vault (RBAC)         <- app secrets; read by the managed identity
//   user-assigned identity   <- Key Vault Secrets User on the vault
//   Container Apps environment (Consumption)
//     api      external ingress :8000, probes /health/live (+ startup /health/ready?deep=1), min 0 (staging) / 1 (prod)
//     worker   no ingress, Hatchet worker; probes on its health server :8000 /health, min 1
//     migrate  manual-trigger job: `python -m app.cli migrate` with the API image, run by the
//              deploy pipeline once per deploy BEFORE the apps roll (scripts/ci/aca.sh migrate)
//
// Two-phase first deploy (docs/deployment.md, "First-time setup"):
//   1. deployApps=false: creates logs, identity, vault, role assignment, environment
//   2. put the secrets into the vault (az keyvault secret set ...)
//   3. deployApps=true: creates the apps and the job (their secrets resolve from the vault)
//
// Images: the deploy pipeline owns them after creation (az containerapp update --image ...@sha256).
// Re-running this template sets the images given here, so pass the ones running now:
//   API_IMAGE=$(az containerapp show -n <api> -g <rg> --query 'properties.template.containers[0].image' -o tsv)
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
param containerAppsEnvName string = '${namePrefix}-cae-${envShort}'
param logAnalyticsName string = '${namePrefix}-logs-${envShort}'
param identityName string = '${namePrefix}-id-${envShort}'

@description('Globally unique, 3-24 characters.')
@maxLength(24)
param keyVaultName string = take('${namePrefix}-kv-${envShort}-${uniqueString(resourceGroup().id)}', 24)

@description('false = phase 1 (shared resources only); true = also the apps and the migration job.')
param deployApps bool = true

@description('API image, by digest: docker.io/saramsa/saramsa-api@sha256:...')
param apiImage string
@description('Worker image, by digest: docker.io/saramsa/saramsa-worker@sha256:...')
param workerImage string

param apiMinReplicas int = environmentName == 'production' ? 1 : 0
param apiMaxReplicas int = 3
param apiCpu string = '0.5'
param apiMemory string = '1Gi'
param apiGunicornWorkers string = '2'
@description('Concurrent HTTP requests per API replica before scaling out.')
param apiConcurrentRequests int = 50

param workerMinReplicas int = 1
param workerMaxReplicas int = 1
param workerCpu string = '1.0'
param workerMemory string = '2Gi'
param workerSlots string = '10'

@description('Registry login. Empty username = public images, no credentials.')
param registryServer string = 'docker.io'
param registryUsername string = ''
@description('Key Vault secret holding the registry password / Docker Hub access token.')
param registryPasswordSecretName string = 'dockerhub-token'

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
var kvSecrets = [for s in secretEnv: {
  name: s.secretName
  keyVaultUrl: '${vaultUri}secrets/${s.secretName}'
  identity: identity.id
}]
var registrySecrets = empty(registryUsername) ? [] : [
  {
    name: registryPasswordSecretName
    keyVaultUrl: '${vaultUri}secrets/${registryPasswordSecretName}'
    identity: identity.id
  }
]
var secrets = concat(kvSecrets, registrySecrets)
var registries = empty(registryUsername) ? [] : [
  {
    server: registryServer
    username: registryUsername
    passwordSecretRef: registryPasswordSecretName
  }
]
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
          image: apiImage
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
          image: apiImage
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

output apiFqdn string = deployApps ? api.properties.configuration.ingress.fqdn : ''
output environmentDefaultDomain string = env.properties.defaultDomain
output keyVaultName string = vault.name
output identityPrincipalId string = identity.properties.principalId
output apiAppName string = apiAppName
output workerAppName string = workerAppName
output migrateJobName string = migrateJobName
