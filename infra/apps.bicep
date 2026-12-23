// Run by GitHub Actions on every deployment. Both apps drop to zero copies when nobody is using them.
param location string = resourceGroup().location
param registryName string

@description('Image name and tag inside the registry.')
param image string

@description('Language model for the agent, such as anthropic:claude-sonnet-5-6. Empty keeps the free offline mode.')
param agentModel string = ''

@description('Needed only when agentModel is set.')
@secure()
param anthropicApiKey string = ''

@description('Questions a day before the agent stops. Counted separately by each app, and again after a restart.')
param agentDailyLimit int = 100

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: 'procurement-apps'
}

resource appEnv 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: 'procurement-env'
}

var server = '${registryName}.azurecr.io'
// The model is turned on only when there is a key for it.
var agentOn = !empty(agentModel) && !empty(anthropicApiKey)
var agentEnv = [
  { name: 'AGENT_MODEL', value: agentModel }
  { name: 'AGENT_DAILY_LIMIT', value: string(agentDailyLimit) }
  { name: 'ANTHROPIC_API_KEY', secretRef: 'anthropic-api-key' }
]
var apps = [
  {
    name: 'procurement-dashboard'
    port: 8501
    public: true
    command: ['streamlit', 'run', 'dashboard/app.py', '--server.address', '0.0.0.0', '--server.port', '8501', '--server.headless', 'true']
  }
  {
    // Has no sign-in, so it is reachable only from inside the environment.
    name: 'procurement-api'
    port: 8000
    public: false
    command: ['uvicorn', 'procure.api:app', '--host', '0.0.0.0', '--port', '8000']
  }
]

resource app 'Microsoft.App/containerApps@2024-03-01' = [for item in apps: {
  name: item.name
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: appEnv.id
    configuration: {
      activeRevisionsMode: 'Single' // sticky sessions need this
      ingress: {
        external: item.public
        targetPort: item.port
        stickySessions: { affinity: 'sticky' }
      }
      registries: [{ server: server, identity: identity.id }]
      secrets: agentOn ? [{ name: 'anthropic-api-key', value: anthropicApiKey }] : []
    }
    template: {
      containers: [
        {
          name: 'app'
          image: '${server}/${image}'
          command: item.command
          env: agentOn ? agentEnv : []
          resources: { cpu: json('1.0'), memory: '2Gi' }
        }
      ]
      scale: { minReplicas: 0, maxReplicas: 1 }
    }
  }
}]

output dashboardUrl string = 'https://${app[0].properties.configuration.ingress.fqdn}'
