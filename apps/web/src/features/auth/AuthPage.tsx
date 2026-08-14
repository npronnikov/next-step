import { FormEvent, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Navigate, useNavigate } from 'react-router-dom'

import { ApiError, api, jsonBody } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'
import type { SessionDto } from '../../shared/api/types'
import { useSession } from './useSession'

type Tab = 'parent' | 'child'
type ParentLogin = components['schemas']['ParentLoginRequest']
type ChildLogin = components['schemas']['ChildLoginRequest']

export function AuthPage() {
  const session = useSession()
  const [tab, setTab] = useState<Tab>('parent')
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const login = useMutation({
    mutationFn: async (form: HTMLFormElement) => {
      const values = new FormData(form)
      const body: ParentLogin | ChildLogin = tab === 'parent'
        ? { email: String(values.get('email') ?? ''), password: String(values.get('password') ?? ''), rememberDevice: values.get('remember') === 'on' }
        : { login: String(values.get('login') ?? ''), password: String(values.get('password') ?? ''), rememberDevice: values.get('remember') === 'on' }
      return api<SessionDto>(tab === 'parent' ? '/auth/login' : '/auth/child-login', {
        method: 'POST', ...jsonBody(body),
      })
    },
    onSuccess: async (value) => {
      queryClient.setQueryData(['session'], value)
      await queryClient.invalidateQueries({ queryKey: ['bootstrap'] })
      navigate(value.role === 'PARENT' ? '/parent' : '/child', { replace: true })
    },
  })

  if (session.data) return <Navigate to={session.data.role === 'PARENT' ? '/parent' : '/child'} replace />

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    login.mutate(event.currentTarget)
  }

  const error = login.error instanceof ApiError ? login.error : null
  return (
    <main className="auth-layout">
      <section className="brand-panel">
        <span className="eyebrow">Семейное приложение</span>
        <h1>Следующий шаг</h1>
        <p>Небольшие понятные действия, развитие навыков и общий прогресс семьи.</p>
      </section>
      <section className="auth-card" aria-labelledby="login-title">
        <h2 id="login-title">Вход</h2>
        <div className="tabs" role="tablist" aria-label="Тип аккаунта">
          <button role="tab" aria-selected={tab === 'parent'} className={tab === 'parent' ? 'active' : ''} onClick={() => setTab('parent')}>Взрослый</button>
          <button role="tab" aria-selected={tab === 'child'} className={tab === 'child' ? 'active' : ''} onClick={() => setTab('child')}>Ребёнок</button>
        </div>
        <form onSubmit={submit}>
          {tab === 'parent' ? (
            <label>Email<input name="email" type="email" autoComplete="email" required /></label>
          ) : (
            <label>Логин<input name="login" autoComplete="username" required /></label>
          )}
          <label>Пароль<input name="password" type="password" autoComplete="current-password" required /></label>
          <label className="checkbox"><input name="remember" type="checkbox" defaultChecked /> Запомнить устройство</label>
          {error && <p className="form-error" role="alert">{error.message}</p>}
          <button className="primary" disabled={login.isPending}>{login.isPending ? 'Входим…' : 'Войти'}</button>
        </form>
        <p className="security-note">Сессия хранится в защищённой HttpOnly cookie и недоступна JavaScript.</p>
      </section>
    </main>
  )
}
