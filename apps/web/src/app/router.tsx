import { createBrowserRouter, Navigate } from 'react-router-dom'

import { AuthPage } from '../features/auth/AuthPage'
import { DashboardPage } from '../features/dashboard/DashboardPage'
import { PlaceholderPage } from '../features/placeholder/PlaceholderPage'
import { AppShell } from '../features/shell/AppShell'

export const router = createBrowserRouter([
  { path: '/login', element: <AuthPage /> },
  {
    element: <AppShell />,
    children: [
      { path: '/:role', element: <DashboardPage /> },
      { path: '/:role/skills', element: <PlaceholderPage /> },
      { path: '/:role/chat', element: <PlaceholderPage /> },
    ],
  },
  { path: '*', element: <Navigate to="/login" replace /> },
], { basename: '/v2' })
