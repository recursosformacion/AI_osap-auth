import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { authApi } from '../../api/authApi'
import type {
  CompleteAuthorizationInput,
  EntityKind,
  EntityListItem,
  LegalCurrent,
} from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import './OnboardingPage.css'

const KIND_LABELS: Record<EntityKind, string> = {
  coral: 'Coral',
  orquesta: 'Orquesta',
  grupo: 'Grupo',
  banda: 'Banda',
  ensemble: 'Ensemble',
  escuela: 'Escuela / Conservatorio',
  iglesia: 'Iglesia',
}

type EntityMode = 'none' | 'existing' | 'new'
type Step = 1 | 2 | 3

function _pendingAuthorize(): CompleteAuthorizationInput | null {
  const raw = sessionStorage.getItem('osap.pendingAuthorize')
  if (!raw) return null
  try {
    return JSON.parse(raw) as CompleteAuthorizationInput
  } catch {
    return null
  }
}

// El nickname es un handle ASCII (3-30, empieza por letra, termina en letra/número).
// Se ofrece el nombre como propuesta, no como valor inmutable: el usuario puede editarlo.
function proposeNickname(name: string | null | undefined): string {
  if (!name) return ''
  const ascii = name
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
  let handle = ascii
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 30)
  handle = handle.replace(/^[^a-z]+/, '').replace(/[^a-z0-9]+$/g, '')
  return handle.length >= 3 ? handle : ''
}

export function OnboardingPage() {
  const { user, reload } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const fromState = (location.state as { authorize?: CompleteAuthorizationInput } | null)
    ?.authorize
  const [legal, setLegal] = useState<LegalCurrent | null>(null)
  const [name, setName] = useState(user?.name ?? '')
  const [nickname, setNickname] = useState(user?.nickname ?? '')
  const [phone, setPhone] = useState(user?.phone ?? '')
  const [terms, setTerms] = useState(user?.onboarding?.terms_accepted ?? false)
  const [privacy, setPrivacy] = useState(user?.onboarding?.privacy_accepted ?? false)
  const [isPublic, setIsPublic] = useState(user?.nickname_public_consent ?? true)
  const [entities, setEntities] = useState<EntityListItem[]>([])
  const [entitiesError, setEntitiesError] = useState<string | null>(null)
  const [entitySearch, setEntitySearch] = useState('')
  const [entityMode, setEntityMode] = useState<EntityMode>('none')
  const [memberEntityId, setMemberEntityId] = useState('')
  const [entityName, setEntityName] = useState('')
  const [entityKind, setEntityKind] = useState<EntityKind>('coral')
  const [entityEmail, setEntityEmail] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const step: Step = !name.trim() ? 1 : entityMode === 'none' ? 2 : 3
  const filteredEntities = useMemo(() => {
    const needle = entitySearch.trim().toLowerCase()
    if (!needle) return entities
    return entities.filter((entity) => entity.name.toLowerCase().includes(needle))
  }, [entities, entitySearch])

  useEffect(() => {
    void (async () => {
      try {
        setLegal(await authApi.getLegalCurrent())
      } catch {
        setError('No se pudieron cargar los textos legales. Recarga la página.')
      }
      try {
        setEntities(await authApi.listEntities())
      } catch {
        setEntitiesError('No se pudo cargar la lista de entidades. Puedes crear una nueva.')
      }
    })()
  }, [])

  useEffect(() => {
    setName((current) => current || user?.name || '')
    setNickname((current) => current || user?.nickname || '')
  }, [user?.nickname, user?.name])

  useEffect(() => {
    setPhone((current) => current || user?.phone || '')
  }, [user?.phone])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!legal) return
    if (name.trim().length < 2) {
      setError('Indica tu nombre y apellidos.')
      return
    }
    if (entityMode === 'existing' && !memberEntityId) {
      setError('Elige la entidad a la que perteneces o cambia a «Solo usuario».')
      return
    }
    if (entityMode === 'new' && !entityName.trim()) {
      setError('Indica el nombre de la entidad que representas.')
      return
    }
    if (entityMode === 'new' && !entityEmail.trim()) {
      setError('Indica el correo de contacto de la entidad.')
      return
    }
    if (!terms || !privacy) {
      setError('Acepta los términos y la política de privacidad para continuar.')
      return
    }
    setSaving(true)
    setError(null)
    try {
      await authApi.completeOnboarding({
        name: name.trim(),
        nickname: nickname.trim() || undefined,
        terms_version: legal.terms_version,
        privacy_version: legal.privacy_version,
        phone: phone.trim() || undefined,
        ...(entityMode === 'new'
          ? {
              entity_name: entityName.trim(),
              entity_kind: entityKind,
              entity_email: entityEmail.trim(),
            }
          : entityMode === 'existing' && memberEntityId
            ? { entity_id: memberEntityId }
            : {}),
      })
      await authApi.setPublicConsent(isPublic)
      // Si veníamos de un `authorize` en curso (email embebido o social), reanudarlo.
      const authorize = fromState ?? _pendingAuthorize()
      sessionStorage.removeItem('osap.pendingAuthorize')
      if (authorize) {
        const res = await authApi.completeAuthorization(authorize)
        const url = new URL(res.redirect_uri)
        url.searchParams.set('code', res.code)
        if (res.state) url.searchParams.set('state', res.state)
        window.location.replace(url.toString())
        return
      }
      await reload()
      navigate('/auth/account', { replace: true })
    } catch (err) {
      setError(
        err instanceof Error && err.message
          ? err.message
          : 'No se pudo completar el alta. Revisa el nickname, la entidad y los textos legales.',
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="ob-shell">
      <div className="ob-top">
        <Link to="/auth/account" className="ob-brand" aria-label="OSAP">
          <span className="ob-brand-mark">OS</span>
          <span>
            <strong>OSAP</strong>
            <small>Open Music Repository</small>
          </span>
        </Link>
        <span className="ob-email">{user?.email}</span>
      </div>

      <form className="ob-card" onSubmit={submit} noValidate>
        <header className="ob-header">
          <div>
            <p className="ob-kicker">Un último paso</p>
            <h1>Completa tu ficha</h1>
            <p>
              Necesitamos estos datos para identificarte correctamente, vincularte a tu
              entidad y mostrarte en la lista de colaboradores si lo autorizas.
            </p>
          </div>
          <ol className="ob-steps" aria-label="Progreso del alta">
            <li className={step >= 1 ? 'is-done' : ''}>1 · Identidad</li>
            <li className={step >= 2 ? 'is-done' : ''}>2 · Entidad</li>
            <li className={step >= 3 ? 'is-done' : ''}>3 · Legal</li>
          </ol>
        </header>

        <div className="ob-body">
          <section className="ob-section" aria-labelledby="ob-identity">
            <div className="ob-section-head">
              <div>
                <h2 id="ob-identity">Identidad</h2>
                <p>Tu nombre real y el nickname público que verán otros usuarios.</p>
              </div>
              <span className="ob-badge">Obligatorio</span>
            </div>
            <div className="ob-grid-2">
              <label className="ob-field">
                <span>Nombre y apellidos</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  minLength={2}
                  maxLength={120}
                  autoComplete="name"
                  placeholder="Nombre y apellidos"
                  required
                />
                <small>No se muestra públicamente; se usa para tu ficha interna.</small>
              </label>
              <label className="ob-field">
                <span>Nickname público <em>opcional</em></span>
                <div className="ob-input-prefix">
                  <span>@</span>
                  <input
                    value={nickname}
                    onChange={(e) => setNickname(e.target.value)}
                    minLength={3}
                    maxLength={30}
                    autoComplete="username"
                    placeholder={proposeNickname(name || user?.name) || 'tu_handle'}
                  />
                </div>
                <small>
                  3-30 caracteres (letras, números, guion o guion bajo). Si lo dejas vacío,
                  generaremos uno único automáticamente a partir de tu nombre.
                </small>
              </label>
              <label className="ob-field">
                <span>Email de la cuenta</span>
                <input value={user?.email ?? ''} readOnly disabled />
                <small>Ya está verificado. Se cambia desde «Cuenta».</small>
              </label>
              <label className="ob-field">
                <span>Teléfono <em>opcional</em></span>
                <input
                  type="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  maxLength={32}
                  autoComplete="tel"
                  placeholder="+34 600 123 456"
                />
                <small>Solo para avisos por WhatsApp de tu entidad.</small>
              </label>
            </div>
          </section>

          <section className="ob-section" aria-labelledby="ob-entity">
            <div className="ob-section-head">
              <div>
                <h2 id="ob-entity">Entidad</h2>
                <p>Indica si perteneces a una entidad, si la representas o si usas OSAP por tu cuenta.</p>
              </div>
            </div>

            <div className="ob-mode-grid" role="radiogroup" aria-label="Tipo de alta">
              <label className={`ob-mode ${entityMode === 'existing' ? 'is-selected' : ''}`}>
                <input
                  type="radio"
                  name="entity-mode"
                  checked={entityMode === 'existing'}
                  onChange={() => {
                    setEntityMode('existing')
                    setEntityName('')
                  }}
                />
                <strong>Pertenezco a una entidad</strong>
                <small>Solicitaré acceso al gestor de la entidad.</small>
              </label>
              <label className={`ob-mode ${entityMode === 'new' ? 'is-selected' : ''}`}>
                <input
                  type="radio"
                  name="entity-mode"
                  checked={entityMode === 'new'}
                  onChange={() => {
                    setEntityMode('new')
                    setMemberEntityId('')
                  }}
                />
                <strong>Represento una entidad</strong>
                <small>Crearé una entidad nueva y seré su gestor.</small>
              </label>
              <label className={`ob-mode ${entityMode === 'none' ? 'is-selected' : ''}`}>
                <input
                  type="radio"
                  name="entity-mode"
                  checked={entityMode === 'none'}
                  onChange={() => {
                    setEntityMode('none')
                    setMemberEntityId('')
                    setEntityName('')
                  }}
                />
                <strong>Solo usuario</strong>
                <small>No pertenezco a ninguna entidad por ahora.</small>
              </label>
            </div>

            {entityMode === 'existing' ? (
              <div className="ob-entity-block">
                <label className="ob-field">
                  <span>Buscar entidad</span>
                  <input
                    value={entitySearch}
                    onChange={(e) => setEntitySearch(e.target.value)}
                    placeholder="Nombre de la coral, orquesta, banda..."
                  />
                </label>
                {entitiesError ? <p className="ob-error">{entitiesError}</p> : null}
                <div className="ob-entity-list" role="radiogroup" aria-label="Entidades">
                  {filteredEntities.length === 0 ? (
                    <div className="ob-empty">
                      <strong>No hay entidades que coincidan.</strong>
                      <span>Prueba otro nombre o crea una entidad nueva.</span>
                    </div>
                  ) : (
                    filteredEntities.map((entity) => (
                      <label
                        key={entity.id}
                        className={`ob-entity ${memberEntityId === entity.id ? 'is-selected' : ''}`}
                      >
                        <input
                          type="radio"
                          name="entity"
                          checked={memberEntityId === entity.id}
                          onChange={() => setMemberEntityId(entity.id)}
                        />
                        <span className="ob-entity-avatar" aria-hidden="true">
                          {entity.name.slice(0, 1).toUpperCase()}
                        </span>
                        <span className="ob-entity-copy">
                          <strong>{entity.name}</strong>
                          <small>{KIND_LABELS[entity.kind] ?? entity.kind}</small>
                        </span>
                        <span className="ob-entity-check" aria-hidden="true">✓</span>
                      </label>
                    ))
                  )}
                </div>
                <p className="ob-hint">
                  La solicitud se enviará al gestor. No serás miembro hasta que la apruebe.
                </p>
              </div>
            ) : null}

            {entityMode === 'new' ? (
              <div className="ob-grid-2">
                <label className="ob-field">
                  <span>Nombre de la entidad</span>
                  <input
                    value={entityName}
                    onChange={(e) => setEntityName(e.target.value)}
                    maxLength={120}
                    placeholder="Nombre legal o habitual"
                    required
                  />
                </label>
                <label className="ob-field">
                  <span>Tipo de entidad</span>
                  <select
                    value={entityKind}
                    onChange={(e) => setEntityKind(e.target.value as EntityKind)}
                  >
                    {Object.entries(KIND_LABELS).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </select>
                </label>
                <label className="ob-field ob-span-2">
                  <span>Correo de contacto de la entidad</span>
                  <input
                    type="email"
                    value={entityEmail}
                    onChange={(e) => setEntityEmail(e.target.value)}
                    maxLength={254}
                    placeholder="contacto@entidad.example"
                    required
                  />
                </label>
              </div>
            ) : null}
          </section>

          <section className="ob-section" aria-labelledby="ob-legal">
            <div className="ob-section-head">
              <div>
                <h2 id="ob-legal">Privacidad y visibilidad</h2>
                <p>Controlas qué se muestra y aceptas las condiciones vigentes.</p>
              </div>
            </div>
            <label className="ob-check">
              <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} required />
              <span>
                Acepto los{' '}
                {legal ? (
                  <a href={legal.terms_url} target="_blank" rel="noreferrer">
                    términos de servicio ({legal.terms_version})
                  </a>
                ) : (
                  'términos de servicio'
                )}
                .
              </span>
            </label>
            <label className="ob-check">
              <input type="checkbox" checked={privacy} onChange={(e) => setPrivacy(e.target.checked)} required />
              <span>
                Acepto la{' '}
                {legal ? (
                  <a href={legal.privacy_url} target="_blank" rel="noreferrer">
                    política de privacidad ({legal.privacy_version})
                  </a>
                ) : (
                  'política de privacidad'
                )}
                .
              </span>
            </label>
            <label className="ob-check ob-check-highlight">
              <input type="checkbox" checked={isPublic} onChange={(e) => setIsPublic(e.target.checked)} />
              <span>
                <strong>Mostrar mi nickname en la lista pública de colaboradores.</strong>
                <small>Puedes desmarcarlo ahora o cambiarlo después desde tu cuenta.</small>
              </span>
            </label>
          </section>
        </div>

        <footer className="ob-actions">
          {error ? <p className="ob-error" role="alert">{error}</p> : null}
          <div className="ob-actions-row">
            <Link className="ob-link" to="/auth/account">Cancelar</Link>
            <button className="ob-submit" type="submit" disabled={saving || !legal}>
              {saving ? 'Guardando…' : 'Guardar y continuar'}
            </button>
          </div>
        </footer>
      </form>
    </div>
  )
}
