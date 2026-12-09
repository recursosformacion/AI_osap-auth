/**
 * Cliente de la API de osap-auth. Los componentes NO llaman a fetch directamente;
 * usan estas funciones.
 */

import { httpClient } from './httpClient'
import type {
  CompleteAuthorizationInput,
  CompleteAuthorizationResponse,
  EntityKind,
  EntityListItem,
  EntityRequestInfo,
  LegalCurrent,
  LoginResponse,
  MessageResponse,
  RegisterResponse,
  SessionInfo,
  SocialProvidersResponse,
  UserMe,
} from './types'

export interface RegisterInput {
  email: string
  password: string
  name?: string
}

export const authApi = {
  register(input: RegisterInput): Promise<RegisterResponse> {
    return httpClient.post<RegisterResponse>('/auth/register', input)
  },
  verifyEmail(token: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/verify-email', { token })
  },
  resendVerification(email: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/resend-verification', { email })
  },
  validateReturnTo(returnTo: string): Promise<{ allowed: boolean }> {
    return httpClient.get<{ allowed: boolean }>(
      `/auth/return-to/validate?return_to=${encodeURIComponent(returnTo)}`,
    )
  },
  login(email: string, password: string): Promise<LoginResponse> {
    return httpClient.post<LoginResponse>('/auth/login', { email, password })
  },
  completeAuthorization(input: CompleteAuthorizationInput): Promise<CompleteAuthorizationResponse> {
    return httpClient.post<CompleteAuthorizationResponse>('/auth/authorize/complete', input)
  },
  getSocialProviders(): Promise<SocialProvidersResponse> {
    return httpClient.get<SocialProvidersResponse>('/auth/oauth/providers')
  },
  refresh(refreshToken: string): Promise<LoginResponse> {
    return httpClient.post<LoginResponse>('/auth/refresh', { refresh_token: refreshToken })
  },
  logout(): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/logout')
  },
  logoutAll(): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/logout-all')
  },
  getSessions(): Promise<SessionInfo[]> {
    return httpClient.get<SessionInfo[]>('/auth/sessions')
  },
  revokeSession(id: string): Promise<MessageResponse> {
    return httpClient.delete<MessageResponse>(`/auth/sessions/${id}`)
  },
  getMe(): Promise<UserMe> {
    return httpClient.get<UserMe>('/auth/me')
  },
  getLegalCurrent(): Promise<LegalCurrent> {
    return httpClient.get<LegalCurrent>('/auth/legal/current')
  },
  completeOnboarding(input: {
    name: string
    nickname?: string
    terms_version: string
    privacy_version: string
    entity_id?: string
    entity_name?: string
    entity_kind?: EntityKind
    entity_email?: string
    phone?: string
  }): Promise<UserMe> {
    return httpClient.post<UserMe>('/auth/onboarding', input)
  },
  updateNewsPreferences(input: {
    news_opt_in: boolean
    news_language: string
    news_languages: string[]
    news_topics: string[]
  }): Promise<UserMe> {
    return httpClient.put<UserMe>('/auth/me/news', input)
  },
  updateMyPhone(phone: string | null): Promise<UserMe> {
    return httpClient.put<UserMe>('/auth/me/phone', { phone })
  },
  listEntities(): Promise<EntityListItem[]> {
    return httpClient.get<EntityListItem[]>('/auth/entities')
  },
  updateMyEntity(input: {
    action: 'join' | 'leave' | 'represent'
    entity_id?: string
    entity_name?: string
    entity_kind?: EntityKind
    entity_email?: string
  }): Promise<UserMe> {
    return httpClient.put<UserMe>('/auth/me/entity', input)
  },
  listEntityRequests(): Promise<EntityRequestInfo[]> {
    return httpClient.get<EntityRequestInfo[]>('/auth/me/entity-requests')
  },
  decideEntityRequest(id: string, action: 'approve' | 'reject'): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>(`/auth/me/entity-requests/${id}/decision`, {
      action,
    })
  },
  setPublicConsent(value: boolean): Promise<UserMe> {
    return httpClient.put<UserMe>('/auth/me/public-consent', { value })
  },
  changePassword(currentPassword: string, newPassword: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/me/password', {
      current_password: currentPassword,
      new_password: newPassword,
    })
  },
  requestPasswordReset(email: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/password-reset/request', { email })
  },
  confirmPasswordReset(token: string, newPassword: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/password-reset/confirm', {
      token,
      new_password: newPassword,
    })
  },
  changeEmail(email: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/me/email', { email })
  },
  confirmChangeEmail(token: string): Promise<MessageResponse> {
    return httpClient.post<MessageResponse>('/auth/change-email/confirm', { token })
  },
  deleteAccount(): Promise<MessageResponse> {
    return httpClient.delete<MessageResponse>('/auth/me')
  },
  adminListUsers(): Promise<UserMe[]> {
    return httpClient.get<UserMe[]>('/auth/admin/users')
  },
  adminGetUser(id: string): Promise<UserMe> {
    return httpClient.get<UserMe>(`/auth/admin/users/${id}`)
  },
  adminCreateUser(input: {
    email: string
    password: string
    name?: string
    roles: string[]
  }): Promise<UserMe> {
    return httpClient.post<UserMe>('/auth/admin/users', input)
  },
  adminUpdateUser(
    id: string,
    input: { name?: string | null; nickname?: string | null; roles?: string[]; status?: string },
  ): Promise<UserMe> {
    return httpClient.patch<UserMe>(`/auth/admin/users/${id}`, input)
  },
  adminDeleteUser(id: string): Promise<MessageResponse> {
    return httpClient.delete<MessageResponse>(`/auth/admin/users/${id}`)
  },
}
