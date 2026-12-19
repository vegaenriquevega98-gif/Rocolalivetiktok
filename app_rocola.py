import json
import time
import streamlit as st
import streamlit.components.v1 as components
import gspread
from google.oauth2.service_account import Credentials

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(
    page_title="Live Beat Studio - TikTok",
    page_icon="🎹",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# --- ESTILO OSCURO VERTICAL (IDEAL PARA TIKTOK LIVE) ---
st.markdown("""
<style>
    .stApp {
        background: linear-gradient(180deg, #090910 0%, #111122 50%, #090910 100%);
        color: #FFFFFF;
    }
    .header-box {
        text-align: center;
        padding: 10px 0 5px 0;
        border-bottom: 1px solid #2a2a4a;
        margin-bottom: 10px;
    }
    .header-title {
        font-size: 28px;
        font-weight: 800;
        letter-spacing: 2px;
        background: linear-gradient(90deg, #00f2fe, #ff007f, #f7b731);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin: 0;
    }
    .sub-info {
        font-size: 13px;
        color: #a0a0c0;
        margin-top: 4px;
    }
    .badge-genre {
        display: inline-block;
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 12px;
        font-weight: 700;
        background: #ff007f33;
        border: 1px solid #ff007f;
        color: #ff66b2;
        margin-top: 6px;
    }
    .last-event {
        background: #1a1a2e;
        border: 1px solid #30305a;
        border-left: 4px solid #00f2fe;
        border-radius: 10px;
        padding: 10px 14px;
        margin: 10px 0;
        font-size: 14px;
    }
</style>
""", unsafe_allow_html=True)

# --- ESTADO DE SESIÓN ---
if "genero" not in st.session_state:
    st.session_state.genero = "dembow"
if "bpm" not in st.session_state:
    st.session_state.bpm = 115
if "ultimo_evento" not in st.session_state:
    st.session_state.ultimo_evento = "Esperando regalos del chat..."
if "cola_disparos" not in st.session_state:
    st.session_state.cola_disparos = []
if "historial" not in st.session_state:
    st.session_state.historial = []

# Mapeo de regalos de TikTok a pistas de la caja de ritmos
MAPA_REGALOS = {
    "rosa": ("kick", "Rosa -> Bombo / Kick"),
    "rose": ("kick", "Rose -> Bombo / Kick"),
    "corazon": ("snare", "Corazón -> Caja / Snare"),
    "heart": ("snare", "Heart -> Caja / Snare"),
    "pesa": ("hihat", "Pesa -> Hi-Hat / Campana"),
    "weights": ("hihat", "Weights -> Hi-Hat / Campana"),
    "gorra": ("bass", "Gorra -> Bajo / Tumbao"),
    "cap": ("bass", "Cap -> Bajo / Tumbao"),
    "helado": ("melody", "Helado -> Melodía (Acordeón / Trompeta)"),
    "ice cream": ("melody", "Ice Cream -> Melodía"),
    "galaxia": ("drop", "Galaxia -> DROP + Cambio de Ritmo"),
    "galaxy": ("drop", "Galaxy -> DROP + Cambio de Ritmo"),
}

# --- CONEXIÓN A GOOGLE SHEETS ---
@st.cache_resource
def conectar_sheets():
    try:
        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]
        # Soporta tus secrets.toml habituales
        if "gcp_service_account" in st.secrets:
            creds_dict = dict(st.secrets["gcp_service_account"])
        elif "GOOGLE_CREDENTIALS" in st.secrets:
            creds_dict = json.loads(st.secrets["GOOGLE_CREDENTIALS"])
        else:
            return None

        creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
        client = gspread.authorize(creds)

        # Nombre de la hoja (ajústalo en secrets.toml si usas otro)
        sheet_name = st.secrets.get("BEATS_SHEET_NAME", "TikTokLiveQueue")
        spreadsheet = client.open(sheet_name)
        try:
            return spreadsheet.worksheet("Beats_Queue")
        except gspread.WorksheetNotFound:
            return spreadsheet.sheet1
    except Exception:
        return None


def leer_regalos_sheets(ws):
    """Lee filas pendientes (procesado != 'SI') y las marca como procesadas."""
    if ws is None:
        return []
    nuevos = []
    try:
        rows = ws.get_all_values()
        if len(rows) <= 1:
            return []
        headers = [h.strip().lower() for h in rows[0]]
        idx_user = headers.index("usuario") if "usuario" in headers else 0
        idx_gift = headers.index("regalo") if "regalo" in headers else 1
        idx_genre = headers.index("genero") if "genero" in headers else None
        idx_proc = headers.index("procesado") if "procesado" in headers else 3

        for i in range(1, len(rows)):
            row = rows[i]
            estado = row[idx_proc].strip().upper() if idx_proc < len(row) else ""
            if estado != "SI":
                usuario = row[idx_user].strip() if idx_user < len(row) else "Anónimo"
                regalo = row[idx_gift].strip().lower() if idx_gift < len(row) else "rosa"
                genero_req = (
                    row[idx_genre].strip().lower()
                    if (idx_genre is not None and idx_genre < len(row))
                    else ""
                )
                nuevos.append((usuario, regalo, genero_req))
                # Marca como procesado en Sheets (columna idx_proc + 1)
                ws.update_cell(i + 1, idx_proc + 1, "SI")
                if len(nuevos) >= 5:
                    break
    except Exception:
        pass
    return nuevos


def registrar_disparo(usuario, regalo, genero_req=""):
    if genero_req in ("dembow", "salsa", "vallenato"):
        st.session_state.genero = genero_req

    pista, desc = MAPA_REGALOS.get(regalo, ("kick", f"{regalo} -> Beat"))

    if pista == "drop":
        orden = ["dembow", "salsa", "vallenato"]
        idx = orden.index(st.session_state.genero)
        st.session_state.genero = orden[(idx + 1) % len(orden)]
        st.session_state.bpm = {"dembow": 115, "salsa": 100, "vallenato": 96}[
            st.session_state.genero
        ]

    st.session_state.cola_disparos.append(pista)
    msg = f"<b>@{usuario}</b> envió <b>{desc}</b>"
    st.session_state.ultimo_evento = msg
    st.session_state.historial.insert(0, msg)
    st.session_state.historial = st.session_state.historial[:6]


# --- BARRA LATERAL (PRUEBAS Y CONTROL) ---
with st.sidebar:
    st.header("🎛️ Control del Live")
    st.session_state.genero = st.selectbox(
        "Género activo",
        ["dembow", "salsa", "vallenato"],
        index=["dembow", "salsa", "vallenato"].index(st.session_state.genero),
    )
    st.session_state.bpm = st.slider("Tempo (BPM)", 80, 140, st.session_state.bpm)
    auto_refresh = st.checkbox("Escuchar Google Sheets (Auto)", value=True)
    intervalo = st.slider("Intervalo lectura (seg)", 2, 10, 3)

    st.divider()
    st.subheader("🧪 Botones de prueba (Sin Sheets)")
    c1, c2 = st.columns(2)
    if c1.button("🌹 Rosa (Kick)"):
        registrar_disparo("Prueba", "rosa")
    if c2.button("❤️ Corazón (Snare)"):
        registrar_disparo("Prueba", "corazon")
    if c1.button("🏋️ Pesa (Hi-Hat)"):
        registrar_disparo("Prueba", "pesa")
    if c2.button("🧢 Gorra (Bajo)"):
        registrar_disparo("Prueba", "gorra")
    if c1.button("🍦 Helado (Melodía)"):
        registrar_disparo("Prueba", "helado")
    if c2.button("🌌 Galaxia (DROP)"):
        registrar_disparo("Prueba", "galaxia")

# --- LECTURA DESDE GOOGLE SHEETS ---
ws = conectar_sheets()
if auto_refresh and ws is not None:
    regalos = leer_regalos_sheets(ws)
    for u, r, g in regalos:
        registrar_disparo(u, r, g)

# --- INTERFAZ PRINCIPAL ---
st.markdown(f"""
<div class="header-box">
    <p class="header-title">🎹 BEAT STUDIO EN VIVO</p>
    <p class="sub-info">Envía un regalo y activa un instrumento en la pista</p>
    <span class="badge-genre">GÉNERO: {st.session_state.genero.upper()} • {st.session_state.bpm} BPM</span>
</div>
""", unsafe_allow_html=True)

st.markdown(
    f'<div class="last-event">⚡ {st.session_state.ultimo_evento}</div>',
    unsafe_allow_html=True,
)

# Extraer disparos pendientes para enviarlos al motor de audio JS
disparos_ahora = list(st.session_state.cola_disparos)
st.session_state.cola_disparos = []

disparos_json = json.dumps(disparos_ahora)
genero_js = st.session_state.genero
bpm_js = st.session_state.bpm

# --- MOTOR DE AUDIO WEB AUDIO API + CAJA DE RITMOS VISUAL ---
drum_machine_html = f"""
<!DOCTYPE html>
<html>
<head>
<style>
  body {{
    margin: 0;
    padding: 0;
    background: transparent;
    font-family: 'Segoe UI', system-ui, sans-serif;
    color: #fff;
  }}
  .container {{
    background: #121225;
    border: 1px solid #2b2b52;
    border-radius: 16px;
    padding: 16px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.5);
  }}
  .controls {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 14px;
    gap: 10px;
  }}
  .btn-play {{
    background: linear-gradient(90deg, #00f2fe, #4facfe);
    color: #050510;
    border: none;
    padding: 10px 20px;
    border-radius: 25px;
    font-weight: 800;
    font-size: 14px;
    cursor: pointer;
    letter-spacing: 1px;
  }}
  .btn-play.playing {{
    background: linear-gradient(90deg, #ff007f, #ff5e62);
    color: #fff;
  }}
  .row {{
    display: grid;
    grid-template-columns: 110px repeat(8, 1fr);
    gap: 6px;
    align-items: center;
    margin-bottom: 8px;
  }}
  .label {{
    font-size: 12px;
    font-weight: 700;
    color: #c8c8e8;
    text-transform: uppercase;
    letter-spacing: 0.5px;
  }}
  .pad {{
    height: 36px;
    border-radius: 8px;
    background: #1e1e38;
    border: 1px solid #30305a;
    cursor: pointer;
    transition: transform 0.08s, background 0.1s, box-shadow 0.1s;
  }}
  .pad.active.kick   {{ background: #00f2fe; box-shadow: 0 0 12px #00f2fe88; }}
  .pad.active.snare  {{ background: #ff007f; box-shadow: 0 0 12px #ff007f88; }}
  .pad.active.hihat  {{ background: #f7b731; box-shadow: 0 0 12px #f7b73188; }}
  .pad.active.bass   {{ background: #9b59b6; box-shadow: 0 0 12px #9b59b688; }}
  .pad.active.melody {{ background: #2ecc71; box-shadow: 0 0 12px #2ecc7188; }}
  .pad.now {{
    transform: scale(1.12);
    border: 2px solid #ffffff;
  }}
  .legend {{
    margin-top: 14px;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
    font-size: 11px;
    color: #a8a8d0;
    text-align: center;
  }}
  .legend div {{
    background: #1a1a32;
    padding: 6px;
    border-radius: 8px;
    border: 1px solid #2b2b52;
  }}
</style>
</head>
<body>
<div class="container">
  <div class="controls">
    <button id="playBtn" class="btn-play" onclick="togglePlay()">▶ INICIAR AUDIO</button>
    <span id="statusText" style="font-size:12px;color:#00f2fe;font-weight:700;">
      Kit: {genero_js.upper()} • {bpm_js} BPM
    </span>
  </div>

  <div id="grid"></div>

  <div class="legend">
    <div>🌹 Rosa: Kick</div>
    <div>❤️ Corazón: Snare</div>
    <div>🏋️ Pesa: Hi-Hat</div>
    <div>🧢 Gorra: Bajo</div>
    <div>🍦 Helado: Melodía</div>
    <div>🌌 Galaxia: DROP</div>
  </div>
</div>

<script>
const GENERO = "{genero_js}";
const BPM = {bpm_js};
const DISPAROS = {disparos_json};

// Patrones base por género (8 pasos)
const PATRONES = {{
  dembow: {{
    kick:   [1,0,0,0, 1,0,0,0],
    snare:  [0,0,1,0, 0,0,1,0],
    hihat:  [1,1,1,1, 1,1,1,1],
    bass:   [1,0,0,1, 0,0,1,0],
    melody: [0,0,1,0, 0,0,0,1]
  }},
  salsa: {{
    kick:   [1,0,0,1, 0,0,1,0],
    snare:  [0,1,0,0, 1,0,1,0],
    hihat:  [1,0,1,1, 0,1,1,0],
    bass:   [1,0,0,1, 0,1,0,0],
    melody: [0,1,0,1, 0,0,1,0]
  }},
  vallenato: {{
    kick:   [1,0,1,0, 1,0,0,0],
    snare:  [0,0,0,1, 0,0,1,0],
    hihat:  [1,1,0,1, 1,1,0,1],
    bass:   [1,0,0,0, 1,0,1,0],
    melody: [1,0,1,0, 0,1,1,0]
  }}
}};

const TRACKS = [
  {{ id: "kick",   name: "Bombo (Kick)" }},
  {{ id: "snare",  name: "Caja (Snare)" }},
  {{ id: "hihat",  name: "Hi-Hat / Clave" }},
  {{ id: "bass",   name: "Bajo / Tumbao" }},
  {{ id: "melody", name: "Melodía" }}
];

// Recuperar o inicializar patrón
const storageKey = "beat_grid_" + GENERO;
let state = JSON.parse(localStorage.getItem(storageKey) || "null");
if (!state) {{
  state = JSON.parse(JSON.stringify(PATRONES[GENERO]));
}}

// Aplicar disparos entrantes de regalos de TikTok
if (DISPAROS.length > 0) {{
  DISPAROS.forEach(pista => {{
    if (pista === "drop") {{
      // Llena la pista de energía
      TRACKS.forEach(t => {{
        for (let i = 0; i < 8; i++) {{
          if (Math.random() > 0.35) state[t.id][i] = 1;
        }}
      }});
    }} else if (state[pista]) {{
      const step = Math.floor(Math.random() * 8);
      state[pista][step] = 1;
    }}
  }});
  localStorage.setItem(storageKey, JSON.stringify(state));
}}

// Renderizar cuadrícula
const gridEl = document.getElementById("grid");
function renderGrid(currentStep = -1) {{
  gridEl.innerHTML = "";
  TRACKS.forEach(t => {{
    const row = document.createElement("div");
    row.className = "row";
    const lbl = document.createElement("div");
    lbl.className = "label";
    lbl.textContent = t.name;
    row.appendChild(lbl);

    for (let i = 0; i < 8; i++) {{
      const pad = document.createElement("div");
      pad.className = "pad " + t.id + (state[t.id][i] ? " active" : "") + (i === currentStep ? " now" : "");
      pad.onclick = () => {{
        state[t.id][i] = state[t.id][i] ? 0 : 1;
        localStorage.setItem(storageKey, JSON.stringify(state));
        if (state[t.id][i]) playSound(t.id);
        renderGrid(currentStep);
      }};
      row.appendChild(pad);
    }}
    gridEl.appendChild(row);
  }});
}}
renderGrid();

// Sintetizador Web Audio API
let audioCtx = null;
function initAudio() {{
  if (!audioCtx) {{
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  }}
  if (audioCtx.state === "suspended") audioCtx.resume();
}}

function playSound(type) {{
  if (!audioCtx) return;
  const now = audioCtx.currentTime;

  if (type === "kick") {{
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.frequency.setValueAtTime(GENERO === "dembow" ? 155 : 130, now);
    osc.frequency.exponentialRampToValueAtTime(42, now + 0.12);
    gain.gain.setValueAtTime(0.9, now);
    gain.gain.exponentialRampToValueAtTime(0.01, now + 0.18);
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.start(now); osc.stop(now + 0.19);
  }}
  else if (type === "snare") {{
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(GENERO === "salsa" ? 260 : 210, now);
    gain.gain.setValueAtTime(0.45, now);
    gain.gain.exponentialRampToValueAtTime(0.01, now + 0.12);
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.start(now); osc.stop(now + 0.13);
  }}
  else if (type === "hihat") {{
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = "square";
    osc.frequency.setValueAtTime(GENERO === "salsa" ? 880 : 1200, now);
    gain.gain.setValueAtTime(0.12, now);
    gain.gain.exponentialRampToValueAtTime(0.005, now + 0.05);
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.start(now); osc.stop(now + 0.06);
  }}
  else if (type === "bass") {{
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = "sawtooth";
    const freqs = {{ dembow: 65, salsa: 82, vallenato: 73 }};
    osc.frequency.setValueAtTime(freqs[GENERO] || 65, now);
    gain.gain.setValueAtTime(0.32, now);
    gain.gain.exponentialRampToValueAtTime(0.01, now + 0.22);
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.start(now); osc.stop(now + 0.23);
  }}
  else if (type === "melody") {{
    const notes = {{
      dembow:    [392, 440, 523, 587],
      salsa:     [330, 392, 494, 587],
      vallenato: [294, 370, 440, 587]
    }};
    const list = notes[GENERO] || notes.dembow;
    const freq = list[Math.floor(Math.random() * list.length)];
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = GENERO === "vallenato" ? "sawtooth" : "sine";
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.2, now);
    gain.gain.exponentialRampToValueAtTime(0.005, now + 0.25);
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.start(now); osc.stop(now + 0.26);
  }}
}}

let playing = false;
let timer = null;
let step = 0;

function tick() {{
  TRACKS.forEach(t => {{
    if (state[t.id][step]) playSound(t.id);
  }});
  renderGrid(step);
  step = (step + 1) % 8;
}}

function togglePlay() {{
  initAudio();
  const btn = document.getElementById("playBtn");
  if (!playing) {{
    playing = true;
    btn.textContent = "⏹ DETENER BEAT";
    btn.classList.add("playing");
    const stepMs = (60 / BPM) * 500;
    tick();
    timer = setInterval(tick, stepMs);
  }} else {{
    playing = false;
    btn.textContent = "▶ INICIAR AUDIO";
    btn.classList.remove("playing");
    clearInterval(timer);
    renderGrid(-1);
  }}
}}
</script>
</body>
</html>
"""

components.html(drum_machine_html, height=400, scrolling=False)

# Historial reciente en pantalla
if st.session_state.historial:
    st.markdown("#### 🧾 Últimos aportes del chat")
    for h in st.session_state.historial:
        st.markdown(f"- {h}", unsafe_allow_html=True)

# Auto-refresh para escuchar regalos de Sheets sin bloquear el audio
if auto_refresh and ws is not None:
    time.sleep(intervalo)
    st.rerun()
