import { BrandMark } from '@/components/brand-mark'

interface AuthPanelProps {
  title: string
  children: React.ReactNode
}

/** The beige panel shared by the login, register and permission pages. */
export function AuthPanel({ title, children }: AuthPanelProps) {
  return (
    <main className="auth-page">
      <section className="card auth-card auth-panel">
        <p className="auth-brand auth-mark">
          <BrandMark size={32} />
          enishi
        </p>
        <h1>{title}</h1>
        {children}
      </section>
    </main>
  )
}
