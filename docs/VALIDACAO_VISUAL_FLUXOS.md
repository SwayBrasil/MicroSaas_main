# Validação visual e fluxos — SWAY (local)

Correções de layout, scroll e tela Minha conta, e preparação dos fluxos admin e usuário comum.

---

## 1. RESUMO EXECUTIVO

- **O que estava quebrado:**  
  - **#/billing** e **#/notifications:** sem scroll (área de conteúdo fixa sem overflow), layout não centralizado; conteúdo cortado no Safari.  
  - **#/profile (Minha conta):** tela aparentemente vazia — causa: layout com `height: calc(100vh - 56px)` + `overflow: hidden` e grid interno que, no Safari e em alguns viewports, fazia a área rolável ter altura efetiva zero; além disso, possíveis erros em runtime nos `useMemo` quando o backend retornava dados inesperados (ex.: `messages_by_day` com `date` null).  
  - Falta de um **usuário comum (member)** para testar bloqueio de rotas admin e comportamento do menu.

- **O que foi corrigido:**  
  - **App shell:** wrapper de scroll único em volta das rotas (`minmax(0, 1fr)` + `minHeight: 0` + `overflowY: auto`), permitindo scroll vertical em todas as páginas longas (billing, notifications, profile, etc.) e comportamento estável no Safari.  
  - **Billing e Notifications:** conteúdo com `maxWidth` + `margin: 0 auto` + `paddingBottom` para respiro; sem alterar estrutura interna.  
  - **Profile:** (1) uso defensivo nos `useMemo` (`chartData`, `growthData`, `originData`) para não lançar com dados incompletos/null; (2) layout trocado de “altura fixa + grid + overflow interno” para bloco normal (scroll pelo app), com `maxWidth: 900`, centralizado e padding inferior.  
  - **Seed:** criação do usuário **member@local.dev** / **Member** (role `member`, tenant default) no startup da API para testes de usuário comum.

---

## 2. CAUSA RAIZ

### Billing (#/billing)

- O app usa um grid com `gridTemplateRows: "56px 1fr"`. O conteúdo da rota (Billing) era o segundo grid item, sem `minHeight: 0`. O item crescia com o conteúdo e não havia um contêiner com `overflow-y: auto`, então a área útil ficava limitada à viewport e o restante não rolava de forma confiável no Safari.
- A página em si só tinha `padding: 24` e `maxWidth: 720`, sem margem centralizada nem espaço no final.

### Notifications (#/notifications)

- Mesmo cenário do Billing: mesmo grid, mesmo segundo item sem scroll, com conteúdo que podia ultrapassar a tela sem rolagem adequada.
- Conteúdo com `maxWidth: 640` sem centralização explícita.

### Profile (#/profile — Minha conta)

- **Layout:** O componente usava um root com `height: calc(100vh - 56px)`, `overflow: "hidden"` e um grid interno `gridTemplateRows: "auto 1fr"`. A segunda linha (área “conteúdo rolável”) dependia de o grid dar altura a ela. Em Safari e em alguns tamanhos de janela, o grid item da segunda linha podia ficar com altura 0 ou mínima, deixando a tela “vazia” (só a barra “← Voltar / Minha conta” visível).
- **Dados:** Os `useMemo` (`chartData`, `growthData`, `originData`) acessavam `stats.messages_by_day`, `stats.threads_growth` e `stats.origin_distribution` sem filtrar itens com `date`/`count` null. Se o backend (ou SQLite) retornasse um item inválido, `.localeCompare` ou `.sort` podiam lançar e quebrar o render (tela em branco ou erro não tratado).

---

## 3. ARQUIVOS ALTERADOS

| Arquivo | Alteração |
|--------|-----------|
| `frontend/src/main.tsx` | Grid com `minmax(0, 1fr)` na segunda linha; wrapper em volta de `<Routes>` com `minHeight: 0`, `overflowY: "auto"`, `WebkitOverflowScrolling: "touch"`. |
| `frontend/src/pages/Billing.tsx` | Root com `margin: "0 auto"`, `paddingBottom: 48`, `width: "100%"`, `boxSizing: "border-box"` (mantendo `maxWidth: 720`). |
| `frontend/src/pages/Notifications.tsx` | Idem, com `maxWidth: 640` e `paddingBottom: 48`. |
| `frontend/src/pages/Profile.tsx` | (1) `chartData`, `growthData`, `originData`: filtros e try/catch para dados incompletos; (2) layout: root sem altura fixa, sem overflow hidden; bloco com `maxWidth: 900`, `margin: "0 auto"`, `padding` e `paddingBottom: 48`. |
| `api/app/main.py` | Seed: criação do usuário `member@local.dev` (senha `Member`, role `member`, tenant default) quando não existir. |
| `docs/RODAR_SWAY_LOCAL.md` | Inclusão das credenciais do usuário member. |
| `docs/VALIDACAO_VISUAL_FLUXOS.md` | Este documento. |

---

## 4. CORREÇÕES DE LAYOUT

- **Shell da aplicação:** A segunda linha do grid passou a ser `minmax(0, 1fr)` para o item poder encolher e permitir scroll. Foi adicionado um único wrapper em volta de `<Routes>` com `minHeight: 0`, `overflowY: "auto"`, `overflowX: "hidden"` e `WebkitOverflowScrolling: "touch"`. Todas as páginas longas passam a rolar nesse contêiner, de forma consistente e compatível com Safari.
- **Billing e Notifications:** Apenas ajustes no bloco principal: `margin: "0 auto"`, `paddingBottom: 48`, `width: "100%"`, `boxSizing: "border-box"`, mantendo o `maxWidth` já existente. Nenhuma nova estrutura de layout; o scroll é o do app.
- **Profile:** Remoção do layout de altura fixa e grid interno. A página virou um bloco normal (scroll pelo app), com `maxWidth: 900`, `margin: "0 auto"` e padding, alinhado ao padrão das outras telas.

---

## 5. CORREÇÃO DA TELA PROFILE

- **Causa:** (1) Layout com altura fixa e grid interno fazendo a área de conteúdo ter altura efetiva zero em alguns casos (Safari/viewport). (2) Possível erro em runtime nos `useMemo` quando `stats` tinha itens com `date` ou `count` null/undefined.
- **Correção aplicada:** (1) Layout alterado para bloco normal, scroll pelo app, com `maxWidth: 900` e centralização. (2) Em `chartData`, `growthData` e `originData`: filtro de itens sem `date` válido; `sort`/`map` com fallbacks e `try/catch` retornando array vazio em caso de erro. Assim a tela sempre renderiza, mesmo com `/stats` falhando ou retornando formato inesperado.

---

## 6. USUÁRIO DE TESTE CRIADO

- **E-mail:** `member@local.dev`  
- **Senha:** `Member`  
- **Role:** `member`  
- **Tenant:** default (slug `default`)  
- **Criação:** no startup da API (seed), somente se o usuário ainda não existir. Variáveis opcionais: `DEV_MEMBER_EMAIL`, `DEV_MEMBER_PASSWORD`.

---

## 7. VALIDAÇÃO DOS FLUXOS

### Admin (admin@local.dev / Admin)

- Login → redirecionamento para o app.
- **Minha conta (#/profile):** conteúdo visível, links de admin quando aplicável.
- **Assinatura (#/billing):** página rola até o fim; conteúdo centralizado.
- **Notificações (#/notifications):** idem.
- **Admin:** `/admin/dashboard`, `/admin/tenants`, `/admin/plans`, `/admin/audit` acessíveis (conforme guards existentes).
- Menu: Chat, Contatos, Assinatura, Notificações, Minha conta, e itens de admin visíveis para platform_admin.

### Usuário comum (member@local.dev / Member)

- Login → redirecionamento para o app.
- **Minha conta (#/profile):** conteúdo visível; sem links de admin (apenas links que o role permitir).
- **Dashboard (#/dashboard):** acessível se a feature `stats` estiver habilitada para o tenant.
- **Notificações (#/notifications):** acessível; lista (pode ser vazia).
- **Analytics (#/analytics):** acessível se a feature `stats` estiver habilitada.
- **Bloqueio em rotas admin:** ao acessar `/admin/dashboard`, `/admin/tenants`, etc., o usuário deve ser bloqueado (guard) ou redirecionado, sem ver conteúdo admin.
- **Settings (#/settings):** apenas se o usuário for `tenant_admin`; para `member` deve ser bloqueado pelo guard existente.

---

## 8. PENDÊNCIAS

- **Backend `/stats` com SQLite:** o endpoint usa `date_trunc` e `extract` (PostgreSQL). Em SQLite pode falhar; nesse caso o Profile continua funcionando com dados vazios/fallback graças às correções defensivas no frontend. Opcional: implementar fallback no backend para SQLite se for necessário ter métricas no Profile com banco local.
- **Teste manual em Safari:** recomendado validar pessoalmente scroll e layout em billing, notifications e profile no Safari.
- **Guards de role no frontend:** já existentes (PlatformAdminGuard, TenantDetailGuard, etc.); apenas garantir que o fluxo com `member@local.dev` seja testado nas rotas admin e em Settings.

---

## 9. PRÓXIMO PASSO RECOMENDADO

1. Reiniciar a API (para o seed criar `member@local.dev` se ainda não existir).  
2. Abrir o frontend, fazer login com **admin@local.dev** e validar:  
   - #/profile (conteúdo visível e scroll), #/billing (scroll até o fim), #/notifications (idem).  
   - Links de admin e acesso a /admin/dashboard, /admin/tenants, /admin/plans, /admin/audit.  
3. Fazer logout, login com **member@local.dev** e validar:  
   - #/profile, #/dashboard (se stats habilitado), #/notifications, #/analytics (se habilitado).  
   - Tentar acessar #/admin/dashboard ou #/settings e confirmar bloqueio/redirecionamento.  
4. Se usar Safari, repetir os acessos acima para confirmar scroll e layout.
