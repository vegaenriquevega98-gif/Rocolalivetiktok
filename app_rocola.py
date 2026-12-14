import streamlit as st
import streamlit.components.v1 as components
import gspread
from google.oauth2.service_account import Credentials
from google import genai
import edge_tts
import asyncio
import base64
import random
import time
from datetime import datetime

# ---------------------------------------------------------
# CONFIGURACIÓN DE PÁGINA Y OCULTAMIENTO DE INTERFAZ WEB
# ---------------------------------------------------------
st.set_page_config(
    page_title="Oráculo Tarot Live",
    page_icon="🔮",
    layout="centered",
    initial_sidebar_state="collapsed"
)

# Los 22 Arcanos Mayores
ARCANOS = {
    0: ("0", "EL LOCO", "THE FOOL", "Nuevos comienzos, salto de fe, espontaneidad."),
    1: ("I", "EL MAGO", "THE MAGICIAN", "Poder personal, manifestación, habilidad y acción."),
    2: ("II", "LA SACERDOTISA", "THE HIGH PRIESTESS", "Intuición, secretos revelados, sabiduría interior."),
    3: ("III", "LA EMPERATRIZ", "THE EMPRESS", "Abundancia, fertilidad, creatividad y cuidado."),
    4: ("IV", "EL EMPERADOR", "THE EMPEROR", "Estabilidad, autoridad, estructura y control."),
    5: ("V", "EL SUMO SACERDOTE", "THE HIEROPHANT", "Tradición, consejo sabio, compromiso."),
    6: ("VI", "LOS ENAMORADOS", "THE LOVERS", "Decisiones del corazón, unión, atracción mutua."),
    7: ("VII", "EL CARRO", "THE CHARIOT", "Triunfo, avance rápido, determinación."),
    8: ("VIII", "LA FUERZA", "STRENGTH", "Coraje, paciencia, dominio emocional y calma."),
    9: ("IX", "EL ERMITAÑO", "THE HERMIT", "Introspección, búsqueda de respuestas, pausa."),
    10: ("X", "LA RUEDA DE LA FORTUNA", "WHEEL OF FORTUNE", "Giro del destino, suerte inesperada, cambio."),
    11: ("XI", "LA JUSTICIA", "JUSTICE", "Equilibrio, verdad, karma y decisiones justas."),
    12: ("XII", "EL COLGADO", "THE HANGED MAN", "Nueva perspectiva, espera necesaria, soltar."),
    13: ("XIII", "LA MUERTE", "DEATH", "Transformación profunda, cierre de ciclo, renacer."),
    14: ("XIV", "LA TEMPLANZA", "TEMPERANCE", "Armonía, sanación, moderación y paciencia."),
    15: ("XV", "EL DIABLO", "THE DEVIL", "Tentación, apego intenso, pasión o bloqueo."),
    16: ("XVI", "LA TORRE", "THE TOWER", "Revelación repentina, cambio brusco que libera."),
    17: ("XVII", "LA ESTRELLA", "THE STAR", "Esperanza, renovación, brillo y deseos cumplidos."),
    18: ("XVIII", "LA LUNA", "THE MOON", "Emociones ocultas, sueños, ilusiones o dudas."),
    19: ("XIX", "EL SOL", "THE SUN", "Éxito total, alegría, claridad y vitalidad."),
    20: ("XX", "EL JUICIO", "JUDGEMENT", "Despertar, llamado importante, segunda oportunidad."),
    21: ("XXI", "EL MUNDO", "THE WORLD", "Cierre exitoso, plenitud, viaje o meta lograda."),
    22: ("XXII", "EL MAESTRO", "THE MASTER", "Destino cumplido, maestría espiritual.")
}

# ---------------------------------------------------------
# CONEXIÓN A GOOGLE SHEETS Y GEMINI (USANDO st.secrets)
# ---------------------------------------------------------
@st.cache_resource
def conectar_sheets():
    try:
        scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
        creds = Credentials.from_service_account_info(st.secrets["gcp_service_account"], scopes=scopes)
        client = gspread.authorize(creds)
        sheet_name = st.secrets.get("SHEET_NAME", "TikTokLiveQueue")
        return client.open(sheet_name).sheet1
    except Exception:
        return None

def generar_lectura_ia(usuario, pregunta, c1, c2):
    """Genera una lectura mística corta usando Gemini API."""
    api_key = st.secrets.get("GEMINI_API_KEY", "")
    if not api_key:
        return f"Hola {usuario}, las cartas {c1[1]} y {c2[1]} indican que viene claridad y movimiento positivo respecto a tu pregunta."
    try:
        client = genai.Client(api_key=api_key)
        prompt = (
            f"Eres una tarotista mística, cercana y directa en un TikTok Live. "
            f"El usuario '{usuario}' pregunta: '{pregunta}'. "
            f"Sus dos cartas son: {c1[1]} ({c1[3]}) y {c2[1]} ({c2[3]}). "
            f"Dale una respuesta envolvente y clara en español de máximo 38 palabras, "
            f"mencionando las cartas por su nombre y dirigiéndote a {usuario} por su nombre."
        )
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        return response.text.strip().replace('"', '')
    except Exception:
        return f"{usuario}, {c1[1]} junto a {c2[1]} revelan que pronto tendrás una señal muy clara sobre lo que preguntas. Confía en tu intuición."

async def _texto_a_audio_base64(texto, voz="es-MX-DaliaNeural"):
    communicate = edge_tts.Communicate(texto, voz, rate="+5%")
    audio_bytes = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_bytes += chunk["data"]
    return base64.b64encode(audio_bytes).decode("utf-8")

def obtener_audio_b64(texto, voz):
    try:
        return asyncio.run(_texto_a_audio_base64(texto, voz))
    except Exception:
        return ""

# ---------------------------------------------------------
# BARRA LATERAL (CONTROLES DE TRANSMISIÓN Y MODO PRUEBA)
# ---------------------------------------------------------
with st.sidebar:
    st.header("🔮 Control del Oráculo")
    modo_prueba = st.toggle("Modo Prueba (Sin Google Sheets)", value=True)
    desplazamiento_y = st.slider("Ajuste Vertical (px)", -60, 120, 15, step=5)
    voz_tts = st.selectbox("Voz del Avatar", ["es-MX-DaliaNeural", "es-ES-ElviraNeural", "es-CO-SalomeNeural", "es-VE-PaolaNeural"])
    auto_refresh = st.toggle("Auto-leer cola de TikTok", value=False)

    st.divider()
    st.subheader("Simular Pregunta en Vivo")
    test_user = st.text_input("Usuario", value="@flopifloooo")
    test_nombre = st.text_input("Nombre", value="flor")
    test_pregunta = st.text_input("Pregunta", value="que pasara hoy con gabriel?")
    col_c1, col_c2 = st.columns(2)
    num_c1 = col_c1.number_input("Carta 1 (1-22)", 1, 22, 1)
    num_c2 = col_c2.number_input("Carta 2 (1-22)", 1, 22, 8)
    cola_simulada = st.number_input("Personas en fila", 0, 200, 40)

    ejecutar_test = st.button("✨ Lanzar Lectura Ahora", use_container_width=True, type="primary")

# ---------------------------------------------------------
# ESTADO DE LA SESIÓN Y PROCESAMIENTO DE COLA
# ---------------------------------------------------------
if "lectura_actual" not in st.session_state:
    c1_init = ARCANOS[1]
    c2_init = ARCANOS[8]
    st.session_state.lectura_actual = {
        "nombre": "flor",
        "usuario": "@flopifloooo",
        "avatar": "https://api.dicebear.com/9.x/avataaars/svg?seed=Flor&backgroundColor=b6e3f4",
        "pregunta": "que pasara hoy con gabriel?",
        "c1": c1_init,
        "c2": c2_init,
        "en_fila": 40,
        "audio_b64": "",
        "id_unico": "init"
    }

# Acción manual desde botón de prueba
if ejecutar_test:
    c1 = ARCANOS.get(num_c1, ARCANOS[1])
    c2 = ARCANOS.get(num_c2, ARCANOS[8])
    texto_respuesta = generar_lectura_ia(test_nombre, test_pregunta, c1, c2)
    audio_b64 = obtener_audio_b64(texto_respuesta, voz_tts)
    st.session_state.lectura_actual = {
        "nombre": test_nombre,
        "usuario": test_user if test_user.startswith("@") else f"@{test_user}",
        "avatar": f"https://api.dicebear.com/9.x/avataaars/svg?seed={test_nombre}&backgroundColor=ffdfbf",
        "pregunta": test_pregunta,
        "c1": c1,
        "c2": c2,
        "en_fila": cola_simulada,
        "audio_b64": audio_b64,
        "id_unico": str(time.time())
    }

# Lectura desde Google Sheets si el modo prueba está desactivado
elif not modo_prueba and auto_refresh:
    sheet = conectar_sheets()
    if sheet:
        try:
            registros = sheet.get_all_records()
            pendientes = [ (i + 2, r) for i, r in enumerate(registros) if str(r.get("estado", "")).lower() in ["pendiente", ""] ]
            # Ordenar por prioridad (mayor primero)
            pendientes.sort(key=lambda x: int(x[1].get("prioridad", 0) or 0), reverse=True)
            if pendientes:
                fila_idx, item = pendientes[0]
                u_nick = str(item.get("usuario", "@espectador"))
                u_name = str(item.get("nombre", u_nick.replace("@", "")))
                u_preg = str(item.get("pregunta", "¿Qué me depara el destino hoy?"))
                u_avatar = str(item.get("avatar_url", "")) or f"https://api.dicebear.com/9.x/avataaars/svg?seed={u_name}"
                n1 = int(item.get("carta1", 0) or random.randint(1, 22))
                n2 = int(item.get("carta2", 0) or random.randint(1, 22))
                if n1 == n2:
                    n2 = (n1 % 22) + 1

                c1 = ARCANOS.get(n1, ARCANOS[1])
                c2 = ARCANOS.get(n2, ARCANOS[8])
                texto_respuesta = generar_lectura_ia(u_name, u_preg, c1, c2)
                audio_b64 = obtener_audio_b64(texto_respuesta, voz_tts)

                # Marcar como leído en Sheets
                col_estado = sheet.find("estado").col
                sheet.update_cell(fila_idx, col_estado, "leido")

                st.session_state.lectura_actual = {
                    "nombre": u_name,
                    "usuario": u_nick if u_nick.startswith("@") else f"@{u_nick}",
                    "avatar": u_avatar,
                    "pregunta": u_preg,
                    "c1": c1,
                    "c2": c2,
                    "en_fila": max(0, len(pendientes) - 1),
                    "audio_b64": audio_b64,
                    "id_unico": f"{fila_idx}_{time.time()}"
                }
        except Exception as e:
            st.sidebar.error(f"Error leyendo fila: {e}")

datos = st.session_state.lectura_actual
hora_actual = datetime.now().strftime("%I:%M %p").lower()

# ---------------------------------------------------------
# CSS GLOBAL DE STREAMLIT (FONDO MORADO Y CERO BORDES)
# ---------------------------------------------------------
st.markdown(f"""
<style>
    /* Ocultar elementos nativos de Streamlit */
    #MainMenu, header, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] {{
        display: none !important;
    }}
    .stApp {{
        background: radial-gradient(circle at 50% 25%, #692b7c 0%, #3a154d 45%, #1c0829 100%) !important;
        overflow: hidden !important;
    }}
    .block-container {{
        padding-top: {desplazamiento_y}px !important;
        padding-bottom: 0px !important;
        padding-left: 0.5rem !important;
        padding-right: 0.5rem !important;
        max-width: 460px !important;
    }}
    iframe {{
        border: none !important;
        background: transparent !important;
    }}
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------
# COMPONENTE VISUAL INTERACTIVO (AVATAR + LIP-SYNC + TAROT)
# ---------------------------------------------------------
html_oraculo = f"""
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Playfair+Display:ital,wght@0,600;1,600&family=Poppins:wght@400;600;700&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; user-select: none; }}
  body {{
    background: transparent;
    font-family: 'Poppins', sans-serif;
    color: #fff;
    display: flex;
    flex-direction: column;
    align-items: center;
    overflow: hidden;
    position: relative;
  }}

  /* Partículas místicas flotantes */
  .sparkle {{
    position: absolute;
    width: 4px;
    height: 4px;
    background: rgba(255, 225, 160, 0.65);
    border-radius: 50%;
    box-shadow: 0 0 8px #ffd27d;
    animation: floatUp 6s infinite ease-in-out;
    pointer-events: none;
  }}
  @keyframes floatUp {{
    0%, 100% {{ transform: translateY(0px) scale(1); opacity: 0.3; }}
    50% {{ transform: translateY(-18px) scale(1.4); opacity: 0.9; }}
  }}

  /* Contenedor del Avatar Brujita */
  .avatar-box {{
    width: 225px;
    height: 225px;
    position: relative;
    margin-top: 2px;
    animation: idleFloat 3.4s ease-in-out infinite;
    filter: drop-shadow(0 12px 22px rgba(0, 0, 0, 0.45));
  }}
  @keyframes idleFloat {{
    0%, 100% {{ transform: translateY(0px); }}
    50% {{ transform: translateY(-6px); }}
  }}

  /* Píldoras de Fila y Hora */
  .status-row {{
    display: flex;
    gap: 10px;
    margin-top: -6px;
    margin-bottom: 10px;
    z-index: 5;
  }}
  .pill {{
    background: rgba(28, 12, 42, 0.68);
    border: 1px solid rgba(255, 255, 255, 0.14);
    backdrop-filter: blur(8px);
    padding: 4px 13px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
    color: #f3e6ff;
    display: flex;
    align-items: center;
    gap: 6px;
    box-shadow: 0 4px 12px rgba(0,0,0,0.25);
  }}
  .pill span.icon {{
    color: #d79eff;
    font-size: 13px;
  }}

  /* Tarjeta de Lectura del Usuario */
  .user-card {{
    width: 94%;
    max-width: 390px;
    background: linear-gradient(135deg, rgba(42, 18, 62, 0.85) 0%, rgba(27, 10, 42, 0.9) 100%);
    border: 1.5px solid rgba(235, 195, 130, 0.45);
    border-radius: 50px;
    padding: 8px 18px 8px 10px;
    display: flex;
    align-items: center;
    gap: 12px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.4), inset 0 0 15px rgba(212, 145, 255, 0.12);
    margin-bottom: 14px;
    position: relative;
  }}
  .user-avatar-ring {{
    width: 64px;
    height: 64px;
    min-width: 64px;
    border-radius: 50%;
    padding: 2.5px;
    background: linear-gradient(135deg, #ffe29a, #c77dff);
    box-shadow: 0 0 12px rgba(255, 215, 130, 0.4);
  }}
  .user-avatar-ring img {{
    width: 100%;
    height: 100%;
    border-radius: 50%;
    object-fit: cover;
    background: #2b123d;
  }}
  .user-info {{
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }}
  .lectura-tag {{
    font-family: 'Cinzel', serif;
    font-size: 9px;
    letter-spacing: 1.8px;
    color: #e4c189;
    font-weight: 700;
    text-transform: uppercase;
  }}
  .user-display-name {{
    font-family: 'Playfair Display', serif;
    font-style: italic;
    font-size: 19px;
    font-weight: 700;
    color: #ffffff;
    line-height: 1.1;
  }}
  .user-handle {{
    font-size: 11px;
    color: #c7a9de;
    margin-bottom: 3px;
  }}
  .user-question {{
    font-family: 'Playfair Display', serif;
    font-style: italic;
    font-size: 14px;
    color: #fff5e4;
    line-height: 1.2;
    word-wrap: break-word;
  }}

  /* Contenedor de las 2 Cartas de Tarot */
  .cards-container {{
    display: flex;
    justify-content: center;
    gap: 14px;
    width: 94%;
    max-width: 390px;
  }}
  .tarot-slot {{
    display: flex;
    flex-direction: column;
    align-items: center;
    width: 48%;
    animation: cardReveal 0.7s cubic-bezier(0.22, 1, 0.36, 1);
  }}
  @keyframes cardReveal {{
    0% {{ opacity: 0; transform: translateY(16px) scale(0.94); }}
    100% {{ opacity: 1; transform: translateY(0) scale(1); }}
  }}
  .tarot-card {{
    width: 100%;
    aspect-ratio: 2 / 3.15;
    background: linear-gradient(180deg, #e7c98b 0%, #d4af6a 100%);
    border-radius: 10px;
    padding: 7px;
    box-shadow: 0 10px 25px rgba(0,0,0,0.55), 0 0 0 1.5px #8a6428;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    color: #2f1d0e;
    position: relative;
  }}
  .tarot-inner-border {{
    border: 1.5px solid #593a16;
    border-radius: 6px;
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 4px 6px;
    background: radial-gradient(circle at 50% 45%, #f5e1b5 0%, #dfc082 100%);
  }}
  .card-numeral {{
    font-family: 'Cinzel', serif;
    font-size: 13px;
    font-weight: 700;
    text-align: center;
    color: #3a230d;
    border-bottom: 1px solid rgba(89, 58, 22, 0.4);
    padding-bottom: 2px;
  }}
  .card-art {{
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 4px;
  }}
  .card-en-title {{
    font-family: 'Cinzel', serif;
    font-size: 10px;
    font-weight: 700;
    text-align: center;
    background: #f4e3be;
    border: 1px solid #6b471d;
    border-radius: 3px;
    padding: 2px 3px;
    color: #2b1808;
    letter-spacing: 0.5px;
  }}
  .card-es-label {{
    margin-top: 7px;
    font-family: 'Cinzel', serif;
    font-size: 12.5px;
    font-weight: 700;
    color: #f6e4bc;
    letter-spacing: 1px;
    text-shadow: 0 2px 6px rgba(0,0,0,0.8);
    text-align: center;
  }}

  /* Botón discreto por si el navegador bloquea el autoplay inicial */
  #btn-audio {{
    margin-top: 8px;
    background: rgba(255, 220, 150, 0.18);
    border: 1px solid rgba(255, 220, 150, 0.4);
    color: #ffe8b8;
    font-size: 11px;
    padding: 3px 10px;
    border-radius: 12px;
    cursor: pointer;
    display: none;
  }}
</style>
</head>
<body>

  <!-- Destellos de fondo -->
  <div class="sparkle" style="top: 12%; left: 18%; animation-delay: 0s;"></div>
  <div class="sparkle" style="top: 25%; right: 20%; animation-delay: 1.5s;"></div>
  <div class="sparkle" style="top: 48%; left: 10%; animation-delay: 2.8s;"></div>
  <div class="sparkle" style="top: 62%; right: 12%; animation-delay: 0.9s;"></div>

  <!-- AVATAR PNGTUBER SVG CON SINCRONIZACIÓN DE BOCA -->
  <div class="avatar-box">
    <svg viewBox="0 0 240 240" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">
      <!-- Cabello trasero -->
      <path d="M55 95 C45 145, 55 185, 75 195 L165 195 C185 185, 195 145, 185 95 Z" fill="#171226"/>
      <!-- Sombrero de bruja base -->
      <ellipse cx="120" cy="66" rx="76" ry="16" fill="#211836" stroke="#3c2a63" stroke-width="2"/>
      <path d="M76 66 Q105 12 142 18 Q132 42 162 66 Z" fill="#211836"/>
      <path d="M82 61 Q120 69 158 61" stroke="#8a4fff" stroke-width="5" fill="none" stroke-linecap="round"/>

      <!-- Vestido / Capa morada -->
      <path d="M62 198 C65 162, 85 152, 120 152 C155 152, 175 162, 178 198 Q166 210 154 198 Q142 210 130 198 Q120 210 110 198 Q98 210 86 198 Q74 210 62 198 Z" fill="#6b2fa0"/>
      <!-- Botones dorados -->
      <circle cx="98" cy="177" r="7" fill="#f7c873"/>
      <circle cx="142" cy="177" r="7" fill="#f7c873"/>

      <!-- Rostro -->
      <rect x="74" y="64" width="92" height="92" rx="44" fill="#ffe0c8"/>
      <!-- Flequillo -->
      <path d="M72 96 C72 60, 168 60, 168 96 C152 74, 134 72, 120 78 C106 72, 88 74, 72 96 Z" fill="#171226"/>

      <!-- Cejas -->
      <path d="M89 92 Q98 87 107 92" stroke="#171226" stroke-width="3.5" fill="none" stroke-linecap="round"/>
      <path d="M133 92 Q142 87 151 92" stroke="#171226" stroke-width="3.5" fill="none" stroke-linecap="round"/>

      <!-- Ojos -->
      <g id="ojos-abiertos">
        <ellipse cx="98" cy="108" rx="9.5" ry="11" fill="#1c162e"/>
        <circle cx="95" cy="104" r="3.5" fill="#ffffff"/>
        <ellipse cx="142" cy="108" rx="9.5" ry="11" fill="#1c162e"/>
        <circle cx="139" cy="104" r="3.5" fill="#ffffff"/>
      </g>
      <g id="ojos-cerrados" style="display:none;">
        <path d="M88 109 Q98 115 108 109" stroke="#1c162e" stroke-width="3.5" fill="none" stroke-linecap="round"/>
        <path d="M132 109 Q142 115 152 109" stroke="#1c162e" stroke-width="3.5" fill="none" stroke-linecap="round"/>
      </g>

      <!-- Rubor -->
      <ellipse cx="85" cy="122" rx="7" ry="4" fill="#ff9ebb" opacity="0.55"/>
      <ellipse cx="155" cy="122" rx="7" ry="4" fill="#ff9ebb" opacity="0.55"/>

      <!-- Boca Cerrada / Sonrisa suave -->
      <path id="boca-cerrada" d="M112 132 Q120 138 128 132" stroke="#63263a" stroke-width="3.2" fill="none" stroke-linecap="round"/>

      <!-- Boca Abierta (Para cuando habla) -->
      <g id="boca-abierta" style="display:none;">
        <ellipse cx="120" cy="134" rx="9.5" ry="8" fill="#63263a"/>
        <path d="M113 137 Q120 133 127 137 Q123 141 117 141 Z" fill="#ff758f"/>
      </g>
    </svg>
  </div>

  <!-- FILA Y HORA -->
  <div class="status-row">
    <div class="pill"><span class="icon">⏳</span> {datos["en_fila"]} en la fila</div>
    <div class="pill"><span class="icon">🕒</span> {hora_actual}</div>
  </div>

  <!-- TARJETA DEL USUARIO ACTIVO -->
  <div class="user-card">
    <div class="user-avatar-ring">
      <img src="{datos['avatar']}" alt="avatar"/>
    </div>
    <div class="user-info">
      <div class="lectura-tag">SU LECTURA</div>
      <div class="user-display-name">{datos['nombre']}</div>
      <div class="user-handle">{datos['usuario']}</div>
      <div class="user-question">{datos['pregunta']}</div>
    </div>
  </div>

  <!-- LAS DOS CARTAS DE TAROT -->
  <div class="cards-container">
    <!-- CARTA 1 -->
    <div class="tarot-slot">
      <div class="tarot-card">
        <div class="tarot-inner-border">
          <div class="card-numeral">{datos['c1'][0]}</div>
          <div class="card-art">
            <svg viewBox="0 0 100 130" width="92%" height="92%">
              <circle cx="50" cy="24" r="10" fill="none" stroke="#593a16" stroke-width="2"/>
              <path d="M40 24 Q45 19 50 24 T60 24" fill="none" stroke="#593a16" stroke-width="1.8"/>
              <circle cx="50" cy="52" r="12" fill="#e6b86a" stroke="#593a16" stroke-width="2"/>
              <path d="M32 98 L40 66 L60 66 L68 98 Z" fill="#b85d43" stroke="#593a16" stroke-width="2"/>
              <line x1="26" y1="36" x2="26" y2="75" stroke="#593a16" stroke-width="3" stroke-linecap="round"/>
              <circle cx="26" cy="33" r="3" fill="#fff3c4" stroke="#593a16" stroke-width="1.5"/>
              <rect x="20" y="98" width="60" height="22" rx="2" fill="#cfa255" stroke="#593a16" stroke-width="2"/>
            </svg>
          </div>
          <div class="card-en-title">{datos['c1'][2]}</div>
        </div>
      </div>
      <div class="card-es-label">{datos['c1'][1]}</div>
    </div>

    <!-- CARTA 2 -->
    <div class="tarot-slot" style="animation-delay: 0.15s;">
      <div class="tarot-card">
        <div class="tarot-inner-border">
          <div class="card-numeral">{datos['c2'][0]}</div>
          <div class="card-art">
            <svg viewBox="0 0 100 130" width="92%" height="92%">
              <circle cx="78" cy="26" r="11" fill="#f7d57c" stroke="#593a16" stroke-width="1.8"/>
              <path d="M35 20 Q42 15 49 20 T63 20" fill="none" stroke="#593a16" stroke-width="1.8"/>
              <circle cx="42" cy="48" r="11" fill="#f3d6a4" stroke="#593a16" stroke-width="2"/>
              <path d="M26 112 L33 62 L52 62 L58 112 Z" fill="#f7eed7" stroke="#593a16" stroke-width="2"/>
              <circle cx="66" cy="84" r="15" fill="#d48c46" stroke="#593a16" stroke-width="2"/>
              <circle cx="66" cy="82" r="9" fill="#e5a663" stroke="#593a16" stroke-width="1.5"/>
            </svg>
          </div>
          <div class="card-en-title">{datos['c2'][2]}</div>
        </div>
      </div>
      <div class="card-es-label">{datos['c2'][1]}</div>
    </div>
  </div>

  <button id="btn-audio" onclick="reproducirManual()">🔊 Activar Voz del Oráculo</button>
  <audio id="voz-oraculo" preload="auto"></audio>

<script>
  // Parpadeo natural cada 3.8 segundos
  setInterval(() => {{
    const abiertos = document.getElementById('ojos-abiertos');
    const cerrados = document.getElementById('ojos-cerrados');
    if (abiertos && cerrados) {{
      abiertos.style.display = 'none';
      cerrados.style.display = 'block';
      setTimeout(() => {{
        abiertos.style.display = 'block';
        cerrados.style.display = 'none';
      }}, 140);
    }}
  }}, 3800);

  // Sincronización labial con Web Audio API
  const audioB64 = "{datos['audio_b64']}";
  const audioEl = document.getElementById('voz-oraculo');
  const bocaCerrada = document.getElementById('boca-cerrada');
  const bocaAbierta = document.getElementById('boca-abierta');
  const btnAudio = document.getElementById('btn-audio');

  let audioCtx, analyser, source, dataArray;

  function iniciarLipSync() {{
    if (!audioCtx) {{
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      source = audioCtx.createMediaElementSource(audioEl);
      source.connect(analyser);
      analyser.connect(audioCtx.destination);
      dataArray = new Uint8Array(analyser.frequencyBinCount);
    }}
    if (audioCtx.state === 'suspended') {{
      audioCtx.resume();
    }}
    animarBoca();
  }}

  function animarBoca() {{
    if (audioEl.paused || audioEl.ended) {{
      bocaCerrada.style.display = 'block';
      bocaAbierta.style.display = 'none';
      return;
    }}
    analyser.getByteFrequencyData(dataArray);
    let suma = 0;
    for (let i = 0; i < 32; i++) suma += dataArray[i];
    const promedio = suma / 32;

    if (promedio > 18) {{
      bocaCerrada.style.display = 'none';
      bocaAbierta.style.display = 'block';
    }} else {{
      bocaCerrada.style.display = 'block';
      bocaAbierta.style.display = 'none';
    }}
    requestAnimationFrame(animarBoca);
  }}

  function reproducirManual() {{
    btnAudio.style.display = 'none';
    iniciarLipSync();
    audioEl.play();
  }}

  if (audioB64 && audioB64.length > 20) {{
    audioEl.src = "data:audio/mp3;base64," + audioB64;
    audioEl.onplay = () => iniciarLipSync();
    audioEl.onended = () => {{
      bocaCerrada.style.display = 'block';
      bocaAbierta.style.display = 'none';
    }};
    audioEl.play().catch(() => {{
      btnAudio.style.display = 'inline-block';
    }});
  }}
</script>
</body>
</html>
"""

components.html(html_oraculo, height=690, scrolling=False)

# Si está leyendo en vivo desde Google Sheets, refrescar cada 8 segundos
if not modo_prueba and auto_refresh:
    time.sleep(8)
    st.rerun()
