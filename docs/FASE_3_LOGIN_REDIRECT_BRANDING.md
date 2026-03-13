# Fase 3 — Login central, redirect por tenant e branding dinâmico

## 1. RESUMO EXECUTIVO

**O que foi implementado**

- **Login central + redirect:** O backend passa a devolver `redirect_url` no login quando o usuário tem tenant e `PUBLIC_BASE_URL` está configurado. O frontend, após login bem-sucedido, redireciona para `redirect_url` quando existir (ex.: `https://app.swaybrasil.com/#/chat`); caso contrário segue para `/#/chat` via React Router. Estratégia adotada: **mesmo domínio com path/hash (Opção A)** — sem subdomínio por tenant nesta fase, para evitar complexidade de sessão/cookies.
- **Branding dinâmico:** O branding do tenant é lido de `tenant.settings["branding"]` (title, company_name, logo_url, favicon_url, primary_color). O endpoint `/me` retorna o tenant com um objeto `branding` opcional. O frontend aplica esse branding ao carregar o usuário: `document.title`, favicon, variáveis CSS `--brand`, `--brand-2`, `--primary-color`, e exibe `company_name` e `logo_url` no header e nome padrão "Sway" na tela de login quando não há tenant.
- **Base visual white-label:** AppHeader e fluxo de auth passam a usar `tenant` e `tenant.branding`; o nome exibido no header é `tenant?.branding?.company_name ?? "Sway"` e o logo usa `tenant?.branding?.logo_url` quando existir. A tela de login continua com a marca SWAY como fallback (usuário ainda não autenticado).

**Estratégia de login/redirect escolhida**

- **Opção A — Mesmo domínio com path/hash:** Login em uma URL única (ex.: `https://app.swaybrasil.com/#/login`). Após login, `redirect_url` pode ser `https://app.swaybrasil.com/#/chat` (ou a mesma origem + `/#/chat`). Não foi implementado subdomínio por tenant (ex.: `thatamimos.swaybrasil.com`) para não exigir configuração de cookies entre subdomínios nem CORS adicional nesta fase. O frontend usa HashRouter; a âncora `/#/chat` já identifica a aplicação. Em uma fase futura pode-se evoluir para subdomínio por tenant se necessário.

**Branding dinâmico**

- Backend: branding em `tenant.settings["branding"]` (sem nova tabela). Campos: `title`, `company_name`, `logo_url`, `favicon_url`, `primary_color`.
- Frontend: ao carregar `/me`, o auth context guarda `tenant`; um `useEffect` aplica title, favicon e variáveis CSS. AppHeader usa `company_name` e `logo_url` do tenant; fallback "Sway" e ícone SVG quando não há branding.

---

## 2. ARQUIVOS ALTERADOS

| Arquivo | Alterações |
|--------|------------|
| `api/app/schemas.py` | `BrandingOut` (title, company_name, logo_url, favicon_url, primary_color); `TenantOut` com campo opcional `branding`. |
| `api/app/main.py` | `_tenant_branding_from_settings(tenant)`, `_build_redirect_url(tenant_slug)`; login retorna `redirect_url`; `/me` retorna tenant com `branding` preenchido a partir de `tenant.settings["branding"]`. |
| `frontend/src/lib/api.ts` | Tipos `TenantBranding`, `TenantMe`, `MeResponse`, `LoginResponse`; `loginRequest` e `getMe` tipados com esses tipos. |
| `frontend/src/auth.tsx` | Contexto com `tenant`; após login usa `redirect_url` (full redirect) ou chama `getMe()` e navega para `/chat`; `useEffect` que aplica branding (title, favicon, `--brand`, `--primary-color`) quando `tenant` muda. |
| `frontend/src/components/AppHeader.tsx` | Uso de `tenant` do auth; `companyName = tenant?.branding?.company_name ?? "Sway"`; logo: `tenant?.branding?.logo_url` (img) ou ícone SVG. |
| `frontend/src/pages/Login.tsx` | Constante `DEFAULT_APP_NAME = "Sway"` para o nome exibido na tela de login (fallback quando não autenticado). |

---

## 3. LOGIN E REDIRECT

**Backend**

- `POST /auth/login`: continua retornando `token`, `tenant_id`, `tenant_slug`, `tenant_name` e agora também `redirect_url`.
- `redirect_url` é preenchido apenas quando o usuário tem `tenant_slug` e a variável de ambiente `PUBLIC_BASE_URL` está definida: `redirect_url = f"{PUBLIC_BASE_URL.rstrip('/')}/#/chat"`. Se `PUBLIC_BASE_URL` estiver vazio ou o usuário não tiver tenant, `redirect_url` vem `None`.
- Nenhuma alteração na geração do JWT nem na validação; apenas inclusão de `redirect_url` na resposta.

**Frontend**

- Após `loginRequest` bem-sucedido, o frontend grava o token e:
  - Se `res.redirect_url` existir: faz `window.location.href = res.redirect_url` (recarrega a página no destino; em seguida o app carrega, o token está no localStorage e o `getMe()` no auth preenche user + tenant e aplica branding).
  - Se não: chama `getMe()`, atualiza user e tenant no estado, e navega com `navigate("/chat", { replace: true })`.
- Estrutura de URL: o app usa HashRouter; a rota de login é `/#/login` e a do chat `/#/chat`. A URL completa de redirect fica `{PUBLIC_BASE_URL}/#/chat` (ex.: `https://app.swaybrasil.com/#/chat`).

**Fallback**

- Se `redirect_url` não vier na resposta (tenant ausente ou `PUBLIC_BASE_URL` não configurado), o frontend não redireciona para URL externa e apenas navega para `/#/chat` e preenche user/tenant via `getMe()`.

---

## 4. /ME E BRANDING

**Armazenamento**

- O branding não usa tabela nova. Fica em `tenant.settings` (JSON/JSONB), chave `"branding"`, com estrutura opcional:
  - `title`: string (ex.: "Thatamimos · Painel")
  - `company_name`: string (ex.: "Thatamimos")
  - `logo_url`: string (URL do logo para o header)
  - `favicon_url`: string (URL do favicon)
  - `primary_color`: string (ex.: "#2563eb" para cor principal)
- Se `tenant.settings` for `None` ou não contiver `"branding"` ou for inválido, o backend retorna `tenant.branding` como `null`.

**Backend**

- Em `/me`, quando o usuário tem `tenant_id`, o backend carrega o tenant e monta `TenantOut` com `branding=_tenant_branding_from_settings(tenant)`.
- `_tenant_branding_from_settings(tenant)` lê `tenant.settings`; se for dict e tiver chave `"branding"` também dict, retorna um `BrandingOut` com os campos acima; senão retorna `None`.

**Frontend**

- `getMe()` retorna `MeResponse` com `tenant?: TenantMe | null`; `TenantMe` inclui `branding?: TenantBranding | null`.
- O `AuthProvider` guarda `tenant` no estado e, em um `useEffect` que depende de `tenant`, aplica:
  - `document.title`: `tenant?.branding?.title` ou "SWAY · Atendimento com IAs Verticais"
  - Favicon: se `tenant?.branding?.favicon_url`, atualiza o `<link rel="icon">`; senão usa `/img/sway_logo.jpeg`
  - Variáveis CSS no `document.documentElement`: se `tenant?.branding?.primary_color`, define `--brand`, `--brand-2`, `--primary-color`; senão remove para voltar ao valor do CSS.

---

## 5. FRONTEND WHITE-LABEL BASE

**Componentes dinâmicos**

- **AppHeader:** Nome exibido ao lado do logo = `tenant?.branding?.company_name ?? "Sway"`. Logo = `tenant?.branding?.logo_url` (tag `<img>`) se existir; caso contrário, ícone SVG padrão SWAY.
- **Auth / layout:** Título da página, favicon e cor principal passam a depender de `tenant.branding` após o usuário autenticado e `/me` carregado.

**O que continua fixo**

- Tela de login: exibe "Sway" (constante `DEFAULT_APP_NAME`) e o ícone SVG padrão; não há tenant antes do login.
- Rotas, layout geral, cores secundárias e demais estilos continuam como no design atual; apenas `--brand`, `--brand-2` e `--primary-color` são sobrescritos quando o tenant tem `primary_color`.

**Preparado para a próxima fase**

- Branding centralizado em `tenant.settings["branding"]` e exposto em `/me`; frontend já consome e aplica. Para evoluir: mais campos em `branding` (ex.: cor secundária, tema claro/escuro), ou feature flags por tenant, sem quebrar o que já existe.

---

## 6. COMPATIBILIDADE

- **Cenário atual (um tenant default, usuário com tenant_id):** O seed da Fase 2a associa o usuário ao tenant default. O login continua funcionando; se `PUBLIC_BASE_URL` não estiver definido, `redirect_url` será `None` e o frontend apenas navega para `/#/chat` e chama `getMe()`, preenchendo tenant (e branding se existir em `tenant.settings`).
- **Sem branding configurado:** Se `tenant.settings["branding"]` não existir, `tenant.branding` vem `null`; o frontend usa título padrão, favicon padrão, "Sway" no header e ícone SVG. Nenhum erro.
- **Legacy sem tenant_id:** Usuário sem `tenant_id` continua logando; `redirect_url` será `None` (pois não há tenant_slug); o frontend não redireciona por URL completa e navega para `/#/chat`. No `/me`, `tenant` virá `null` e o header mostrará "Sway".

---

## 7. LIMITES DESTA ETAPA

- **Subdomínio por tenant:** Não implementado. Login e app usam a mesma origem (ou a definida por `PUBLIC_BASE_URL`); não há redirecionamento para `thatamimos.swaybrasil.com` etc.
- **Feature flags / módulos por tenant:** Não implementados; apenas branding visual.
- **Tenant_actions / plugins:** Não implementados.
- **Alteração de branding na tela de login (pré-auth):** A tela de login sempre mostra a marca SWAY; não há “página pública por tenant” nem domínio/subdomínio que identifique o tenant antes do login.
- **Configuração de branding na UI:** Não há tela de administração para editar `tenant.settings["branding"]`; a configuração é feita no banco (ou por script/API) diretamente em `tenant.settings`.

---

## 8. PRÓXIMO PASSO RECOMENDADO

- **Fase 3b ou 4:**
  - Painel ou API para configurar `tenant.settings["branding"]` (e eventualmente outros settings).
  - Opcional: suporte a subdomínio por tenant (ex.: `{tenant_slug}.swaybrasil.com`) com configuração de DNS e, se necessário, cookies/domínio.
  - Feature flags por tenant e módulos (ex.: CRM, catálogo) ativáveis por tenant.
- **Melhorias opcionais:** Mais campos de branding (cor secundária, logo para login); tema claro/escuro por tenant; e/ou página de login customizável por tenant quando houver identificação do tenant antes do login (ex.: por subdomínio ou path).
