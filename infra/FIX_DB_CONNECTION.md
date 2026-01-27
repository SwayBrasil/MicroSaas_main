# 🔧 Fix: Erro de Conexão com Banco de Dados

## Problema
```
could not translate host name "db" to address: Name or service not known
```

O container da API não consegue encontrar o container do banco de dados.

## Solução

### 1. Parar todos os containers
```bash
cd /Users/macos/MicroSaas-thatamimos/infra
docker-compose down
```

### 2. Verificar se há containers órfãos
```bash
docker ps -a | grep -E "(api|db|frontend)"
```

Se houver containers parados, remova-os:
```bash
docker-compose rm -f
```

### 3. Reiniciar tudo do zero
```bash
docker-compose up -d
```

### 4. Verificar se todos os serviços estão rodando
```bash
docker-compose ps
```

Você deve ver:
- `db-1` - Status: Up (healthy)
- `api-1` - Status: Up (healthy)
- `frontend-1` - Status: Up

### 5. Verificar logs do banco
```bash
docker-compose logs db | tail -20
```

Deve aparecer:
```
LOG:  database system is ready to accept connections
```

### 6. Verificar logs da API
```bash
docker-compose logs api | tail -30
```

Deve aparecer:
```
✅ DB está pronto.
✅ Tabelas prontas.
INFO:     Application startup complete.
```

## Se ainda não funcionar

### Verificar rede Docker
```bash
docker network ls
docker network inspect infra_default
```

### Forçar recriação dos containers
```bash
docker-compose down -v  # Remove volumes também (CUIDADO: apaga dados!)
docker-compose up -d --force-recreate
```

### Verificar se o Docker Desktop está rodando
- Abra o Docker Desktop
- Verifique se está verde (rodando)
- Se não estiver, inicie o Docker Desktop

## Comandos Úteis

```bash
# Ver status de todos os containers
docker-compose ps

# Ver logs em tempo real
docker-compose logs -f

# Ver logs apenas da API
docker-compose logs -f api

# Reiniciar apenas a API
docker-compose restart api

# Reiniciar apenas o banco
docker-compose restart db

# Parar tudo
docker-compose stop

# Iniciar tudo
docker-compose start
```
