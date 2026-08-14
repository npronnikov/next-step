import { useLocation } from 'react-router-dom'

export function PlaceholderPage() {
  const location = useLocation()
  const title = location.pathname.endsWith('/chat') ? 'Чат' : 'Навыки'
  return <main className="content center-state"><div><h1>{title}</h1><p>Экран будет перенесён следующим вертикальным срезом.</p></div></main>
}
