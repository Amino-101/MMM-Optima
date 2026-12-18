import { createBrowserRouter, Navigate } from 'react-router-dom'
import { AppLayout } from '@/components/layout/AppLayout'
import { ProtectedRoute } from '@/components/layout/ProtectedRoute'
import { LoginPage } from '@/pages/Login/LoginPage'
import { RegisterPage } from '@/pages/Register/RegisterPage'
import { ProjectsPage } from '@/pages/Projects/ProjectsPage'
import { ProjectOverviewPage } from '@/pages/ProjectOverview/ProjectOverviewPage'
import { DatasetPage } from '@/pages/Dataset/DatasetPage'
import { RunsPage } from '@/pages/Runs/RunsPage'
import { InsightsPage } from '@/pages/Insights/InsightsPage'
import { ForecastingPage } from '@/pages/Forecasting/ForecastingPage'
import { SettingsPage } from '@/pages/Settings/SettingsPage'

function Protected({ children }: { children: React.ReactNode }) {
  return <ProtectedRoute>{children}</ProtectedRoute>
}

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  {
    path: '/',
    element: <Protected><AppLayout /></Protected>,
    children: [
      { index: true, element: <Navigate to="/projects" replace /> },
      { path: 'projects', element: <ProjectsPage /> },
      {
        path: 'projects/:projectId',
        children: [
          { index: true, element: <ProjectOverviewPage /> },
          { path: 'dataset', element: <DatasetPage /> },
          { path: 'runs', element: <RunsPage /> },
          { path: 'insights', element: <InsightsPage /> },
          { path: 'forecasting', element: <ForecastingPage /> },
        ],
      },
      { path: 'settings', element: <SettingsPage /> },
    ],
  },
])
