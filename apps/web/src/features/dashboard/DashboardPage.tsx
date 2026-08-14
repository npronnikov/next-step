import { useQuery } from '@tanstack/react-query'
import { Navigate, useParams } from 'react-router-dom'

import { api } from '../../shared/api/client'
import type { BootstrapDto } from '../../shared/api/types'
import { useSession } from '../auth/useSession'

export function DashboardPage() {
  const session = useSession()
  const { role } = useParams()
  const bootstrap = useQuery({
    queryKey: ['bootstrap'],
    queryFn: () => api<BootstrapDto>('/bootstrap'),
    enabled: Boolean(session.data),
  })

  if (!session.data) return null
  const expected = session.data.role === 'PARENT' ? 'parent' : 'child'
  if (role !== expected) return <Navigate to={`/${expected}`} replace />
  if (bootstrap.isLoading) return <main className="content center-state">Собираем план на сегодня…</main>
  if (bootstrap.isError) return <main className="content center-state error-state">Не удалось загрузить данные.</main>

  const data = bootstrap.data
  return (
    <main className="content">
      <header className="page-heading">
        <div><span className="eyebrow">Сегодня</span><h1>{data?.child?.displayName ?? 'Семья'}</h1></div>
        <div className="balance"><span>✨ {data?.progress.xp ?? 0} XP</span><span>⭐ {data?.progress.stars ?? 0}</span></div>
      </header>
      <section aria-labelledby="assignments-title">
        <h2 id="assignments-title">Задания</h2>
        <div className="card-grid">
          {data?.assignments.length ? data.assignments.map((item) => (
            <article className="card" key={item.id}>
              <span className={`status status-${item.status.toLowerCase()}`}>{item.status}</span>
              <h3>{item.title}</h3>
              <p>{item.dueTime ? `До ${item.dueTime}` : 'В течение дня'}</p>
              <footer>✨ +{item.xpReward} · ⭐ +{item.starsReward}</footer>
            </article>
          )) : <div className="empty-card">На сегодня нет заданий.</div>}
        </div>
      </section>
      <section aria-labelledby="skills-title">
        <h2 id="skills-title">Навыки</h2>
        <div className="skill-list">
          {data?.skills.map((skill) => (
            <article className="skill" key={skill.key}>
              <span className="skill-icon">{skill.icon}</span>
              <div><strong>{skill.displayName}</strong><small>Уровень {skill.currentLevel}</small></div>
            </article>
          ))}
        </div>
      </section>
    </main>
  )
}
