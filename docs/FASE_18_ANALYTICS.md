# Fase 18 — Analytics por período

## Resumo

Métricas do tenant com filtro de período (7d, 30d, 90d, custom), reutilizando dados existentes (Thread, Message, Contact, AuditLog) e queries agregadas (COUNT, sem N+1).

## API

| Método | Rota | Permissão | Descrição |
|--------|------|-----------|-----------|
| GET | `/analytics/tenant` | autenticado | Analytics do tenant do usuário |

### Query params

- **period:** `7d` | `30d` | `90d` | `custom`
- **start_date**, **end_date:** obrigatórios quando `period=custom` (ISO date).

### Resposta

```json
{
  "period": "30d",
  "start": "...",
  "end": "...",
  "threads": { "total": N, "created_in_period": N },
  "messages": { "total": N, "in_period": N },
  "contacts": { "total": N, "created_in_period": N },
  "activity": { "count": N, "items": [...] }
}
```

- **threads:** total do tenant e criados no intervalo.
- **messages:** total (join Thread) e no período.
- **contacts:** total e criados no período.
- **activity:** contagem e até 50 itens de `AuditLog` do tenant no período.

## Helper

- **`get_tenant_analytics(db, tenant_id, start, end)`** em `app/analytics_tenant.py`: executa as contagens e retorna a estrutura única. Sem carregar registros completos; uso de COUNT e filtros por data.

## Frontend

- **Página:** `/analytics`
- **Acesso:** Protegida por autenticação e feature `stats` (mesmo guard do dashboard).
- **Componentes:** Seletor de período (7d, 30d, 90d, personalizado com início/fim e botão "Aplicar"), cards (threads, mensagens, contatos, eventos de atividade), tabela de atividade recente.
- Link em Perfil para "Analytics" (quando platform_admin ou tenant_admin).

## Segurança

- Não aceita `tenant_id` na query; sempre usa `user.tenant_id`. Usuário sem tenant recebe payload com zeros.

## Performance

- Uso de COUNT e filtros por `created_at`; activity limitada a 50 itens.
- Nenhum N+1; agregação feita em uma única passada por recurso.

## Testes

- `api/tests/test_analytics_fase18.py`: período 7d, período custom, agregação correta (threads totais e no período).
