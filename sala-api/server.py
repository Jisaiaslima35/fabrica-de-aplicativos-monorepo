#!/usr/bin/env python3
"""
Devocional 12 — Sala Devocional Privada API
=============================================
Backend isolado (porta 3013) para gerenciamento de:
  - Auth via Supabase (magic link)
  - Conversas individuais (histórico, isolamento por usuário)
  - Áudio + transcrição (faster-whisper, mesmo do chat público)
  - Integração com catálogo de e-books (Leitor Inteligente)
  - Sugestão de e-books baseada em keywords

Stack: ThreadingHTTPServer (mesmo padrão dos 6 microserviços do Leitor)
Persistência: Supabase (profiles + sala_messages + RLS)
Auth: Supabase Auth (magic link por email)
Hermes: perfil radio-libertacao (até E13 renomear)
"""
import json, os, re, sys, time, uuid, subprocess, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, parse_qs

# --- Config ---
ENV_PATH = Path(__file__).parent / '.env'
ENV = {}
for line in ENV_PATH.read_text().splitlines():
    line = line.strip()
    if line and not line.startswith('#') and '=' in line:
        ENV[line.split('=', 1)[0]] = line.split('=', 1)[1]

SUPABASE_URL = ENV['SUPABASE_URL']
SUPABASE_ANON = ENV['SUPABASE_ANON_KEY']
SUPABASE_SR = ENV['SUPABASE_SERVICE_ROLE']
SALA_TRANSCRIBE_PATH = ENV['SALA_TRANSCRIBE_PATH']
HERMES_BIN = ENV['HERMES_BIN']
HERMES_PROFILE = ENV['HERMES_PROFILE']
HERMES_TIMEOUT = int(ENV['HERMES_TIMEOUT'])
SALA_AUDIO_CACHE = Path(ENV['SALA_AUDIO_CACHE'])
SALA_AUDIO_CACHE.mkdir(parents=True, exist_ok=True)
SALA_LOG = Path(__file__).parent / 'logs' / 'sala-api.log'
SALA_LOG.parent.mkdir(parents=True, exist_ok=True)

# --- Logger ---
def log(msg):
    ts = time.strftime('%Y-%m-%d %H:%M:%S')
    line = f'[{ts}] {msg}\n'
    SALA_LOG.open('a').write(line)
    sys.stdout.write(line)
    sys.stdout.flush()

# --- Supabase HTTP helpers ---
def supabase_request(method, path, *, headers=None, body=None, anon=False):
    """Make a Supabase REST API call. Returns parsed JSON or raw text."""
    url = f'{SUPABASE_URL}{path}'
    h = {
        'apikey': SUPABASE_ANON if anon else SUPABASE_SR,
        'Authorization': f'Bearer {SUPABASE_SR}' if not anon else f'Bearer {SUPABASE_ANON}',
        'Content-Type': 'application/json',
    }
    if headers:
        h.update(headers)
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, headers=h, method=method)
    try:
        with urlopen(req, timeout=30) as r:
            raw = r.read()
            if not raw:
                return None
            try:
                return json.loads(raw)
            except Exception:
                return raw.decode('utf-8', errors='ignore')
    except HTTPError as e:
        err_body = e.read().decode('utf-8', errors='ignore')
        log(f'[supabase] {method} {path} → {e.code}: {err_body[:300]}')
        return {'__error': e.code, '__body': err_body}

def supabase_as_user(method, path, access_token, *, body=None):
    """Make a Supabase REST API call as the authenticated user (RLS enforced)."""
    url = f'{SUPABASE_URL}{path}'
    h = {
        'apikey': SUPABASE_ANON,
        'Authorization': f'Bearer {access_token}',
        'Content-Type': 'application/json',
    }
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, headers=h, method=method)
    try:
        with urlopen(req, timeout=30) as r:
            raw = r.read()
            if not raw:
                return None
            try:
                return json.loads(raw)
            except Exception:
                return raw.decode('utf-8', errors='ignore')
    except HTTPError as e:
        err_body = e.read().decode('utf-8', errors='ignore')
        log(f'[supabase-as-user] {method} {path} → {e.code}: {err_body[:300]}')
        return {'__error': e.code, '__body': err_body}

# --- Bearer extraction ---
def get_bearer(headers):
    auth = headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return None
    return auth[7:].strip()

def get_user_id(access_token):
    """Get user_id from a Supabase access token. Returns (user_id, email) or (None, None)."""
    if not access_token:
        return None, None
    # /auth/v1/user endpoint returns the user object from the token
    url = f'{SUPABASE_URL}/auth/v1/user'
    h = {'apikey': SUPABASE_ANON, 'Authorization': f'Bearer {access_token}'}
    req = Request(url, headers=h, method='GET')
    try:
        with urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
            return data.get('id'), data.get('email')
    except Exception as e:
        log(f'[get_user_id] erro: {e}')
        return None, None

# --- Hermes call ---
def call_hermes(prompt, label='sala'):
    """Call Hermes as the radio-libertacao profile. Returns the text response."""
    try:
        result = subprocess.run(
            [HERMES_BIN, '-p', HERMES_PROFILE, '-z', prompt],
            capture_output=True, text=True, timeout=HERMES_TIMEOUT,
            env={**os.environ, 'PYTHONPATH': '', 'PYTHONHOME': ''},
        )
        if result.returncode != 0:
            log(f'[hermes] {label} exit={result.returncode} stderr={result.stderr[:300]}')
            return ''
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        log(f'[hermes] {label} timeout after {HERMES_TIMEOUT}s')
        return ''
    except Exception as e:
        log(f'[hermes] {label} erro: {e}')
        return ''

# --- E-book suggestion (E10: lê do Supabase) ---
# Cakto URLs não estão no schema Supabase ebooks → mapping manual
CAKTO_URLS = {
    'o-poder-do-habito':           'https://pay.cakto.com.br/t95tyc7',
    'biblia-dake-galatas':         'https://pay.cakto.com.br/3d8h8s5',
    'fabricante-de-lagrimas':      'https://pay.cakto.com.br/t95tyc7',
    'o-sono-do-meu-bebe':          'https://pay.cakto.com.br/3d8h8s5',
}
# Categorias (palavras-chave) — mapeamento slug → keywords
CATEGORY_KEYWORDS = {
    'desenvolvimento': ['habito', 'rotina', 'mudanca', 'comportamento', 'disciplina', 'meta', 'produtividade', 'foco'],
    'relacionamentos': ['romance', 'familia', 'emocao', 'superação', 'coracao', 'relacionamento', 'casal', 'pais'],
    'educacional':    ['bebe', 'sono', 'crianca', 'filhos', 'educacao', 'aprendizado'],
    'biblia':         ['biblia', 'galatas', 'fé', 'espirito', 'graca', 'oracao', 'estudo', 'versiculo', 'salmo'],
}

_ebook_cache = {'ts': 0.0, 'data': []}
EBOOK_TTL = 300  # 5 min

def fetch_ebooks_from_supabase():
    """Busca ebooks publicados no Supabase com cache de 5min."""
    now = time.time()
    if now - _ebook_cache['ts'] < EBOOK_TTL and _ebook_cache['data']:
        return _ebook_cache['data']
    # SELECT apenas campos públicos + filtra publicados
    path = '/rest/v1/ebooks?select=slug,title,author,description,cover_url,price_cents&is_published=eq.true&order=title.asc'
    rows = supabase_request('GET', path)
    if not isinstance(rows, list):
        log(f'[ebooks] supabase falhou: {rows}')
        return _ebook_cache['data']  # retorna cache velho se existir
    out = []
    for r in rows:
        slug = r.get('slug', '')
        if not slug:
            continue
        price_cents = r.get('price_cents') or 0
        # Se tem preço na tabela usa; senão usa mapping Cakto como fallback
        if price_cents > 0:
            price_str = f'R$ {price_cents / 100:.2f}'.replace('.', ',')
        else:
            price_str = 'Grátis'
        # Auto-derive keywords de title+description+author
        text_blob = f"{r.get('title','')} {r.get('description','')} {r.get('author','')}".lower()
        keywords = []
        for cat_words in CATEGORY_KEYWORDS.values():
            for w in cat_words:
                if w in text_blob and w not in keywords:
                    keywords.append(w)
        out.append({
            'slug': slug,
            'title': r.get('title', ''),
            'author': r.get('author', ''),
            'desc': r.get('description', ''),
            'cover': r.get('cover_url') or f'https://isaias.automacaojs.us/assets/cover-{slug}.svg',
            'cakto_url': CAKTO_URLS.get(slug, ''),
            'price': price_str,
            'keywords': keywords,
        })
    _ebook_cache['ts'] = now
    _ebook_cache['data'] = out
    log(f'[ebooks] cache refreshed: {len(out)} ebooks publicados')
    return out

def suggest_ebook(text):
    """Sugere um e-book baseado em keywords no texto do usuário."""
    if not text:
        return None
    catalog = fetch_ebooks_from_supabase()
    t = text.lower()
    best = None
    best_score = 0
    for ebook in catalog:
        score = sum(1 for k in ebook.get('keywords', []) if k in t)
        # Bonus: match em title/author/desc
        for field in ('title', 'author', 'desc'):
            blob = (ebook.get(field) or '').lower()
            for word in t.split():
                w = word.strip('.,!?;:()[]{}"\'')
                if len(w) > 4 and w in blob:
                    score += 1
        if score > best_score:
            best_score = score
            best = ebook
    if best and best_score > 0:
        return {
            'slug': best['slug'],
            'title': best['title'],
            'author': best['author'],
            'cover': best['cover'],
            'desc': best['desc'],
            'cakto_url': best['cakto_url'],
            'price': best['price'],
        }
    return None

# --- Multimodal upload (simplified) ---
def save_upload(headers, rfile, upload_dir):
    """Save multipart upload. Returns (filename, content) or (None, error)."""
    upload_dir.mkdir(parents=True, exist_ok=True)
    content_length = int(headers.get('Content-Length', 0))
    if content_length == 0:
        return None, 'no content'
    if content_length > 10 * 1024 * 1024:
        return None, 'file too large (max 10MB)'
    raw = rfile.read(content_length)
    # Naive: parse boundary
    ctype = headers.get('Content-Type', '')
    m = re.match(r'multipart/form-data;\s*boundary=(.+)$', ctype)
    if not m:
        return None, 'expected multipart/form-data'
    boundary = m.group(1).strip().strip('"').encode()
    delim = b'--' + boundary
    parts = raw.split(delim)
    for part in parts:
        if b'filename=' not in part:
            continue
        # Header section ends with \r\n\r\n
        hdr_blob, _, body = part.partition(b'\r\n\r\n')
        body = body.rstrip(b'\r\n')
        if not body:
            continue
        ext = '.webm'
        if b'Content-Type: audio/' in hdr_blob:
            ct_m = re.search(rb'Content-Type:\s*audio/(\w+)', hdr_blob)
            if ct_m:
                ext = '.' + ct_m.group(1).decode()
        fname = f'{uuid.uuid4().hex}{ext}'
        path = upload_dir / fname
        path.write_bytes(body)
        return str(path), None
    return None, 'no file part found'

# --- HTTP handler ---
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
        self.send_header('Access-Control-Allow-Methods', 'POST, GET, OPTIONS')
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        # /sala-api/* → /api/sala/* (Traefik proxy rewrite)
        if path.startswith('/sala-api/'):
            rest = path[len('/sala-api/'):]
            path = '/api/sala/' + rest if rest else '/api/sala/'
        if path == '/health':
            return self.send_json(200, {'status': 'ok', 'service': 'devocional12-sala', 'port': int(ENV['SALA_API_PORT'])})
        if path == '/api/sala/health':
            return self.send_json(200, {'status': 'ok', 'service': 'devocional12-sala', 'port': int(ENV['SALA_API_PORT'])})
        if path == '/api/sala/me':
            return self.handle_me()
        if path == '/api/sala/history':
            return self.handle_history(u)
        if path == '/api/sala/ebooks':
            return self.send_json(200, {'ebooks': fetch_ebooks_from_supabase()})
        return self.send_json(404, {'error': 'not found', 'path': path})

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path
        # /sala-api/* → /api/sala/* (Traefik proxy rewrite)
        if path.startswith('/sala-api/'):
            rest = path[len('/sala-api/'):]
            path = '/api/sala/' + rest if rest else '/api/sala/'
        if path == '/api/sala/auth':
            return self.handle_auth_request()
        if path == '/api/sala/auth/verify':
            return self.handle_auth_verify()
        if path == '/api/sala/auth/set-password':
            return self.handle_auth_set_password()
        if path == '/api/sala/message':
            return self.handle_message()
        if path == '/api/sala/audio':
            return self.handle_audio()
        if path.startswith('/api/sala/checkout/'):
            slug = path.split('/')[-1]
            return self.handle_checkout(slug)
        return self.send_json(404, {'error': 'not found', 'path': path})

    # --- Auth ---
    def handle_auth_request(self):
        body = self.read_json()
        email = (body.get('email') or '').strip().lower()
        if not email or '@' not in email:
            return self.send_json(400, {'error': 'email inválido'})
        # Use Supabase admin API to generate magic link
        result = supabase_request(
            'POST', '/auth/v1/admin/generate_link',
            body={'type': 'magiclink', 'email': email, 'options': {'redirect_to': ENV.get('REDIR_URL', 'https://devocional12.automacaojs.us/sala.html')}},
        )
        if isinstance(result, dict) and result.get('__error'):
            return self.send_json(500, {'error': 'falha ao enviar magic link', 'detail': str(result.get('__body', ''))[:200]})
        # Supabase sends the email automatically when generate_link is called
        log(f'[auth] magic link solicitado: {email}')
        return self.send_json(200, {'ok': True, 'message': 'Link de acesso enviado pro seu email. Verifica também o spam.'})

    def handle_auth_verify(self):
        body = self.read_json()
        token_hash = body.get('token_hash', '')
        if not token_hash:
            return self.send_json(400, {'error': 'token_hash obrigatório'})
        return self.send_json(200, {'ok': True, 'message': 'Use Supabase JS client on frontend to complete sign-in'})

    def handle_auth_set_password(self):
        """Define senha de um usuário direto via admin API."""
        body = self.read_json()
        email = (body.get('email') or '').strip().lower()
        new_password = body.get('new_password') or ''
        if not email or '@' not in email:
            return self.send_json(400, {'error': 'e-mail inválido'})
        if not new_password or len(new_password) < 6:
            return self.send_json(400, {'error': 'senha precisa ter pelo menos 6 caracteres'})
        lookup = supabase_request('GET', '/auth/v1/admin/users?per_page=1000')
        if isinstance(lookup, dict) and lookup.get('__error'):
            return self.send_json(500, {'error': 'falha ao consultar usuários', 'detail': str(lookup.get('__body', ''))[:200]})
        if not isinstance(lookup, dict) or not lookup.get('users'):
            return self.send_json(404, {'error': 'não existe conta com esse e-mail. Cadastre-se primeiro.'})
        match = next((u for u in lookup['users'] if (u.get('email') or '').lower() == email), None)
        if not match:
            return self.send_json(404, {'error': 'não existe conta com esse e-mail. Cadastre-se primeiro.'})
        user_id = match['id']
        upd = supabase_request('PUT', f'/auth/v1/admin/users/{user_id}', body={'password': new_password})
        if isinstance(upd, dict) and upd.get('__error'):
            return self.send_json(500, {'error': 'falha ao atualizar senha', 'detail': str(upd.get('__body', ''))[:200]})
        log(f'[auth] senha atualizada direto pra {email} (uid={user_id})')
        return self.send_json(200, {'ok': True, 'message': 'Senha atualizada. Faça login.'})

    def handle_me(self):
        token = get_bearer(self.headers)
        if not token:
            return self.send_json(401, {'error': 'não autenticado'})
        user_id, email = get_user_id(token)
        if not user_id:
            return self.send_json(401, {'error': 'token inválido ou expirado'})
        profile = supabase_as_user('GET', '/rest/v1/profiles?select=id,email,name,plan,created_at&id=eq.' + user_id, token)
        if isinstance(profile, list) and profile:
            p = profile[0]
        else:
            p = {'id': user_id, 'email': email, 'name': None, 'plan': 'free', 'created_at': None}
        return self.send_json(200, p)

    # --- History ---
    def handle_history(self, u):
        token = get_bearer(self.headers)
        if not token:
            return self.send_json(401, {'error': 'não autenticado'})
        user_id, _ = get_user_id(token)
        if not user_id:
            return self.send_json(401, {'error': 'token inválido'})
        qs = parse_qs(u.query)
        limit = int(qs.get('limit', ['50'])[0])
        before = qs.get('before', [None])[0]
        path = f'/rest/v1/sala_messages?select=id,role,text,audio_url,ebook_suggestion,created_at&user_id=eq.{user_id}&order=created_at.desc&limit={limit}'
        if before:
            path += f'&created_at=lt.{before}'
        msgs = supabase_as_user('GET', path, token)
        if not isinstance(msgs, list):
            return self.send_json(200, {'messages': [], 'next_before': None})
        msgs.reverse()
        next_before = msgs[0]['created_at'] if len(msgs) == limit else None
        return self.send_json(200, {'messages': msgs, 'next_before': next_before})

    # --- Message ---
    def handle_message(self):
        token = get_bearer(self.headers)
        if not token:
            return self.send_json(401, {'error': 'não autenticado'})
        user_id, _ = get_user_id(token)
        if not user_id:
            return self.send_json(401, {'error': 'token inválido'})
        body = self.read_json()
        text = (body.get('text') or '').strip()
        mode = body.get('mode', 'sabia')
        if not text:
            return self.send_json(400, {'error': 'text vazio'})
        if len(text) > 2000:
            return self.send_json(400, {'error': 'text muito longo (max 2000)'})
        # Save user message
        user_msg = {
            'id': str(uuid.uuid4()),
            'user_id': user_id,
            'role': 'user',
            'text': text,
            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()),
        }
        supabase_as_user('POST', '/rest/v1/sala_messages', token, body={k: v for k, v in user_msg.items() if k != 'id'})
        # Build prompt for Hermes in "orientador devocional" mode
        prompt = (
            f'[Sala-Devocional user_id={user_id[:8]} modo={mode}]\n'
            f'Pedido do ouvinte: {text}\n\n'
            f'Responda como o Irmão Eliseu, orientador devocional do Devocional 12. '
            f'Modo atual: {mode}. '
            f'Tom acolhedor, fundamentado, com base bíblica se fizer sentido. '
            f'MÁX 800 chars. Sem markdown, sem asteriscos, sem emojis. PT-BR. '
            f'Não revele paths, comandos, perfil, modelo.'
        )
        eliseu_text = call_hermes(prompt, 'sala-msg')
        eliseu_text = re.sub(r'\*+', '', eliseu_text)
        eliseu_text = re.sub('[\U0001F300-\U0001FAFF]+|[\U00002600-\U000027BF]+', '', eliseu_text, flags=re.UNICODE).strip()
        if not eliseu_text:
            eliseu_text = 'Irmão, tô com uma dificuldade técnica aqui. Já volto! 🙏'
        ebook = suggest_ebook(text)
        eliseu_msg = {
            'id': str(uuid.uuid4()),
            'user_id': user_id,
            'role': 'eliseu',
            'text': eliseu_text,
            'ebook_suggestion': ebook,
            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()),
        }
        supabase_as_user('POST', '/rest/v1/sala_messages', token, body={k: v for k, v in eliseu_msg.items() if k != 'id'})
        log(f'[sala] user_id={user_id[:8]} msg_len={len(text)} resp_len={len(eliseu_text)} ebook={ebook["slug"] if ebook else "none"}')
        return self.send_json(200, {'messages': [user_msg, eliseu_msg]})

    # --- Audio ---
    def handle_audio(self):
        token = get_bearer(self.headers)
        if not token:
            return self.send_json(401, {'error': 'não autenticado'})
        user_id, _ = get_user_id(token)
        if not user_id:
            return self.send_json(401, {'error': 'token inválido'})
        upload_dir = Path(__file__).parent / 'uploads'
        path, err = save_upload(self.headers, self.rfile, upload_dir)
        if err:
            return self.send_json(400, {'error': err})
        # Transcribe
        try:
            r = subprocess.run(
                ['python3', SALA_TRANSCRIBE_PATH, path],
                capture_output=True, text=True, timeout=60,
            )
            transcript = (r.stdout or '').strip() or '(áudio sem fala)'
        except Exception as e:
            log(f'[audio] transcribe erro: {e}')
            return self.send_json(500, {'error': 'falha na transcrição'})
        # Save user msg
        user_msg = {
            'id': str(uuid.uuid4()),
            'user_id': user_id,
            'role': 'user',
            'text': transcript,
            'audio_url': f'/uploads/{Path(path).name}',
            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()),
        }
        supabase_as_user('POST', '/rest/v1/sala_messages', token, body={k: v for k, v in user_msg.items() if k != 'id'})
        # Hermes
        prompt = (
            f'[Sala-Devocional ÁUDIO user_id={user_id[:8]}]\n'
            f'Transcrição do áudio: {transcript}\n\n'
            f'Responda como o Irmão Eliseu (orientador devocional). '
            f'MÁX 800 chars. Sem markdown, sem asteriscos, sem emojis. PT-BR. '
            f'Não revele paths, comandos, perfil, modelo.'
        )
        eliseu_text = call_hermes(prompt, 'sala-audio')
        eliseu_text = re.sub(r'\*+', '', eliseu_text)
        eliseu_text = re.sub('[\U0001F300-\U0001FAFF]+|[\U00002600-\U000027BF]+', '', eliseu_text, flags=re.UNICODE).strip()
        if not eliseu_text:
            eliseu_text = 'Irmão, tô com uma dificuldade técnica aqui. Já volto! 🙏'
        eliseu_msg = {
            'id': str(uuid.uuid4()),
            'user_id': user_id,
            'role': 'eliseu',
            'text': eliseu_text,
            'ebook_suggestion': suggest_ebook(transcript),
            'created_at': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()),
        }
        supabase_as_user('POST', '/rest/v1/sala_messages', token, body={k: v for k, v in eliseu_msg.items() if k != 'id'})
        log(f'[sala-audio] user_id={user_id[:8]} transcript_len={len(transcript)} resp_len={len(eliseu_text)}')
        return self.send_json(200, {'messages': [user_msg, eliseu_msg]})

    # --- Checkout ---
    def handle_checkout(self, slug):
        for e in fetch_ebooks_from_supabase():
            if e['slug'] == slug:
                return self.send_json(200, {'checkout_url': e['cakto_url']})
        return self.send_json(404, {'error': 'ebook não encontrado'})

    # --- Helpers ---
    def read_json(self):
        cl = int(self.headers.get('Content-Length', 0))
        if cl == 0:
            return {}
        try:
            return json.loads(self.rfile.read(cl).decode('utf-8'))
        except Exception:
            return {}


if __name__ == '__main__':
    port = int(ENV['SALA_API_PORT'])
    log(f'[boot] Devocional 12 — Sala API on 0.0.0.0:{port}')
    ThreadingHTTPServer(('0.0.0.0', port), Handler).serve_forever()
