# Fase 17 — Self-service do tenant (TenantSettings)

## Resumo

Configuração self-service do tenant: branding, SMTP, preferências operacionais e configurações do agente, gerenciadas pelo próprio tenant admin sem alterações manuais no backend.

## Modelagem

### TenantSettings

- **Tabela:** `tenant_settings`
- **Relação:** 1:1 com `Tenant` (`tenant_id` unique)
- **Campos:**
  - **Base:** `id`, `tenant_id`, `created_at`, `updated_at`
  - **Branding:** `brand_name`, `brand_logo_url`, `primary_color`, `secondary_color`
  - **SMTP:** `smtp_host`, `smtp_port`, `smtp_user`, `smtp_password`, `smtp_from`, `smtp_enabled`
  - **Operacional:** `timezone`, `language`, `notifications_enabled`
  - **Agente:** `default_agent_prompt`, `agent_response_style`, `agent_temperature`

`smtp_password` nunca é retornado em nenhum endpoint (GET/PATCH).

## Migração

- A tabela é criada via `Base.metadata.create_all` (modelo importado em `main.py`).
- Registro é criado sob demanda no primeiro GET ou PATCH em `/tenant/settings` (get-or-create por `tenant_id`).

## API

| Método | Rota | Permissão | Descrição |
|--------|------|-----------|-----------|
| GET | `/tenant/settings` | tenant_admin | Retorna configurações (sem `smtp_password`) |
| PATCH | `/tenant/settings` | tenant_admin | Atualização parcial |
| POST | `/tenant/settings/test-email` | tenant_admin | Envia e-mail de teste com SMTP configurado |

- **GET:** Cria registro de `TenantSettings` se não existir para o `tenant_id` do usuário.
- **PATCH:** Apenas campos enviados são atualizados; senha só é alterada se enviada no body.
- **test-email:** Usa SMTP das configurações do tenant; retorna `{ success, error? }`.

## Frontend

- **Página:** `/settings`
- **Acesso:** Somente usuários com perfil tenant_admin (ou platform_admin).
- **Seções:** Branding, SMTP (com botão "Testar envio de e-mail"), Operacional, Agente.
- Link em Perfil: "Configurações do tenant".

## Segurança

- Sempre usa `user.tenant_id`; não há parâmetro `tenant_id` na API.
- Apenas `tenant_admin` ou `platform_admin` podem acessar/alterar (dependency `require_tenant_admin`).

## Testes

- `api/tests/test_tenant_settings.py`: criação automática (get-or-create), update parcial, ausência de `smtp_password` na saída.
