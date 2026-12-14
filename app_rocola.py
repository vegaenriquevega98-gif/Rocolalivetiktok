import streamlit as st
import streamlit.components.v1 as components
import gspread
from google.oauth2.service_account import Credentials
import edge_tts
import asyncio
import base64
import random
import time
import requests
from datetime import datetime, timezone, timedelta

st.set_page_config(page_title="Estadio Interactivo Live", page_icon="⚽", layout="centered", initial_sidebar_state="collapsed")

# =========================================================
# CARGA AUTOMÁTICA DE PARTIDOS REALES DEL DÍA (API ESPN)
# =========================================================
LIGAS_ESPN = {
    "🇪🇸 LaLiga": "esp.1",
    "🏆 UEFA Champions League": "uefa.champions",
    "🏴󠁧󠁢󠁥󠁮󠁧󠁿 Premier League": "eng.1",
    "🇮🇹 Serie A": "ita.1",
    "🇩🇪 Bundesliga": "ger.1",
    "🇫🇷 Ligue 1": "fra.1",
    "🌎 Copa Libertadores": "conmebol.libertadores",
    "🌎 Copa Sudamericana": "conmebol.sudamericana"
}

@st.cache_data(ttl=900)  # Cachea por 15 minutos para carga instantánea
def obtener_partidos_hoy():
    tz_ve = timezone(timedelta(hours=-4))
    fecha_str = datetime.now(tz_ve).strftime("%Y%m%d")
    partidos = []

    for nombre_liga, slug in LIGAS_ESPN.items():
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={fecha_str}"
        try:
            resp = requests.get(url, timeout=4)
            if resp.status_code != 200:
                continue
            data = resp.json()
            for ev in data.get("events", []):
                comp = ev.get("competitions", [{}])[0]
                competitors = comp.get("competitors", [])
                if len(competitors) < 2:
                    continue

                home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
                away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

                eq_local = home["team"]["shortDisplayName"].upper()
                eq_visit = away["team"]["shortDisplayName"].upper()

                # Convertir hora UTC a hora de Venezuela (UTC-4)
                fecha_iso = ev.get("date", "")
                hora_ve = ""
                if fecha_iso:
                    dt_utc = datetime.fromisoformat(fecha_iso.replace("Z", "+00:00"))
                    hora_ve = dt_utc.astimezone(tz_ve).strftime("%I:%M %p")

                estado_partido = ev.get("status", {}).get("type", {}).get("shortDetail", "")
                etiqueta = f"{nombre_liga} | {eq_local} vs {eq_visit} ({hora_ve or estado_partido})"
                partidos.append({
                    "etiqueta": etiqueta,
                    "local": eq_local,
                    "visitante": eq_visit
                })
        except Exception:
            continue

    return partidos

# =========================================================
# CONEXIÓN A SHEETS Y AUDIO TTS
# =========================================================
@st.cache_resource
def conectar_sheets():
    try:
        scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
        creds = Credentials.from_service_account_info(st.secrets["gcp_service_account"], scopes=scopes)
        gc = gspread.authorize(creds)
        return gc.open(st.secrets.get("SHEET_NAME", "TikTokLiveQueue")).sheet1
    except Exception:
        return None

async def _generar_voz(texto, voz="es-MX-JorgeNeural"):
    comm = edge_tts.Communicate(texto, voz, rate="+12%", pitch="+4Hz")
    data = b""
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            data += chunk["data"]
    return base64.b64encode(data).decode("utf-8")

def narrar(texto):
    try:
        return asyncio.run(_generar_voz(texto))
    except Exception:
        return ""

# =========================================================
# ESTADO DEL PARTIDO EN SESIÓN
# =========================================================
if "partido" not in st.session_state:
    partidos_iniciales = obtener_partidos_hoy()
    eq1_def = partidos_iniciales[0]["local"] if partidos_iniciales else "REAL MADRID"
    eq2_def = partidos_iniciales[0]["visitante"] if partidos_iniciales else "FC BARCELONA"

    st.session_state.partido = {
        "eq1": eq1_def,
        "eq2": eq2_def,
        "goles1": 0,
        "goles2": 0,
        "balon_y": 50,
        "balon_x": 50,
        "defensa1": False,
        "defensa2": False,
        "jugador": "@estadio_live",
        "avatar": "https://api.dicebear.com/9.x/avataaars/svg?seed=Gol",
        "evento": f"¡{eq1_def} vs {eq2_def}! Escribe !1 o !2 para elegir equipo y !pase o !tiro",
        "es_gol": False,
        "audio_b64": "",
        "minuto": 1
    }

p = st.session_state.partido

# =========================================================
# CONTROLES LATERALES (CARTELERA DEL DÍA Y MODO PRUEBA)
# =========================================================
with st.sidebar:
    st.header("📅 Partidos Reales de Hoy")
    partidos_hoy = obtener_partidos_hoy()

    if partidos_hoy:
        opciones = [item["etiqueta"] for item in partidos_hoy]
        seleccion = st.selectbox("Elige el encuentro a simular:", opciones)
        if st.button("🏟️ Cargar Partido Seleccionado", use_container_width=True, type="primary"):
            elegido = next(item for item in partidos_hoy if item["etiqueta"] == seleccion)
            p.update({
                "eq1": elegido["local"],
                "eq2": elegido["visitante"],
                "goles1": 0,
                "goles2": 0,
                "balon_y": 50,
                "balon_x": 50,
                "defensa1": False,
                "defensa2": False,
                "minuto": 1,
                "es_gol": False,
                "audio_b64": "",
                "evento": f"¡Arranca {elegido['local']} vs {elegido['visitante']}! Comenta !1 o !2 para jugar"
            })
            st.rerun()
    else:
        st.info("No hay partidos programados en las ligas principales hoy. Puedes escribirlos manualmente abajo.")

    if st.button("🔄 Actualizar Cartelera ESPN", use_container_width=True):
        obtener_partidos_hoy.clear()
        st.rerun()

    st.divider()
    st.subheader("⚙️ Ajustes Manuales")
    p["eq1"] = st.text_input("Equipo Arriba (Local)", value=p["eq1"])
    p["eq2"] = st.text_input("Equipo Abajo (Visitante)", value=p["eq2"])
    modo_prueba = st.toggle("Modo Prueba Manual", value=True)
    en_vivo = st.toggle("Conectar a Chat TikTok (Sheets)", value=False)
    desplazamiento_y = st.slider("Ajuste Vertical (px)", -50, 100, 10)

    if st.button("🔁 Reiniciar Marcador 0-0", use_container_width=True):
        p.update({"goles1": 0, "goles2": 0, "balon_y": 50, "balon_x": 50, "minuto": 1, "es_gol": False, "audio_b64": ""})
        st.rerun()

    st.divider()
    st.subheader("🎮 Simular Jugada")
    sim_user = st.text_input("Usuario", "@carlos_gol")
    sim_eq = st.radio("Equipo", ["LOCAL", "VISITANTE"], horizontal=True)
    col1, col2, col3 = st.columns(3)
    btn_pase = col1.button("!pase")
    btn_tiro = col2.button("!tiro")
    btn_penal = col3.button("🌹 Penal")

# =========================================================
# MOTOR DE REGLAS DEL PARTIDO
# =========================================================
def procesar_jugada(usuario, avatar, equipo, accion):
    p["jugador"] = usuario
    if avatar:
        p["avatar"] = avatar
    p["es_gol"] = False
    p["audio_b64"] = ""
    p["minuto"] = min(90, p["minuto"] + 1)

    if accion == "DEFENSA":
        if equipo == "LOCAL":
            p["defensa1"] = True
            p["evento"] = f"🛡️ ¡{usuario} activa muro defensivo para {p['eq1']}!"
        else:
            p["defensa2"] = True
            p["evento"] = f"🛡️ ¡{usuario} activa muro defensivo para {p['eq2']}!"
        p["balon_x"] = random.randint(25, 75)

    elif accion == "PASE":
        p["balon_x"] = random.randint(20, 80)
        if equipo == "LOCAL":
            p["balon_y"] = min(82, p["balon_y"] + 16)
            p["evento"] = f"👟 Pase filtrado de {usuario} acercando a {p['eq1']} al área!"
        else:
            p["balon_y"] = max(18, p["balon_y"] - 16)
            p["evento"] = f"👟 Pase filtrado de {usuario} acercando a {p['eq2']} al área!"

    elif accion in ["TIRO", "PENAL", "GOLAZO_VIP"]:
        prob_gol = 0.35
        if accion == "PENAL":
            prob_gol = 0.78
        elif accion == "GOLAZO_VIP":
            prob_gol = 0.95
        elif equipo == "LOCAL" and p["balon_y"] >= 68:
            prob_gol = 0.60
        elif equipo == "VISITANTE" and p["balon_y"] <= 32:
            prob_gol = 0.60

        if equipo == "LOCAL" and p["defensa2"] and accion == "TIRO":
            p["defensa2"] = False
            p["balon_y"] = 50
            p["evento"] = f"🧤 ¡ATAJADÓN! La defensa de {p['eq2']} bloqueó el disparo de {usuario}!"
            return
        if equipo == "VISITANTE" and p["defensa1"] and accion == "TIRO":
            p["defensa1"] = False
            p["balon_y"] = 50
            p["evento"] = f"🧤 ¡ATAJADÓN! La defensa de {p['eq1']} bloqueó el disparo de {usuario}!"
            return

        if random.random() <= prob_gol:
            p["es_gol"] = True
            p["balon_x"] = 50
            if equipo == "LOCAL":
                p["goles1"] += 1
                p["balon_y"] = 93
                nombre_eq = p["eq1"]
            else:
                p["goles2"] += 1
                p["balon_y"] = 7
                nombre_eq = p["eq2"]

            texto_gol = f"¡GOOOOOL de {nombre_eq}! Lo anotó {usuario.replace('@', '')}. El marcador está {p['goles1']} a {p['goles2']}."
            p["evento"] = f"⚽🔥 ¡GOOOOL DE {usuario} PARA {nombre_eq}!"
            p["audio_b64"] = narrar(texto_gol)
        else:
            p["balon_y"] = 50
            p["balon_x"] = random.randint(30, 70)
            p["evento"] = f"😱 ¡UYYY! {usuario} remató desviado por encima del travesaño."

if btn_pase:
    procesar_jugada(sim_user, f"https://api.dicebear.com/9.x/avataaars/svg?seed={sim_user}", sim_eq, "PASE")
elif btn_tiro:
    procesar_jugada(sim_user, f"https://api.dicebear.com/9.x/avataaars/svg?seed={sim_user}", sim_eq, "TIRO")
elif btn_penal:
    procesar_jugada(sim_user, f"https://api.dicebear.com/9.x/avataaars/svg?seed={sim_user}", sim_eq, "PENAL")

elif not modo_prueba and en_vivo:
    sheet = conectar_sheets()
    if sheet:
        try:
            filas = sheet.get_all_records()
            pendientes = [(i + 2, r) for i, r in enumerate(filas) if str(r.get("estado", "")).lower() == "pendiente"]
            if pendientes:
                idx, jugada = pendientes[0]
                procesar_jugada(
                    str(jugada.get("usuario", "@fan")),
                    str(jugada.get("avatar_url", "")),
                    str(jugada.get("equipo", "LOCAL")),
                    str(jugada.get("accion", "PASE"))
                )
                col_estado = sheet.find("estado").col
                sheet.update_cell(idx, col_estado, "jugado")
        except Exception:
            pass

# =========================================================
# INTERFAZ VISUAL DEL ESTADIO (HTML/CSS)
# =========================================================
st.markdown(f"""
<style>
    #MainMenu, header, footer, [data-testid="stToolbar"] {{ display: none !important; }}
    .stApp {{ background: #0a141d !important; overflow: hidden !important; }}
    .block-container {{ padding-top: {desplazamiento_y}px !important; max-width: 450px !important; }}
</style>
""", unsafe_allow_html=True)

banner_gol = """
<div class="gol-overlay">
    <div class="gol-text">¡GOOOOOL!</div>
</div>
""" if p["es_gol"] else ""

html_estadio = f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<link href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@700&family=Poppins:wght@500;700&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: transparent;
    font-family: 'Poppins', sans-serif;
    color: white;
    display: flex;
    flex-direction: column;
    align-items: center;
  }}
  .scoreboard {{
    width: 96%;
    background: linear-gradient(90deg, #0d2b52 0%, #111827 50%, #6b1426 100%);
    border: 1.5px solid rgba(255,255,255,0.2);
    border-radius: 14px;
    padding: 8px 14px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    box-shadow: 0 6px 20px rgba(0,0,0,0.6);
    margin-bottom: 8px;
  }}
  .team-box {{
    display: flex;
    flex-direction: column;
    align-items: center;
    width: 38%;
  }}
  .team-name {{
    font-family: 'Chakra Petch', sans-serif;
    font-size: 13px;
    letter-spacing: 0.5px;
    text-align: center;
  }}
  .score {{
    font-family: 'Chakra Petch', sans-serif;
    font-size: 28px;
    font-weight: 700;
    color: #ffd166;
  }}
  .min-badge {{
    background: #10b981;
    color: #06281e;
    font-weight: 700;
    font-size: 12px;
    padding: 2px 8px;
    border-radius: 8px;
  }}
  .pitch {{
    width: 92%;
    height: 410px;
    background: repeating-linear-gradient(
      0deg,
      #1b6e32 0px,
      #1b6e32 41px,
      #21823c 41px,
      #21823c 82px
    );
    border: 3px solid rgba(255,255,255,0.85);
    border-radius: 12px;
    position: relative;
    overflow: hidden;
    box-shadow: 0 10px 30px rgba(0,0,0,0.7);
  }}
  .mid-line {{ position: absolute; top: 50%; width: 100%; height: 2px; background: rgba(255,255,255,0.7); }}
  .center-circle {{ position: absolute; top: 50%; left: 50%; width: 84px; height: 84px; border: 2px solid rgba(255,255,255,0.7); border-radius: 50%; transform: translate(-50%, -50%); }}
  .area-top {{ position: absolute; top: 0; left: 22%; width: 56%; height: 58px; border: 2px solid rgba(255,255,255,0.75); border-top: none; }}
  .area-bottom {{ position: absolute; bottom: 0; left: 22%; width: 56%; height: 58px; border: 2px solid rgba(255,255,255,0.75); border-bottom: none; }}

  .ball-carrier {{
    position: absolute;
    top: {p["balon_y"]}%;
    left: {p["balon_x"]}%;
    transform: translate(-50%, -50%);
    transition: all 0.65s cubic-bezier(0.22, 1, 0.36, 1);
    display: flex;
    flex-direction: column;
    align-items: center;
    z-index: 10;
  }}
  .carrier-avatar {{
    width: 44px;
    height: 44px;
    border-radius: 50%;
    border: 2.5px solid #ffd166;
    box-shadow: 0 4px 12px rgba(0,0,0,0.7);
    background: #1f2937;
  }}
  .ball-icon {{
    font-size: 20px;
    margin-top: -8px;
    filter: drop-shadow(0 3px 4px rgba(0,0,0,0.8));
  }}
  .ticker {{
    width: 96%;
    margin-top: 8px;
    background: rgba(17, 24, 39, 0.92);
    border: 1px solid rgba(255, 209, 102, 0.4);
    border-radius: 10px;
    padding: 8px 12px;
    text-align: center;
    font-size: 13px;
    font-weight: 600;
    color: #fef3c7;
  }}
  .commands-bar {{
    width: 96%;
    margin-top: 6px;
    display: flex;
    justify-content: space-around;
    font-size: 11px;
    color: #9ca3af;
    background: rgba(0,0,0,0.45);
    padding: 5px;
    border-radius: 8px;
  }}
  .commands-bar b {{ color: #34d399; }}
  .gol-overlay {{
    position: absolute;
    inset: 0;
    background: rgba(0,0,0,0.45);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 20;
    animation: pulseGol 0.8s ease-in-out infinite alternate;
  }}
  .gol-text {{
    font-family: 'Chakra Petch', sans-serif;
    font-size: 46px;
    color: #ffd166;
    text-shadow: 0 0 20px #f59e0b, 0 4px 10px #000;
    transform: rotate(-6deg);
  }}
  @keyframes pulseGol {{
    from {{ transform: scale(0.95); }}
    to {{ transform: scale(1.08); }}
  }}
</style>
</head>
<body>

  <div class="scoreboard">
    <div class="team-box">
      <div class="team-name">🔵 {p["eq1"]}</div>
      <div class="score">{p["goles1"]}</div>
    </div>
    <div class="min-badge">{p["minuto"]}'</div>
    <div class="team-box">
      <div class="team-name">🔴 {p["eq2"]}</div>
      <div class="score">{p["goles2"]}</div>
    </div>
  </div>

  <div class="pitch">
    <div class="mid-line"></div>
    <div class="center-circle"></div>
    <div class="area-top"></div>
    <div class="area-bottom"></div>

    <div class="ball-carrier">
      <img class="carrier-avatar" src="{p['avatar']}" />
      <div class="ball-icon">⚽</div>
    </div>
    {banner_gol}
  </div>

  <div class="ticker">{p["evento"]}</div>

  <div class="commands-bar">
    <span><b>!1 / !2</b> Equipo</span>
    <span><b>!pase</b> Avanzar</span>
    <span><b>!tiro</b> Rematar</span>
    <span><b>!defensa</b> Bloquear</span>
    <span><b>🌹</b> Penal</span>
  </div>

  <audio id="narrador" autoplay></audio>
  <script>
    const b64 = "{p['audio_b64']}";
    if (b64 && b64.length > 20) {{
      const a = document.getElementById("narrador");
      a.src = "data:audio/mp3;base64," + b64;
      a.play().catch(() => {{}});
    }}
  </script>
</body>
</html>
"""

components.html(html_estadio, height=585, scrolling=False)

if not modo_prueba and en_vivo:
    time.sleep(3.5)
    st.rerun()
