import { NavLink, useParams } from 'react-router-dom'
import { cn } from '@/lib/utils'
import {
  LayoutDashboard,
  FolderOpen,
  Database,
  Cpu,
  TrendingUp,
  Settings,
  LogOut,
  BarChart3,
} from 'lucide-react'
import { useAuth } from '@/contexts/useAuth'
import { LogoMark } from '@/components/brand/LogoMark'

const topNav = [
  { to: '/projects', icon: FolderOpen, label: 'Projects' },
]

function NavItem({
  to,
  icon: Icon,
  label,
  end,
}: {
  to: string
  icon: React.ElementType
  label: string
  end?: boolean
}) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        cn(
          'flex items-center gap-3 rounded px-3 py-2 text-sm transition-colors duration-[180ms] ease-instrument',
          isActive
            ? 'bg-accent/15 text-accent'
            : 'text-text-muted hover:bg-surface-2 hover:text-text'
        )
      }
    >
      <Icon className="h-4 w-4 shrink-0" />
      {label}
    </NavLink>
  )
}

function ProjectNav({ projectId }: { projectId: string }) {
  const base = `/projects/${projectId}`
  const items = [
    { to: base, icon: LayoutDashboard, label: 'Overview', end: true },
    { to: `${base}/dataset`, icon: Database, label: 'Dataset' },
    { to: `${base}/runs`, icon: Cpu, label: 'Model Runs' },
    { to: `${base}/forecasting`, icon: TrendingUp, label: 'Forecasting' },
    { to: `${base}/insights`, icon: BarChart3, label: 'Insights' },
  ]
  return (
    <div className="mt-4">
      <p className="mb-1 px-3 text-[11px] font-mono font-medium uppercase tracking-widest text-line-strong">
        Project
      </p>
      <div className="space-y-0.5">
        {items.map((item) => (
          <NavItem key={item.to} {...item} />
        ))}
      </div>
    </div>
  )
}

export function Sidebar() {
  const { logout, user } = useAuth()
  const { projectId } = useParams()

  return (
    <aside className="flex h-full w-56 shrink-0 flex-col border-r border-line bg-surface-sunken">
      {/* Logo */}
      <div className="flex h-16 shrink-0 items-center gap-3 border-b border-line px-4">
        <LogoMark size={28} className="shrink-0" />
        <div>
          <p className="text-sm font-semibold text-text">MMM Optima</p>
          <p className="text-xs text-text-muted">Marketing Mix</p>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto px-2 py-3">
        <div className="space-y-0.5">
          {topNav.map((item) => (
            <NavItem key={item.to} {...item} />
          ))}
        </div>
        {projectId && <ProjectNav projectId={projectId} />}
      </nav>

      {/* Footer */}
      <div className="shrink-0 border-t border-line px-2 py-3">
        {/* User block */}
        <div className="mb-1 flex items-center gap-3 rounded px-3 py-2">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent/20 text-xs font-semibold text-accent">
            {(user?.full_name ?? user?.username ?? 'U')[0].toUpperCase()}
          </div>
          <div className="min-w-0">
            <p className="truncate text-xs font-medium text-text">
              {user?.full_name ?? user?.username}
            </p>
            <p className="truncate text-xs text-text-muted">{user?.email}</p>
          </div>
        </div>

        <div className="space-y-0.5">
          <NavItem to="/settings" icon={Settings} label="Settings" />
          <button
            onClick={logout}
            className="flex w-full items-center gap-3 rounded px-3 py-2 text-sm text-text-muted transition-colors duration-[180ms] ease-instrument hover:bg-surface-2 hover:text-text"
          >
            <LogOut className="h-4 w-4 shrink-0" />
            Sign out
          </button>
        </div>
      </div>
    </aside>
  )
}
