import { useEffect, useState } from 'react'

type Readiness = { status: string; database?: string; pgvector?: string }

// Página inicial de la Fase 0: comprueba que el frontend llega al backend
// y que el backend llega a la base de datos.
function App() {
  const [readiness, setReadiness] = useState<Readiness | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/readyz')
      .then((res) => res.json() as Promise<Readiness>)
      .then(setReadiness)
      .catch(() => setError('No se puede conectar con la API (¿está en marcha? make up)'))
  }, [])

  const ok = readiness?.status === 'ok'

  return (
    <main className="min-h-screen bg-slate-50 p-10 text-slate-900">
      <h1 className="text-2xl font-semibold">Enterprise Agentic AI Platform</h1>
      <p className="mt-1 text-slate-500">Fase 0: esqueleto</p>

      <section className="mt-8 max-w-md rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="font-medium">Estado del sistema</h2>
        {error && <p className="mt-3 text-red-600">{error}</p>}
        {!error && !readiness && <p className="mt-3 text-slate-500">Comprobando…</p>}
        {readiness && (
          <dl className="mt-3 grid grid-cols-2 gap-y-1 text-sm">
            <dt className="text-slate-500">API</dt>
            <dd className={ok ? 'text-green-700' : 'text-amber-700'}>{readiness.status}</dd>
            <dt className="text-slate-500">Base de datos</dt>
            <dd>{readiness.database ?? '—'}</dd>
            <dt className="text-slate-500">pgvector</dt>
            <dd>{readiness.pgvector ?? '—'}</dd>
          </dl>
        )}
      </section>
    </main>
  )
}

export default App
