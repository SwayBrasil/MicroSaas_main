// Base URL: VITE_API_BASE_URL, ou localhost:8000 em dev, ou "/api" em produção (proxy)
const isLocalhost =
  typeof window !== "undefined" &&
  (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1");
export const BASE_URL =
  (import.meta as any).env?.VITE_API_BASE_URL ||
  (isLocalhost ? "http://localhost:8000" : "/api");

/** Branding do tenant (resposta /me) */
export type TenantBranding = {
  title?: string | null;
  company_name?: string | null;
  logo_url?: string | null;
  favicon_url?: string | null;
  primary_color?: string | null;
};

export type TenantMe = {
  id: number;
  slug: string;
  name: string;
  branding?: TenantBranding | null;
};

export type PlanMe = {
  id: number;
  key: string;
  name: string;
  status: string;
};

export type MeResponse = {
  id: number;
  email: string;
  tenant_id?: number | null;
  tenant?: TenantMe | null;
  features?: Record<string, boolean> | null;
  plan?: PlanMe | null;
  limits?: Record<string, number> | null;
  role?: string | null;
  is_platform_admin?: boolean;
  is_tenant_admin?: boolean;
};

/** Resposta do login (redirect_url para uso pós-login) */
export type LoginResponse = {
  token: string;
  tenant_id?: number | null;
  tenant_slug?: string | null;
  tenant_name?: string | null;
  redirect_url?: string | null;
};

/** Tipos (threads / chat) */
export type Thread = {
  id: number | string;
  title?: string;
  origin?: string | null;
  lead_score?: number | null;
  lead_level?: "frio" | "morno" | "quente" | null;
  metadata?: any;
  human_takeover?: boolean;
  contact_name?: string | null;
  last_message?: string | null;
  last_message_at?: string | null;
  created_at?: string | null;
};

export type Message = {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  is_human?: boolean;
  media_url?: string | null;
  media_type?: "audio" | "image" | "document" | null;
  media_filename?: string | null;
  media_mime_type?: string | null;
};

/** Cabeçalhos com token JWT */
function authHeaders() {
  const token = localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** 401 em request autenticada: limpa token e redireciona ao login. 403 não força logout (permissão/feature). */
function handleSessionInvalid(res: Response, init?: RequestInit) {
  const hasAuth = init?.headers && String((init.headers as Record<string, string>).Authorization || "").startsWith("Bearer ");
  if (res.status === 401 && hasAuth) {
    localStorage.removeItem("token");
    if (typeof window !== "undefined") window.location.hash = "#/login";
  }
}

/** Corpo de erro 403/4xx quando a API retorna JSON (ex.: plan_limit_reached, feature_not_enabled) */
export type ApiErrorBody = { error?: string; message?: string; feature?: string };

/** Erro com status para compatibilidade com código que checa error?.response?.status (ex.: 404) */
export class ApiError extends Error {
  status: number;
  response: { status: number };
  /** Corpo parseado do JSON de erro (detail) quando disponível */
  body?: ApiErrorBody;
  constructor(message: string, status: number, body?: ApiErrorBody) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.response = { status };
    this.body = body;
  }
}

/** HTTP helper: camada única; 401 limpa sessão e redireciona; erros têm .status e .response. */
async function http<T = any>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    handleSessionInvalid(res, init);
    const text = await res.text().catch(() => "");
    let body: ApiErrorBody | undefined;
    let message = text || `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(text) as { detail?: ApiErrorBody | string };
      if (parsed?.detail && typeof parsed.detail === "object") {
        body = parsed.detail;
        message = body.message || message;
      } else if (typeof parsed?.detail === "string") {
        message = parsed.detail;
      }
    } catch {
      /* ignore */
    }
    throw new ApiError(message, res.status, body);
  }
  return (await res.json()) as T;
}

/* =========================
 * Auth
 * =======================*/
/** Envia erro do frontend para o backend (observabilidade). Não usa auth; fire-and-forget. */
export function reportFrontendError(payload: { message: string; stack?: string; url?: string; user_agent?: string }) {
  try {
    fetch(`${BASE_URL}/frontend-errors`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: payload.message || "unknown",
        stack: payload.stack ?? undefined,
        url: payload.url ?? (typeof window !== "undefined" ? window.location.href : undefined),
        user_agent: payload.user_agent ?? (typeof navigator !== "undefined" ? navigator.userAgent : undefined),
      }),
    }).catch(() => {});
  } catch (_) {}
}

export async function loginRequest(email: string, password: string) {
  return http<LoginResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function getMe() {
  return http<MeResponse>("/me", { headers: { ...authHeaders() } });
}

/** Fase 14: invalida sessão no backend (session_invalid_before = now). */
export async function logoutRequest() {
  return http<{ success: boolean }>("/auth/logout", { method: "POST", headers: { ...authHeaders() } });
}

/** Convite (Fase 13): validar token — endpoint público */
export type InviteValidateOut = { tenant_name: string; email: string; role: string; expires_at: string; valid: boolean };
export async function getInviteByToken(token: string) {
  return http<InviteValidateOut>(`/auth/invite/${encodeURIComponent(token)}`);
}

/** Aceitar convite — público. Retorna { token, user_id, tenant_id } */
export async function acceptInvite(token: string, payload: { password: string }) {
  return http<{ token: string; user_id: number; tenant_id: number | null }>(
    `/auth/invite/${encodeURIComponent(token)}/accept`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

/** Criar convite (admin) */
export async function createTenantInvite(tenantId: number | string, payload: { email: string; role: string }) {
  return http<{ invite_id: number; email: string; role: string; expires_at: string; message: string }>(
    `/admin/tenants/${tenantId}/invites`,
    { method: "POST", headers: { ...authHeaders() }, body: JSON.stringify(payload) }
  );
}

/** Fase 15: listagem de convites do tenant */
export type InviteListItem = {
  id: number;
  email: string;
  role: string;
  created_at: string | null;
  expires_at: string | null;
  accepted_at: string | null;
  cancelled_at: string | null;
  status: "pending" | "accepted" | "expired" | "cancelled";
};
export async function getTenantInvites(tenantId: number | string) {
  return http<InviteListItem[]>(`/admin/tenants/${tenantId}/invites`, { headers: { ...authHeaders() } });
}

/** Fase 15: cancelar convite */
export async function cancelTenantInvite(tenantId: number | string, inviteId: number) {
  return http<{ success: boolean; message: string }>(
    `/admin/tenants/${tenantId}/invites/${inviteId}/cancel`,
    { method: "POST", headers: { ...authHeaders() } }
  );
}

/** Fase 15: reenviar convite (novo token e e-mail) */
export async function resendTenantInvite(tenantId: number | string, inviteId: number) {
  return http<{ success: boolean; expires_at: string; message: string }>(
    `/admin/tenants/${tenantId}/invites/${inviteId}/resend`,
    { method: "POST", headers: { ...authHeaders() } }
  );
}

/* =========================
 * Threads / Mensagens
 * =======================*/
export async function listThreads() {
  return http<Thread[]>("/threads", { headers: { ...authHeaders() } });
}

export async function createThread(title?: string) {
  return http<Thread>("/threads", {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ title }),
  });
}

export async function deleteThread(threadId: string | number) {
  return http<void>(`/threads/${threadId}`, {
    method: "DELETE",
    headers: { ...authHeaders() },
  });
}

export async function getMessages(threadId: string | number) {
  return http<Message[]>(`/threads/${threadId}/messages`, {
    headers: { ...authHeaders() },
  });
}

export async function postMessage(threadId: string | number, content: string) {
  return http<any>(`/threads/${threadId}/messages`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ content }),
  });
}

/** ✅ updateThread — usado no Chat e no Kanban (persistir lead_level/origin/score) */
export async function updateThread(
  threadId: number | string,
  body: Partial<{ origin: string; lead_score: number; lead_level: "frio" | "morno" | "quente" }>
) {
  return http<Thread>(`/threads/${threadId}`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(body),
  });
}

/* =========================
 * Recursos extras usados no Chat
 * (se o backend não tiver, eles não serão chamados)
 * =======================*/

/** Alterna “assumir conversa (humano)” */
export async function setTakeover(threadId: number | string, active: boolean) {
  return http<any>(`/threads/${threadId}/takeover`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ active }),
  });
}

/** Envia resposta humana explícita (fora da IA) */
export async function postHumanReply(threadId: number | string, content: string) {
  return http<any>(`/threads/${threadId}/human-reply`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ content }),
  });
}

/** URL do SSE para stream de mensagens do thread (usa token no query). */
export function sseUrlForThread(threadId: number | string) {
  const token = localStorage.getItem("token") || "";
  return `${BASE_URL}/threads/${threadId}/stream?token=${encodeURIComponent(token)}`;
}

/* =========================
 * Tasks (CRUD persistido)
 * =======================*/
export type Task = {
  id: number | string;
  title: string;
  status: "open" | "done";
  due_date?: string | null;
  notes?: string | null;
  created_at?: string | null;
};
export function listTasks() {
  return http<Task[]>("/tasks", { headers: { ...authHeaders() } });
}
export function createTask(payload: { title: string; due_date?: string | null; notes?: string | null }) {
  return http<Task>("/tasks", {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}
export function updateTask(id: number | string, patch: Partial<Task>) {
  return http<Task>(`/tasks/${id}`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(patch),
  });
}
export function deleteTask(id: number | string) {
  return http<void>(`/tasks/${id}`, { method: "DELETE", headers: { ...authHeaders() } });
}

/* =========================
 * CRM / Contacts
 * =======================*/
export type ContactTag = { id: number; tag: string; created_at: string };
export type ContactNote = { id: number; content: string; created_at: string; user_id: number };
export type ContactReminder = { id: number; message: string; due_date: string; completed: boolean; created_at: string };
export type Contact = {
  id: number;
  thread_id: number;
  name?: string | null;
  email?: string | null;
  phone?: string | null;
  company?: string | null;
  total_orders: number;
  total_spent: number;
  average_ticket?: number | null;
  most_bought_products?: unknown;
  last_interaction_at?: string | null;
  created_at: string;
  updated_at: string;
  tags: ContactTag[];
  notes: ContactNote[];
  reminders: ContactReminder[];
};
export function getContactByThread(threadId: number) {
  return http<Contact>(`/contacts/thread/${threadId}`, { headers: { ...authHeaders() } });
}
export function getContact(contactId: number) {
  return http<Contact>(`/contacts/${contactId}`, { headers: { ...authHeaders() } });
}
export function listContacts() {
  return http<Contact[]>("/contacts", { headers: { ...authHeaders() } });
}
export function updateContact(contactId: number, patch: Partial<Contact>) {
  return http<Contact>(`/contacts/${contactId}`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(patch),
  });
}
export function addContactTag(contactId: number, tag: string) {
  return http<ContactTag>(`/contacts/${contactId}/tags`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ tag }),
  });
}
export function removeContactTag(contactId: number, tagId: number) {
  return http<void>(`/contacts/${contactId}/tags/${tagId}`, { method: "DELETE", headers: { ...authHeaders() } });
}
export function addContactNote(contactId: number, content: string) {
  return http<ContactNote>(`/contacts/${contactId}/notes`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ content }),
  });
}
export function deleteContactNote(contactId: number, noteId: number) {
  return http<void>(`/contacts/${contactId}/notes/${noteId}`, { method: "DELETE", headers: { ...authHeaders() } });
}
export function createContactReminder(contactId: number, message: string, dueDate: string) {
  return http<ContactReminder>(`/contacts/${contactId}/reminders`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ message, due_date: dueDate }),
  });
}
export function updateContactReminder(contactId: number, reminderId: number, completed: boolean) {
  return http<ContactReminder>(`/contacts/${contactId}/reminders/${reminderId}`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify({ completed }),
  });
}

/* =========================
 * Stats / Profile / Usage (dashboard, profile)
 * =======================*/
export type MessagesByDay = { date: string; user: number; assistant: number };
export type StatsResponse = {
  threads: number;
  user_messages: number;
  assistant_messages: number;
  total_messages: number;
  last_activity: string | null;
  messages_by_day?: MessagesByDay[];
  avg_assistant_response_ms?: number | null;
  lead_levels?: { quente: number; morno: number; frio: number; desconhecido?: number };
  messages_by_hour?: number[];
  threads_growth?: { date: string; count: number }[];
  origin_distribution?: { origin: string; count: number }[];
  response_rate?: number;
  [key: string]: unknown;
};
export async function getStats() {
  return http<StatsResponse>("/stats", { headers: { ...authHeaders() } });
}

export type ProfileDTO = {
  id: string | number;
  email: string;
  name?: string;
  plan?: string;
  created_at?: string | null;
  last_activity_at?: string | null;
};
export async function getProfile(): Promise<ProfileDTO> {
  try {
    const data = await http<MeResponse & { plan?: { name?: string; key?: string }; created_at?: string; last_activity_at?: string }>("/me", { headers: { ...authHeaders() } });
    const plan = data.plan;
    const planStr = typeof plan === "object" && plan !== null ? (plan.name ?? plan.key ?? "Trial") : (plan ?? "Trial");
    return {
      id: data.id,
      email: data.email ?? "",
      name: data.email ?? "Usuário",
      plan: planStr,
      created_at: (data as any).created_at ?? null,
      last_activity_at: (data as any).last_activity_at ?? null,
    };
  } catch {
    return { id: "-", email: "", name: "Usuário", plan: "Trial", created_at: null, last_activity_at: null };
  }
}

export type UsageDTO = { threads_total: number; messages_total: number; user_sent: number; assistant_sent: number };
export async function getUsage(): Promise<UsageDTO> {
  try {
    const s = await getStats();
    return {
      threads_total: s.threads ?? 0,
      messages_total: s.total_messages ?? 0,
      user_sent: s.user_messages ?? 0,
      assistant_sent: s.assistant_messages ?? 0,
    };
  } catch {
    return { threads_total: 0, messages_total: 0, user_sent: 0, assistant_sent: 0 };
  }
}

/* =========================
 * Admin — tenants e features (Fase 4b)
 * =======================*/
export type TenantAdminListItem = {
  id: number;
  slug: string;
  name: string;
  status: string;
  created_at?: string | null;
};

export type TenantAdminOut = {
  id: number;
  slug: string;
  name: string;
  status: string;
  features: Record<string, boolean>;
  usage_vs_limits?: {
    agents?: { used: number; limit: number; remaining: number; percent: number };
    internal_users?: { used: number; limit: number; remaining: number; percent: number };
    [key: string]: { used: number; limit: number; remaining: number; percent: number } | undefined;
  };
};

export function getTenants() {
  return http<TenantAdminListItem[]>("/admin/tenants", { headers: { ...authHeaders() } });
}

export function getTenant(id: number | string) {
  return http<TenantAdminOut>(`/admin/tenants/${id}`, { headers: { ...authHeaders() } });
}

export type TenantCreateBody = {
  name: string;
  slug: string;
  status?: string;
  plan_key?: string;
  admin_email?: string;
  admin_password?: string;
  admin_name?: string;
};

export function createTenant(payload: TenantCreateBody) {
  return http<TenantAdminListItem>(
    "/admin/tenants",
    { method: "POST", headers: { ...authHeaders() }, body: JSON.stringify(payload) }
  );
}

/* =========================
 * Admin — agents (tenant)
 * =======================*/
export type AgentOut = {
  id: number;
  tenant_id: number;
  name: string;
  slug?: string | null;
  whatsapp_provider?: string | null;
  whatsapp_phone_e164?: string | null;
  zapi_instance_id?: string | null;
  owner_user_id?: number | null;
  prompt_source?: string | null;
  prompt_text?: string | null;
  welcome_message?: string | null;
  settings?: Record<string, unknown> | null;
  is_active: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export type AgentCreateBody = {
  name: string;
  slug?: string;
  whatsapp_provider?: string;
  whatsapp_phone_e164?: string;
  zapi_instance_id?: string;
  prompt_text?: string;
  welcome_message?: string;
  owner_user_id?: number;
  settings?: Record<string, unknown>;
};

export type AgentUpdateBody = Partial<AgentCreateBody>;

export function getTenantAgents(tenantId: number | string) {
  return http<AgentOut[]>(`/admin/tenants/${tenantId}/agents`, { headers: { ...authHeaders() } });
}

export function getTenantAgent(tenantId: number | string, agentId: number) {
  return http<AgentOut>(`/admin/tenants/${tenantId}/agents/${agentId}`, { headers: { ...authHeaders() } });
}

export type TenantSetupStatus = {
  branding_configured: boolean;
  has_active_agent: boolean;
  smtp_configured: boolean;
  has_extra_user: boolean;
  invite_sent: boolean;
  has_activity: boolean;
};

export function getTenantSetupStatus(tenantId: number | string) {
  return http<TenantSetupStatus>(`/admin/tenants/${tenantId}/setup-status`, { headers: { ...authHeaders() } });
}

export type TenantGoLiveCheck = {
  ok: boolean;
  tenant_id: number;
  has_plan: boolean;
  has_branding: boolean;
  has_active_agent: boolean;
  has_active_user: boolean;
  onboarding_ok: boolean;
  billing_blocked: boolean;
  warnings: string[];
};

export function getTenantGoLiveCheck(tenantId: number | string) {
  return http<TenantGoLiveCheck>(`/admin/tenants/${tenantId}/go-live-check`, { headers: { ...authHeaders() } });
}

/** Readiness para deploy/orquestração (não exige autenticação). */
export type ReadinessResponse = {
  ok: boolean;
  app_env: string;
  database: boolean;
  has_platform_admin: boolean;
  has_plans: boolean;
  stripe_configured: boolean;
  smtp_configured: boolean;
  debug_protected?: boolean;
  warnings: string[];
};

export function getReadiness() {
  return http<ReadinessResponse>("/readiness");
}

export function createTenantAgent(tenantId: number | string, payload: AgentCreateBody) {
  return http<AgentOut>(`/admin/tenants/${tenantId}/agents`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}

export function updateTenantAgent(tenantId: number | string, agentId: number, payload: AgentUpdateBody) {
  return http<AgentOut>(`/admin/tenants/${tenantId}/agents/${agentId}`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}

export function deactivateTenantAgent(tenantId: number | string, agentId: number) {
  return http<AgentOut>(`/admin/tenants/${tenantId}/agents/${agentId}/deactivate`, {
    method: "PATCH",
    headers: { ...authHeaders() },
  });
}

export function reactivateTenantAgent(tenantId: number | string, agentId: number) {
  return http<AgentOut>(`/admin/tenants/${tenantId}/agents/${agentId}/reactivate`, {
    method: "PATCH",
    headers: { ...authHeaders() },
  });
}

export function updateTenantFeatures(
  id: number | string,
  payload: { features: Record<string, boolean> }
) {
  return http<{ success: boolean; features: Record<string, boolean> }>(
    `/admin/tenants/${id}/features`,
    {
      method: "PATCH",
      headers: { ...authHeaders() },
      body: JSON.stringify(payload),
    }
  );
}

/* =========================
 * Admin — planos (Fase 5)
 * =======================*/
export type PlanListItem = { id: number; key: string; name: string; status: string; description?: string | null };
export type PlanDetail = PlanListItem & {
  stripe_product_id?: string | null;
  stripe_price_id?: string | null;
  features: Record<string, boolean>;
  limits: Record<string, number>;
};
export type TenantPlanResponse = {
  tenant_id: number;
  plan: { id: number; key: string; name: string; status: string } | null;
  limits: Record<string, number>;
  features?: Record<string, boolean>;
};

export function getPlans() {
  return http<PlanListItem[]>("/admin/plans", { headers: { ...authHeaders() } });
}

export function getPlan(id: number | string) {
  return http<PlanDetail>(`/admin/plans/${id}`, { headers: { ...authHeaders() } });
}

export function updatePlan(id: number | string, payload: { name?: string; description?: string; status?: string; stripe_product_id?: string | null; stripe_price_id?: string | null }) {
  return http<PlanDetail>(`/admin/plans/${id}`, { method: "PATCH", headers: { ...authHeaders() }, body: JSON.stringify(payload) });
}

export function updatePlanFeatures(id: number | string, payload: { features: Record<string, boolean> }) {
  return http<{ success: boolean; features: Record<string, boolean> }>(`/admin/plans/${id}/features`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}

export function updatePlanLimits(id: number | string, payload: { limits: Record<string, number> }) {
  return http<{ success: boolean; limits: Record<string, number> }>(`/admin/plans/${id}/limits`, {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}

export function getTenantPlan(tenantId: number | string) {
  return http<TenantPlanResponse>(`/admin/tenants/${tenantId}/plan`, { headers: { ...authHeaders() } });
}

export function updateTenantPlan(tenantId: number | string, payload: { plan_key: string }) {
  return http<{ success: boolean; plan: PlanMe; limits: Record<string, number> }>(
    `/admin/tenants/${tenantId}/plan`,
    { method: "PATCH", headers: { ...authHeaders() }, body: JSON.stringify(payload) }
  );
}

/* =========================
 * Billing (Fase 6)
 * =======================*/
export type BillingInfo = {
  stripe_customer_id?: string | null;
  stripe_subscription_id?: string | null;
  stripe_price_id?: string | null;
  billing_status: string;
  current_period_start?: string | null;
  current_period_end?: string | null;
  cancel_at_period_end: boolean;
  grace_until?: string | null;
  billing_override_status?: string | null;
  billing_override_reason?: string | null;
};

export type BillingState = {
  status: string;
  is_active: boolean;
  is_grace: boolean;
  should_block: boolean;
  reason: string | null;
  grace_until?: string | null;
  override_status?: string | null;
  override_reason?: string | null;
};

export type UsageAlert = { level: "ok" | "warning" | "critical"; percent: number; message: string | null };

export type UsageVsLimit = { used: number; limit: number; remaining: number; percent: number };

export type BillingMeResponse = {
  plan: { id: number; key: string; name: string; status: string } | null;
  billing: BillingInfo;
  limits: Record<string, number>;
  usage: {
    agents_count: number;
    internal_users_count: number;
    threads_month_count: number;
    messages_month_count: number;
    contacts_count: number;
  };
  usage_vs_limits?: Record<string, UsageVsLimit>;
  usage_alerts?: Record<string, UsageAlert>;
  billing_state?: BillingState;
};

export type TenantBillingAdminResponse = {
  tenant_id: number;
  tenant: { id: number; slug: string; name: string };
  plan: { id: number; key: string; name: string; status: string } | null;
  billing: BillingInfo;
  limits: Record<string, number>;
  usage: BillingMeResponse["usage"];
};

export function getBillingMe() {
  return http<BillingMeResponse>("/billing/me", { headers: { ...authHeaders() } });
}

/** Uso do tenant (agents e usuários vs limites). Para alertas e UI. */
export type TenantUsage = { agents_used: number; agents_limit: number; users_used: number; users_limit: number };
export function getTenantUsage() {
  return http<TenantUsage>("/tenant/usage", { headers: { ...authHeaders() } });
}

export function createCheckoutSession(planKey: string) {
  return http<{ url: string }>("/billing/checkout-session", {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify({ plan_key: planKey }),
  });
}

export function createPortalSession() {
  return http<{ url: string }>("/billing/portal-session", {
    method: "POST",
    headers: { ...authHeaders() },
  });
}

export function getTenantBilling(tenantId: number | string) {
  return http<TenantBillingAdminResponse>(`/admin/tenants/${tenantId}/billing`, {
    headers: { ...authHeaders() },
  });
}

export type TenantBillingStateResponse = {
  tenant_id: number;
  plan: { id: number; key: string; name: string; status: string } | null;
  billing: BillingInfo;
  billing_state: BillingState;
  usage: BillingMeResponse["usage"];
  usage_vs_limits: Record<string, UsageVsLimit>;
  usage_alerts?: Record<string, UsageAlert>;
  limits: Record<string, number>;
};

export function getTenantBillingState(tenantId: number | string) {
  return http<TenantBillingStateResponse>(`/admin/tenants/${tenantId}/billing-state`, {
    headers: { ...authHeaders() },
  });
}

export function updateTenantBillingOverride(
  tenantId: number | string,
  payload: { override_status: "force_active" | "force_blocked" | null; reason?: string | null }
) {
  return http<{ success: boolean; billing_override_status: string | null; billing_override_reason: string | null; billing_state: BillingState }>(
    `/admin/tenants/${tenantId}/billing/override`,
    { method: "PATCH", headers: { ...authHeaders() }, body: JSON.stringify(payload) }
  );
}

/* =========================
 * Auditoria (Fase 9)
 * =======================*/
export type AuditLogOut = {
  id: number;
  tenant_id: number | null;
  user_id: number | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  message: string | null;
  payload: Record<string, unknown> | null;
  created_at: string;
};

export function getAuditList(params?: { tenant_id?: number; action?: string; resource_type?: string; limit?: number }) {
  const search = new URLSearchParams();
  if (params?.tenant_id != null) search.set("tenant_id", String(params.tenant_id));
  if (params?.action) search.set("action", params.action);
  if (params?.resource_type) search.set("resource_type", params.resource_type);
  if (params?.limit != null) search.set("limit", String(params.limit));
  const q = search.toString();
  return http<AuditLogOut[]>(`/admin/audit${q ? `?${q}` : ""}`, { headers: { ...authHeaders() } });
}

export function getTenantAudit(tenantId: number | string, params?: { action?: string; resource_type?: string; limit?: number }) {
  const search = new URLSearchParams();
  if (params?.action) search.set("action", params.action);
  if (params?.resource_type) search.set("resource_type", params.resource_type);
  if (params?.limit != null) search.set("limit", String(params.limit));
  const q = search.toString();
  return http<AuditLogOut[]>(`/admin/tenants/${tenantId}/audit${q ? `?${q}` : ""}`, { headers: { ...authHeaders() } });
}

export type TenantUserOut = { id: number; email: string; tenant_id: number | null; role: string; is_active?: boolean; created_at?: string | null };
export type TenantUserCreatePayload = { email: string; password: string; role: string };
export function getTenantUsers(tenantId: number | string) {
  return http<TenantUserOut[]>(`/admin/tenants/${tenantId}/users`, { headers: { ...authHeaders() } });
}
export function createTenantUser(tenantId: number | string, payload: TenantUserCreatePayload) {
  return http<TenantUserOut>(`/admin/tenants/${tenantId}/users`, {
    method: "POST",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}
export function deactivateTenantUser(tenantId: number | string, userId: number) {
  return http<TenantUserOut>(`/admin/tenants/${tenantId}/users/${userId}/deactivate`, {
    method: "PATCH",
    headers: { ...authHeaders() },
  });
}
export function reactivateTenantUser(tenantId: number | string, userId: number) {
  return http<TenantUserOut>(`/admin/tenants/${tenantId}/users/${userId}/reactivate`, {
    method: "PATCH",
    headers: { ...authHeaders() },
  });
}
export function updateTenantUserRole(tenantId: number | string, userId: number, payload: { role: string }) {
  return http<{ success: boolean; user_id: number; role: string }>(
    `/admin/tenants/${tenantId}/users/${userId}/role`,
    { method: "PATCH", headers: { ...authHeaders() }, body: JSON.stringify(payload) }
  );
}

/* =========================
 * Notificações (Fase 9)
 * =======================*/
export type InternalNotificationOut = {
  id: number;
  tenant_id: number | null;
  level: string;
  title: string;
  message: string;
  read: boolean;
  created_at: string;
};

export function getNotificationsMe(limit?: number) {
  return http<InternalNotificationOut[]>(
    `/notifications/me${limit != null ? `?limit=${limit}` : ""}`,
    { headers: { ...authHeaders() } }
  );
}

export function markNotificationRead(notificationId: number) {
  return http<{ success: boolean; id: number }>(
    `/notifications/${notificationId}/read`,
    { method: "PATCH", headers: { ...authHeaders() } }
  );
}

/* =========================
 * Dashboard (Fase 16)
 * =======================*/
export type TenantDashboardResponse = {
  tenant: { id: number; name: string; slug: string } | null;
  plan: { id: number; key: string; name: string; status: string } | null;
  billing: Record<string, unknown> | null;
  billing_state: Record<string, unknown> | null;
  usage: Record<string, number> | null;
  usage_vs_limits: Record<string, { used: number; limit: number; remaining: number; percent: number }> | null;
  usage_alerts: Record<string, { level: string; percent: number; message?: string }> | null;
  users: { total: number; active: number; inactive: number; pending_invites: number };
  agents: { total: number };
  threads: { total: number; month: number };
  contacts: { total: number };
  recent_activity: Array<{ id: number; action: string; resource_type: string; message?: string; created_at?: string; tenant_id?: number }>;
  notifications: InternalNotificationOut[];
  setup_status?: {
    branding_configured: boolean;
    has_active_agent: boolean;
    smtp_configured: boolean;
    has_extra_user: boolean;
    invite_sent: boolean;
    has_activity: boolean;
  } | null;
};
/** Alias para compatibilidade com páginas que usavam api.ts */
export type TenantDashboardData = TenantDashboardResponse;

export function getTenantDashboard() {
  return http<TenantDashboardResponse>("/dashboard/tenant", { headers: { ...authHeaders() } });
}

export type PlatformDashboardResponse = {
  totals: { tenants: number; active_tenants: number; inactive_tenants: number; users: number; agents: number; threads: number; contacts: number };
  billing: { active: number; trialing: number; past_due: number; canceled: number; blocked: number };
  usage_alerts: { warning_tenants: number; critical_tenants: number };
  invites: { pending: number; expired: number; accepted_recent: number };
  recent_activity: Array<{ id: number; action: string; resource_type: string; message?: string; created_at?: string; tenant_id?: number }>;
  top_attention_tenants: Array<{ tenant_id: number; name: string; slug: string; problem: string }>;
};

export function getPlatformDashboard() {
  return http<PlatformDashboardResponse>("/dashboard/platform", { headers: { ...authHeaders() } });
}

/* =========================
 * Tenant Settings (Fase 17)
 * =======================*/
export type TenantSettingsResponse = {
  id: number;
  tenant_id: number;
  created_at?: string;
  updated_at?: string;
  brand_name?: string | null;
  brand_logo_url?: string | null;
  primary_color?: string | null;
  secondary_color?: string | null;
  smtp_host?: string | null;
  smtp_port?: number | null;
  smtp_user?: string | null;
  smtp_from?: string | null;
  smtp_enabled: boolean;
  timezone?: string | null;
  language?: string | null;
  notifications_enabled: boolean;
  default_agent_prompt?: string | null;
  agent_response_style?: string | null;
  agent_temperature?: number | null;
};

export function getTenantSettings() {
  return http<TenantSettingsResponse>("/tenant/settings", { headers: { ...authHeaders() } });
}

export function updateTenantSettings(payload: Partial<TenantSettingsResponse> & { smtp_password?: string }) {
  return http<TenantSettingsResponse>("/tenant/settings", {
    method: "PATCH",
    headers: { ...authHeaders() },
    body: JSON.stringify(payload),
  });
}

export function testTenantEmail() {
  return http<{ success: boolean; error?: string }>("/tenant/settings/test-email", {
    method: "POST",
    headers: { ...authHeaders() },
  });
}

/* =========================
 * Analytics (Fase 18)
 * =======================*/
export type TenantAnalyticsResponse = {
  period: string;
  start: string | null;
  end: string | null;
  threads: { total: number; created_in_period: number };
  messages: { total: number; in_period: number };
  contacts: { total: number; created_in_period: number };
  activity: { count: number; items: Array<{ id: number; action: string; resource_type: string; message?: string; created_at?: string }> };
};

export function getTenantAnalytics(params: { period?: string; start_date?: string; end_date?: string }) {
  const search = new URLSearchParams();
  if (params.period) search.set("period", params.period);
  if (params.start_date) search.set("start_date", params.start_date);
  if (params.end_date) search.set("end_date", params.end_date);
  const q = search.toString();
  return http<TenantAnalyticsResponse>(`/analytics/tenant${q ? `?${q}` : ""}`, { headers: { ...authHeaders() } });
}
