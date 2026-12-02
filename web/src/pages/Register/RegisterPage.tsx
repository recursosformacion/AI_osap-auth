import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { authApi } from '../../api/authApi'
import { AuthLayout } from '../../components/AuthLayout'
import { ErrorMessage } from '../../components/ErrorMessage'
import { FormField } from '../../components/FormField'
import { PasswordField } from '../../components/PasswordField'
import { useSubmission } from '../../hooks/useSubmission'
import { isValidEmail, passwordMessage } from '../../utils/validation'

/** Reconstruye el query string OIDC (embebido) para mantener el contexto entre páginas. */
function oidcQuery(searchParams: URLSearchParams): string {
  const keys = [
    'embed',
    'client_id',
    'redirect_uri',
    'response_type',
    'scope',
    'state',
    'nonce',
    'code_challenge',
    'code_challenge_method',
  ]
  const params = new URLSearchParams()
  for (const key of keys) {
    const value = searchParams.get(key)
    if (value) params.set(key, value)
  }
  const qs = params.toString()
  return qs ? `?${qs}` : ''
}

export function RegisterPage() {
  const [searchParams] = useSearchParams()
  const embedded = searchParams.get('embed') === '1' && Boolean(searchParams.get('client_id'))
  const loginTarget = `/auth/login${oidcQuery(searchParams)}`

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [fieldError, setFieldError] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  const { run, submitting, error } = useSubmission(async () => {
    if (name.trim().length < 2) {
      setFieldError('Indica tu nombre y apellidos')
      return
    }
    if (!isValidEmail(email)) {
      setFieldError('Introduce un email válido')
      return
    }
    const pwError = passwordMessage(password)
    if (pwError) {
      setFieldError(pwError)
      return
    }
    if (password !== confirm) {
      setFieldError('Las contraseñas no coinciden')
      return
    }
    setFieldError(null)
    await authApi.register({ email, password, name: name.trim() })
    setDone(true)
  })

  if (done) {
    return (
      <AuthLayout title="Cuenta creada" subtitle="Un último paso" embedded={embedded}>
        <div className="alert alert-success" role="status">
          Hemos creado tu cuenta. Comprueba tu correo electrónico para activarla;
          si no lo ves, revisa la carpeta de spam o correo no deseado.
        </div>
        <div className="actions">
          <Link className="btn btn-primary" to={loginTarget}>
            Ir a iniciar sesión
          </Link>
        </div>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout title="Crear una cuenta" subtitle="Únete a OSAP" embedded={embedded}>
      <ErrorMessage message={fieldError ?? error} />
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void run()
        }}
      >
        <FormField
          label="Nombre"
          name="name"
          value={name}
          onChange={setName}
          placeholder="Tu nombre completo"
          autoComplete="name"
          required
        />
        <FormField
          label="Email"
          name="email"
          type="email"
          value={email}
          onChange={setEmail}
          placeholder="tucorreo@ejemplo.com"
          autoComplete="email"
          inputMode="email"
          required
        />
        <PasswordField
          label="Contraseña"
          name="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />
        <PasswordField
          label="Confirmar contraseña"
          name="confirm"
          value={confirm}
          onChange={setConfirm}
          autoComplete="new-password"
        />
        <div className="actions">
          <button className="btn btn-primary" type="submit" disabled={submitting}>
            {submitting ? 'Creando…' : 'Crear cuenta'}
          </button>
        </div>
      </form>
      <p className="muted text-center" style={{ marginTop: 16 }}>
        ¿Ya tienes cuenta?{' '}
        <Link className="link" to={loginTarget}>
          Inicia sesión
        </Link>
      </p>
    </AuthLayout>
  )
}
