# Configuração do Caddy para Roteamento Correto

## Problema

O Caddy estava servindo o frontend (HTML) em todas as rotas, incluindo rotas da API como `/resources/*`, `/debug/*`, etc. Isso impedia que o Twilio acessasse os arquivos de recursos.

## Solução

Configure o Caddy para rotear corretamente:

1. **Rotas da API** (`/api/*`) → API (porta 8000) - remove o prefixo `/api`
2. **Recursos** (`/resources/*`) → API (porta 8000) - acesso direto
3. **Webhooks** (`/webhooks/*`) → API (porta 8000) - acesso direto
4. **Debug** (`/debug/*`) → API (porta 8000) - acesso direto
5. **Test** (`/test/*`) → API (porta 8000) - acesso direto
6. **Media** (`/media/*`) → API (porta 8000) - acesso direto
7. **Health** (`/health`) → API (porta 8000) - acesso direto
8. **Tudo mais** → Frontend (porta 3000)

## Como Aplicar

### 1. Copie o Caddyfile de exemplo

```bash
sudo cp infra/Caddyfile.example /etc/caddy/Caddyfile
```

### 2. Edite o Caddyfile (se necessário)

```bash
sudo nano /etc/caddy/Caddyfile
```

Verifique se:
- O domínio está correto: `thatamimos.swaybrasil.com`
- As portas estão corretas: `localhost:8000` (API) e `localhost:3000` (Frontend)

### 3. Valide a configuração

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
```

### 4. Recarregue o Caddy

```bash
sudo systemctl reload caddy
```

Ou, se o Caddy estiver rodando diretamente:

```bash
caddy reload --config /etc/caddy/Caddyfile
```

### 5. Teste

Teste se as rotas estão funcionando:

```bash
# Deve retornar JSON (não HTML)
curl https://thatamimos.swaybrasil.com/debug/resources

# Deve retornar PNG (não HTML)
curl -I https://thatamimos.swaybrasil.com/test/binary

# Deve retornar PDF (não HTML)
curl -I "https://thatamimos.swaybrasil.com/resources/Catalogo%20agendas%20femininas.pdf"
```

## Verificação

Após aplicar a configuração, você deve ver:

- `content-type: application/json` para `/debug/resources`
- `content-type: image/png` para `/test/binary`
- `content-type: application/pdf` para `/resources/*.pdf`

Se ainda estiver retornando `content-type: text/html`, verifique:

1. Se o Caddy foi recarregado corretamente
2. Se a configuração está no local correto
3. Se as portas 8000 e 3000 estão acessíveis do Caddy
4. Os logs do Caddy: `sudo journalctl -u caddy -f`

## Estrutura da Configuração

```
thatamimos.swaybrasil.com
├── /api/*          → localhost:8000 (remove /api)
├── /resources/*    → localhost:8000
├── /webhooks/*     → localhost:8000
├── /debug/*        → localhost:8000
├── /test/*         → localhost:8000
├── /media/*        → localhost:8000
├── /health         → localhost:8000
└── /*              → localhost:3000 (frontend)
```

## Troubleshooting

### Caddy não recarrega

```bash
# Verifique o status
sudo systemctl status caddy

# Reinicie se necessário
sudo systemctl restart caddy

# Veja os logs
sudo journalctl -u caddy -n 50
```

### Portas não acessíveis

Verifique se os containers estão rodando:

```bash
# Verifique se a API está na porta 8000
curl http://localhost:8000/health

# Verifique se o frontend está na porta 3000
curl http://localhost:3000
```

### Configuração não funciona

1. Verifique a sintaxe: `sudo caddy validate --config /etc/caddy/Caddyfile`
2. Verifique os logs: `sudo journalctl -u caddy -f`
3. Teste diretamente a API: `curl http://localhost:8000/debug/resources`

