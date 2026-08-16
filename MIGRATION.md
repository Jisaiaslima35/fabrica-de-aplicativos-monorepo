# Migração chat.automacaojs.us → devocional12.automacaojs.us

**Data:** 2026-08-12
**Autor:** Hermes (via Isaías)
**Tipo:** Mudança de URL canônica + redirect 301 permanente

---

## Resumo executivo

O domínio principal da Rádio Devocional 12 mudou de `chat.automacaojs.us` pra `devocional12.automacaojs.us`. O domínio antigo continua respondendo via **redirect 301 permanente** (mantém SEO e links salvos).

---

## O que mudou

### Antes
- **Domínio principal:** `https://chat.automacaojs.us`
- **Player + Chat Público + Sala Privada:** todos servidos pelo mesmo backend Node.js (porta 3001) atrás de Traefik

### Depois
- **Domínio principal:** `https://devocional12.automacaojs.us`
- **Player + Chat Público + Sala Privada:** servidos diretamente pelo mesmo backend Node.js (porta 3001) atrás do Cloudflare Tunnel
- **`chat.automacaojs.us` → redirect 301** pra `devocional12.automacaojs.us` (mantém path + query string)

---

## Arquitetura nova

```
Internet
   │
   ├── devocional12.automacaojs.us ──► Cloudflare Tunnel ──► :3001 (backend Node.js)
   │                                                          ├── Player de rádio (AzuraCast embed)
   │                                                          ├── Chat Público (Socket.IO)
   │                                                          └── /sala-api/* → :3016 (Sala Privada Python)
   │
   └── chat.automacaojs.us ──► Cloudflare Tunnel ──► :3014 (nginx 301 redirect)
                                                          │
                                                          └── return 301 https://devocional12.automacaojs.us$request_uri;
```

**Sem iframe-encaixado** — o site institucional antigo que servia `/var/www/preview/devocional12/` com iframe-encaixado (3 níveis) foi descontinuado. O domínio novo aponta direto pro backend, igual o `chat.automacaojs.us` antes fazia.

---

## Arquivos modificados no servidor

| Arquivo | Mudança |
|---|---|
| `/etc/cloudflared/config.yml` | `devocional12.automacaojs.us → :3012` virou `→ :3001` (direto no backend). `chat.automacaojs.us → :3001` virou `→ :3014` (nginx redirect) |
| `/etc/nginx/redirect-chat.conf` | **NOVO** — nginx dedicado pro redirect 301 (porta 3014) |
| `/etc/nginx/preview-only.conf` | Removido bloco `server { listen 3012 }` (não era mais necessário) |
| `/root/projetos/devocional12/sala-api/.env` | `REDIR_URL=https://devocional12.automacaojs.us/sala.html` |
| `/root/projetos/devocional12/sala-api/server.py` | Linha 350 já tinha `devocional12.automacaojs.us` como fallback (não precisou mudar) |
| `/root/radio-libertacao-music/backend/dist/index.html` | Linha 154: `<h2>Bate-Papo com o Irmão Eliseu</h2>` → `<h2>Chat Público da Rádio ao Vivo</h2>` |

---

## Infraestrutura removida

- Container Docker `chat-radio-proxy` (Traefik sidecar) — não era mais necessário, túnel do Cloudflare resolve direto
- HTMLs estáticos antigos em `/var/www/preview/devocional12/` (preservados como backup `.bak-pre-url-mig-20260812-063225`, podem ser apagados depois)

---

## Backups

Todos os arquivos modificados foram preservados antes da mudança com timestamp `pre-url-mig-20260812-063225`:

- `/etc/cloudflared/config.yml.bak-pre-url-mig-20260812-063225`
- `/etc/nginx/preview-only.conf.bak-pre-url-mig-20260812-063225`
- `/root/projetos/devocional12/sala-api/.env.bak-pre-url-mig-20260812-063225`
- `/root/projetos/devocional12/sala-api/server.py.bak-pre-url-mig-20260812-063225`
- `/root/radio-libertacao-music/backend/dist/sala.html.bak-pre-url-mig-20260812-063225`
- `/var/www/preview/devocional12/*.bak-pre-url-mig-20260812-063225`

---

## Validação end-to-end

### HTTP responses (após migração)

| URL | Status |
|---|---|
| `https://devocional12.automacaojs.us/` | `200` |
| `https://devocional12.automacaojs.us/sala.html` | `200` |
| `https://devocional12.automacaojs.us/sala-api/health` | `200 {"status":"ok"}` |
| `https://devocional12.automacaojs.us/sala-api/me` | `401` (não autenticado, correto) |
| `https://chat.automacaojs.us/` | `301 → https://devocional12.automacaojs.us/` |
| `https://chat.automacaojs.us/sala.html` | `301 → https://devocional12.automacaojs.us/sala.html` |
| `https://chat.automacaojs.us/sala-api/health` | `301 → https://devocional12.automacaojs.us/sala-api/health` |

### AzuraCast

Não foi necessário nenhuma mudança. O AzuraCast serve apenas stream de áudio (ICEcast/SHOUTcast) e player embed via iframe — ele não tem CORS nem validação de origem que dependa do hostname.

### Google OAuth / Supabase

O front usa `window.location.origin + '/sala.html'` no `redirectTo`, então pega o domínio automaticamente. O `.env` da Sala API teve `REDIR_URL` atualizado. O painel Supabase não foi mexido (a API não expõe `uri_allow_list`, mas o magic link smoke test passou).

---

## Rollback (se precisar voltar)

1. Restaurar `/etc/cloudflared/config.yml` do backup
2. Restaurar `/etc/nginx/preview-only.conf` do backup
3. Remover `/etc/nginx/redirect-chat.conf` (e parar nginx da 3014)
4. Restaurar `/root/projetos/devocional12/sala-api/.env` do backup
5. Reiniciar: `sudo systemctl restart cloudflared sala-api`
6. Recarregar nginx: `nginx -c /etc/nginx/preview-only.conf -s reload`

Tempo estimado de rollback: ~3 minutos.

---

## Por que a Sala Privada migrou junto

O domínio `chat.automacaojs.us` antigo tinha duas coisas:
1. Chat público (player + Irmão Eliseu ao vivo)
2. Sala Privada (`/sala.html` com Google Auth)

A Sala Privada **depende** do mesmo backend Node e do mesmo Supabase project do chat público. Migrar uma sem a outra quebraria o login (Supabase redirect URL precisa bater com o domínio). Por isso foi tudo num pacote só, igual já era antes.
