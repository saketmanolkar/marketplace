import { useState, type FormEvent } from 'react'
import { AuthError, register, type FormErrors } from '../api/auth'
import { useAuth } from '../AuthContext'
import { CategoryNav } from '../components/CategoryNav'
import { Header } from '../components/Header'

/** Both forms use the serializer field names so validation appears by the right input. */
export function AuthPage({ registering }: { registering: boolean }) {
  const { login, status } = useAuth()
  const [errors, setErrors] = useState<FormErrors>({})
  const [busy, setBusy] = useState(false)
  const action = registering ? 'Register' : 'Login'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || status === 'loading') return
    const data = new FormData(event.currentTarget)
    const value = (key: string) => String(data.get(key) ?? '')
    // Preserve password whitespace exactly as entered, including on confirmation.
    const credentials = { email: value('email').trim(), password: value('password') }
    setErrors({})
    setBusy(true)
    try {
      if (registering) {
        await register({
          ...credentials,
          first_name: value('first_name').trim(),
          last_name: value('last_name').trim(),
          username: value('username').trim(),
          confirm_password: value('confirm_password'),
        })
        location.replace('/login')
      } else {
        await login(credentials)
      }
    } catch (error) {
      setErrors(error instanceof AuthError ? error.errors : {
        non_field_errors: ['We couldn’t reach the account service. Please try again.'],
      })
      setBusy(false)
    }
  }

  function field(name: string, label: string, autoComplete: string, type = 'text') {
    const messages = errors[name]
    return (
      <div className="account-field">
        <label htmlFor={name}>{label}</label>
        <input id={name} name={name} type={type} autoComplete={autoComplete}
          required={name !== 'username'} aria-invalid={Boolean(messages)}
          aria-describedby={messages ? name + '-error' : undefined} />
        {messages && <p role="alert" id={name + '-error'}>{messages.join(' ')}</p>}
      </div>
    )
  }

  return (
    <>
      <Header search="" onSearch={search => location.assign('/?' + new URLSearchParams({ search }))} />
      <CategoryNav selected={null} onSelect={id => location.assign(id ? '/?category=' + id : '/')} />
      <main className="container">
        <section className="account-panel">
          <h1>{registering ? 'Create an account' : 'Login'}</h1>
          <form onSubmit={submit} aria-busy={busy}>
            {registering && <div className="account-names">
              {field('first_name', 'First name', 'given-name')}
              {field('last_name', 'Last name', 'family-name')}
            </div>}
            {field('email', 'Email', registering ? 'email' : 'username', 'email')}
            {registering && field('username', 'Username (optional)', 'username')}
            {field('password', 'Password', registering ? 'new-password' : 'current-password', 'password')}
            {registering && field('confirm_password', 'Confirm password', 'new-password', 'password')}
            {errors.non_field_errors && <p role="alert">{errors.non_field_errors.join(' ')}</p>}
            <button type="submit" disabled={busy || status === 'loading'}>
              {busy ? 'Please wait…' : action}
            </button>
          </form>
          {registering
            ? <p>Already have an account? <a href="/login">Login</a></p>
            : <p>New here? <a href="/register">Register</a></p>}
        </section>
      </main>
    </>
  )
}
