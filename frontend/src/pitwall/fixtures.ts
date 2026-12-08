const engineer = {
  kind: 'engineer' as const,
  name: 'Race Engineer',
  role: 'Coordinator',
  description: 'Receives driver requests and coordinates the pit crew.',
  endpoint: '',
  capabilities: ['Task delegation', 'Result synthesis'],
}

const telemetry = {
  kind: 'telemetry' as const,
  name: 'Telemetry Analyst',
  role: 'Specialist',
  description: 'Reviews lap times, braking and throttle inputs.',
  endpoint: '',
  capabilities: ['Lap analysis', 'Driver telemetry'],
}

const strategy = {
  kind: 'strategy' as const,
  name: 'Race Strategist',
  role: 'Specialist',
  description: 'Evaluates fuel consumption and potential pit strategies.',
  endpoint: '',
  capabilities: ['Fuel estimation', 'Pit strategy'],
}

export const agentTemplates = [engineer, telemetry, strategy]

export const pitwall = {
  nodes: [
    { id: 'engineer', type: 'agent' as const, selected: true, position: { x: 0, y: 127 }, data: engineer },
    { id: 'telemetry', type: 'agent' as const, position: { x: 355, y: 24 }, data: telemetry },
    { id: 'strategy', type: 'agent' as const, position: { x: 355, y: 230 }, data: strategy },
  ],
  edges: [
    { id: 'telemetry-link', source: 'engineer', target: 'telemetry', label: 'Analyze lap' },
    { id: 'strategy-link', source: 'engineer', target: 'strategy', label: 'Plan stint' },
  ],
}
