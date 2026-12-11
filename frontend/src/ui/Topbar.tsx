import { Boxes, Cpu, Flag, GitFork } from 'lucide-react'

const routes = [
  { id: 'pitwall', href: './', name: 'Pitwall', icon: Flag },
  { id: 'team', href: './team.html', name: 'Team workspace', icon: Boxes },
  { id: 'workflows', href: './workflows.html', name: 'Workflows', icon: GitFork },
  { id: 'editor', href: './editor.html', name: 'Graph editor', icon: Boxes },
  { id: 'harness', href: './harness.html', name: 'Local harness', icon: Cpu },
] as const

export function Topbar({ active }: { active: typeof routes[number]['id'] }) {
  return (
    <header className="topbar">
      <a className="skip-link" href="#workspace-main">Skip to workspace</a>
      <a className="brand" href="./" aria-label="Nodal home"><span><GitFork size={17} aria-hidden="true" /></span>Nodal</a>
      <nav className="app-nav" aria-label="Workspace navigation">
        {routes.map(({ id, href, name, icon: Icon }) => (
          <a href={href} aria-current={id === active ? 'page' : undefined} key={id}>
            <Icon size={15} aria-hidden="true" />{name}
          </a>
        ))}
      </nav>
    </header>
  )
}
