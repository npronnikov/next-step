import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Navigate, NavLink, Outlet, useNavigate } from 'react-router-dom'

import { api } from '../../shared/api/client'
import { useSession } from '../auth/useSession'

export function AppShell() {
  const session = useSession()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const logout = useMutation({
    mutationFn: () => api<void>('/auth/logout', { method: 'POST' }),
    onSuccess: () => {
      queryClient.clear()
      navigate('/login', { replace: true })
    },
  })

  if (session.isLoading) return <main className="center-state">Загружаем приложение…</main>
  if (!session.data) return <Navigate to="/login" replace />

  const rolePath = session.data.role === 'PARENT' ? 'parent' : 'child'
  return (
    <div className="app-layout">
      <header className="topbar">
        <NavLink to={`/${rolePath}`} className="logo">Следующий шаг</NavLink>
        <div className="topbar-meta">
          <span>{session.data.household.name}</span>
          <button className="ghost" onClick={() => logout.mutate()} disabled={logout.isPending}>Выйти</button>
        </div>
      </header>
      <nav className="main-nav" aria-label="Основная навигация">
        <NavLink to={`/${rolePath}`}>Сегодня</NavLink>
        <NavLink to={`/${rolePath}/skills`}>Навыки</NavLink>
        <NavLink to={`/${rolePath}/chat`}>Чат</NavLink>
      </nav>
      <Outlet />
    </div>
  )
}
