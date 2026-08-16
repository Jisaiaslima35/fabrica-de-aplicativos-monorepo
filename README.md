# 🎙️ Rádio Devocional 12

> Chat público em tempo real + Sala de Devocional Privada para a Rádio Libertação (agora renomeada como **Rádio Devocional 12**).

🔗 **Em produção**: `https://devocional12.automacaojs.us` (antigo `chat.automacaojs.us` → redirect 301 permanente)

---

## 📦 Status atual (ago/2026)

| Funcionalidade | Status |
|---|---|
| Chat público (Socket.IO) | ✅ Funcionando |
| Player de rádio integrado (AzuraCast) | ✅ Funcionando |
| Moderação | ✅ Funcionando |
| Login Google | ✅ Funcionando |
| Sala Privada "Devocional 12" (Hermes + irmão Eliseu) | ✅ Funcionando |
| TTS com voz clonada | ✅ Funcionando |
| Transcrição de mensagens | ✅ Funcionando |
| Auto-mount de vozes devocionais | ✅ Funcionando |

---

## 🛠 Stack

### Frontend (Vite/React/TS)
- **React 19** + **TypeScript**
- **Vite** (build)
- **Tailwind CSS v4** (utility classes)
- **Express** + **Socket.IO** (backend Node.js integrado)
- **Supabase** (auth + realtime) — `devocional12.automacaojs.us` ↔ Supabase project `ihwkzqjliulchfdusfcp`
- **Hermes (LLM)** — roda MiniMax-M3 no token-plan (vide `/root/.hermes/.env`)
- **MiniMax TTS** — voz clonada do Isaías via `mcp-minimax-tts`
- **Whisper** — transcrição de pedidos em áudio

### Backend Sala Privada (Flask/Python)
- **Flask** (Python 3.11+)
- **Supabase** (DB + storage)
- **TTS** (MiniMax — voz clonada do Isaías)
- **Whisper** (transcrição)
- **Sala restrita com token admin** (acesso privado)

---

## 📁 Estrutura (monorepo)

```
radio-devocional12/
├── frontend/                # Chat público (devocional12.automacaojs.us)
│   ├── src/
│   │   ├── App.tsx          # SPA: player + chat + login
│   │   ├── main.tsx         # Entry point
│   │   ├── types.ts         # TypeScript interfaces
│   │   ├── index.css        # Tailwind
│   │   └── lib/
│   │       └── supabase.ts  # Cliente Supabase
│   ├── server.ts            # Backend Express + Socket.IO
│   ├── index.html           # HTML root
│   ├── package.json         # Deps (express, react, socket.io, supabase, vite)
│   ├── vite.config.ts       # Vite config
│   ├── tsconfig.json
│   ├── metadata.json        # Studio AI metadata
│   └── assets/              # Static assets
│
├── sala-api/                # Sala privada (Flask, Python)
│   ├── server.py            # Flask app (porta 3012)
│   ├── audio_cache/         # Cache de áudio TTS gerado
│   ├── uploads/             # Uploads da sala
│   └── logs/                # Logs do servidor
│
├── .gitignore
├── .env.example             # Documenta TODAS as vars (sem valores)
└── README.md
```

---

## 🚀 Como rodar (local)

### 1. Frontend (chat público)

```bash
cd frontend
cp .env.example .env.local   # criar .env real (gitignored)
npm install
npm run dev                  # dev server
npm run build                # build produção
```

Frontend roda em `http://localhost:3011`.

### 2. Sala Privada (Flask)

```bash
cd sala-api
cp .env.example .env.local
pip install -r requirements.txt  # se existir
python3 server.py
```

Sala roda em `http://localhost:3012`.

### 3. Deploy produção

```bash
# Frontend (build + nginx)
cd frontend
npm run build
sudo cp -r dist/* /var/www/chat-radio/

# Sala (Flask como serviço systemd)
sudo systemctl restart radio-devocional12-sala
```

---

## 🌐 Rotas / Endpoints

### Frontend (`https://devocional12.automacaojs.us`)
- `/` — Chat público + player
- `/sala` — Entrar na Sala Privada (autenticado)

### Sala Privada (Flask)
- `POST /api/chat` — Envia mensagem
- `POST /api/audio/tts` — Gera TTS
- `POST /api/audio/transcribe` — Transcreve áudio
- `GET /api/admin/...` — Rotas admin (token header)

### Webhooks
- `POST /api/asaas/webhook` — Recebe notificação Asaas (se aplicável)

---

## 🔐 Segurança

- **Nenhum segredo** deve ser commitado. Use `.env.local` em cada subsistema.
- **Supabase service_role_key** é SÓ pra backend (NUNCA pro frontend).
- **Sala privada** exige `SALA_ADMIN_TOKEN` pra entrar.
- **CORS** configurado pra permitir `https://devocional12.automacaojs.us`.

---

## 📚 Skills relacionadas

- `radio-libertacao-operate` — operação geral
- `radio-pedido-paz-chat` — atendimento "pedido de paz"
- `devocional12-operate` — operação específica da sala devocional
- `voice-clone-to-radio-relay` — clonagem de voz via MiniMax

---

## 📞 Contato

- Repo: https://github.com/Jisaiaslima35/radio-devocional12
- Site em produção: https://devocional12.automacaojs.us
- Backend interno (Flask): porta 3012 no VPS 156.67.31.108
- Supabase project: `ihwkzqjliulchfdusfcp` (anon — público)
- TTS engine: MiniMax Token Plan (`MINIMAX_API_KEY`)

---

## 📜 Licença

Projeto proprietário. Não distribua sem autorização.