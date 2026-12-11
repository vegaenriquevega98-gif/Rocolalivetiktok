import asyncio
import base64
import datetime
import io
import time
import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import gspread
from google.oauth2.service_account import Credentials

try:
    import edge_tts
    EDGE_TTS_DISPONIBLE = True
except ImportError:
    EDGE_TTS_DISPONIBLE = False

try:
    from gtts import gTTS
    GTTS_DISPONIBLE = True
except ImportError:
    GTTS_DISPONIBLE = False

try:
    from google import genai
    GENAI_DISPONIBLE = True
except ImportError:
    GENAI_DISPONIBLE = False

st.set_page_config(page_title="Avatar IA Parlante - TikTok Live", page_icon="🤖", layout="centered")

ENCABEZADOS_9 = [
    "id", "timestamp", "usuario_id", "usuario_nombre",
    "pregunta", "estado", "vip", "categoria", "respuesta_ia"
]

@st.cache_resource
def conectar_sheets():
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive"
    ]
    if "gcp_service_account" in st.secrets:
        creds_dict = dict(st.secrets["gcp_service_account"])
    elif "gsheets" in st.secrets:
        creds_dict = dict(st.secrets["gsheets"])
    else:
        st.error("Falta configurar [gcp_service_account] en los Secrets.")
        st.stop()

    creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
    gc = gspread.authorize(creds)
    sheet_name = st.secrets.get("sheet_name", "NOMBRE_DE_TU_HOJA")
    sh = gc.open(sheet_name)
    try:
        ws = sh.worksheet("PreguntasIALive")
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title="PreguntasIALive", rows="5000", cols="9")
        ws.append_row(ENCABEZADOS_9)
    return ws

ws = conectar_sheets()

if "respaldo_ia" not in st.session_state:
    st.session_state.respaldo_ia = []
if "ts_lectura_ia" not in st.session_state:
    st.session_state.ts_lectura_ia = 0.0
if "pausa_cuota_hasta" not in st.session_state:
    st.session_state.pausa_cuota_hasta = 0.0
if "cache_respuestas_live" not in st.session_state:
    st.session_state.cache_respuestas_live = {}
if "ultimo_error_gemini" not in st.session_state:
    st.session_state.ultimo_error_gemini = ""

def obtener_datos_seguros(forzar: bool = False) -> list[dict]:
    ahora = time.time()
    if ahora < st.session_state.pausa_cuota_hasta:
        return st.session_state.respaldo_ia
    if not forzar and (ahora - st.session_state.ts_lectura_ia) < 8.0:
        return st.session_state.respaldo_ia
    try:
        datos = ws.get_all_records()
        st.session_state.respaldo_ia = datos
        st.session_state.ts_lectura_ia = ahora
        return datos
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = ahora + 20.0
        return st.session_state.respaldo_ia

def obtener_clave_gemini() -> str:
    for clave in ("GEMINI_API_KEY", "gemini_api_key", "GOOGLE_API_KEY", "api_key"):
        if clave in st.secrets and str(st.secrets[clave]).strip():
            return str(st.secrets[clave]).strip()
    return ""

def generar_audio_voz(item_id: str, texto: str, voz_codigo: str, ritmo: str, tono: str) -> str:
    if EDGE_TTS_DISPONIBLE:
        archivo_tmp = f"/tmp/ialive_{item_id}.mp3"
        async def _sintetizar():
            comm = edge_tts.Communicate(text=texto, voice=voz_codigo, rate=ritmo, pitch=tono)
            await comm.save(archivo_tmp)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_sintetizar())
            with open(archivo_tmp, "rb") as f:
                data = f.read()
            if len(data) > 500:
                return base64.b64encode(data).decode("utf-8")
        except Exception:
            pass
        finally:
            loop.close()

    if GTTS_DISPONIBLE:
        try:
            buf = io.BytesIO()
            tts = gTTS(text=texto, lang="es", slow=False)
            tts.write_to_fp(buf)
            data_gtts = buf.getvalue()
            if len(data_gtts) > 500:
                return base64.b64encode(data_gtts).decode("utf-8")
        except Exception:
            pass
    return ""

def responder_pregunta_en_vivo(
    item_id: str,
    fila_sheet_idx: int,
    usuario: str,
    pregunta: str,
    es_vip: bool,
    personalidad: str,
    voz_codigo: str,
    ritmo: str,
    tono: str,
    narrar_gratis: bool
) -> tuple[str, str]:
    clave_cache = f"{item_id}_{es_vip}_{voz_codigo}_{personalidad[:10]}"
    if clave_cache in st.session_state.cache_respuestas_live:
        return st.session_state.cache_respuestas_live[clave_cache]

    fecha_hoy = datetime.datetime.now().strftime("%Y-%m-%d")
    es_pregunta_chat = "?" in pregunta or "¿" in pregunta
    respuesta = ""
    uso_gemini = False
    api_key = obtener_clave_gemini()

    if GENAI_DISPONIBLE and api_key:
        try:
            client_ai = genai.Client(api_key=api_key)
            limite_palabras = "55 palabras" if es_vip else "36 palabras"
            nivel_vip = (
                "El usuario envió un regalo VIP: dale una respuesta completa, reveladora y con un dato extra valioso."
                if es_vip else
                "Responde o reacciona al comentario de forma natural, ágil y directa al grano."
            )
            tipo_msg = "pregunta" if es_pregunta_chat else "comenta"
            prompt = (
                f"Hoy es {fecha_hoy}. Eres el co-presentador de Inteligencia Artificial en un directo de TikTok Live. "
                f"Personalidad: {personalidad}. "
                f"El espectador '{usuario}' {tipo_msg} en el chat: '{pregunta}'. "
                f"{nivel_vip} "
                f"Responde en español natural en máximo {limite_palabras}, listo para leerse en voz alta, "
                f"sin usar emojis, asteriscos, listas ni viñetas."
            )
            for modelo in ("gemini-2.5-flash", "gemini-2.0-flash"):
                try:
                    resp = client_ai.models.generate_content(model=modelo, contents=prompt)
                    if resp and resp.text and len(resp.text.strip()) > 8:
                        respuesta = resp.text.strip().replace("*", "").replace("#", "")
                        uso_gemini = True
                        st.session_state.ultimo_error_gemini = ""
                        try:
                            ws.update_cell(fila_sheet_idx, 9, respuesta[:450])
                        except Exception:
                            pass
                        break
                except Exception as err_mod:
                    st.session_state.ultimo_error_gemini = str(err_mod)
        except Exception as e:
            st.session_state.ultimo_error_gemini = str(e)
    else:
        if not GENAI_DISPONIBLE:
            st.session_state.ultimo_error_gemini = "Falta 'google-genai' en requirements.txt"
        elif not api_key:
            st.session_state.ultimo_error_gemini = "Falta GEMINI_API_KEY válida en Secrets"

    if not respuesta:
        respuesta = (
            f"Te leo en el chat, {usuario}. Para activar mi respuesta inteligente completa en tiempo real "
            f"verifica que la clave GEMINI_API_KEY en los Secrets sea válida."
        )

    intro_voz = f"{usuario} pregunta: {pregunta}." if es_pregunta_chat else f"{usuario} comenta: {pregunta}."
    texto_locucion = f"{intro_voz} {respuesta}"

    b64_voz = ""
    if es_vip or narrar_gratis:
        b64_voz = generar_audio_voz(item_id, texto_locucion, voz_codigo, ritmo, tono)

    resultado = (respuesta, b64_voz)
    if uso_gemini:
        st.session_state.cache_respuestas_live[clave_cache] = resultado
    return resultado

if "pregunta_actual_id" not in st.session_state:
    st.session_state.pregunta_actual_id = None
if "inicio_pregunta" not in st.session_state:
    st.session_state.inicio_pregunta = time.time()

def avanzar_siguiente_pregunta(df: pd.DataFrame):
    if df.empty:
        return
    try:
        mostrando = df[df["estado"] == "mostrando"]
        for idx in mostrando.index:
            ws.update_cell(int(idx) + 2, 6, "respondida")

        en_cola = df[df["estado"] == "en_cola"].copy()
        if not en_cola.empty:
            en_cola["es_vip"] = en_cola["vip"].astype(str).str.upper() == "SI"
            en_cola = en_cola.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
            sig_idx = en_cola.index[0]
            sig = en_cola.iloc[0]
            ws.update_cell(int(sig_idx) + 2, 6, "mostrando")
            st.session_state.pregunta_actual_id = str(sig["id"])
            st.session_state.inicio_pregunta = time.time()

        st.session_state.ts_lectura_ia = 0.0
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = time.time() + 20.0

def construir_html_avatar_centrado(
    item_id: str,
    usuario: str,
    categoria: str,
    es_vip: bool,
    b64_voz: str,
    texto_js: str,
    url_imagen_custom: str = ""
) -> str:
    color_orbe = "#F59E0B" if es_vip else "#06B6D4"
    color_acento = "#F97316" if es_vip else "#10B981"
    etiqueta_estado = "👑 MODO VIP ACTIVO" if es_vip else "EN VIVO • LEYENDO CHAT"
    mostrar_boton = item_id != "reposo"

    if url_imagen_custom.strip():
        visual_avatar = f"""
        <div class="custom-avatar-frame">
            <img src="{url_imagen_custom.strip()}" class="custom-avatar-img" />
            <div class="voice-bars-overlay" id="voiceBars">
                <span></span><span></span><span></span><span></span><span></span>
            </div>
        </div>
        """
    else:
        visual_avatar = f"""
        <svg viewBox="0 0 180 180" class="ai-face-svg" id="aiFaceSvg">
            <defs>
                <radialGradient id="headGrad" cx="50%" cy="40%" r="60%">
                    <stop offset="0%" stop-color="#1E293B"/>
                    <stop offset="75%" stop-color="#0F172A"/>
                    <stop offset="100%" stop-color="#020617"/>
                </radialGradient>
                <linearGradient id="visorGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                    <stop offset="0%" stop-color="{color_orbe}"/>
                    <stop offset="100%" stop-color="{color_acento}"/>
                </linearGradient>
            </defs>
            <circle cx="90" cy="90" r="83" fill="none" stroke="{color_orbe}" stroke-width="2.5" stroke-dasharray="10 6" opacity="0.7" class="spin-ring"/>
            <rect x="18" y="68" width="10" height="44" rx="5" fill="{color_orbe}"/>
            <rect x="152" y="68" width="10" height="44" rx="5" fill="{color_orbe}"/>
            <rect x="30" y="26" width="120" height="128" rx="36" fill="url(#headGrad)" stroke="{color_orbe}" stroke-width="3.5"/>
            <rect x="45" y="54" width="90" height="34" rx="14" fill="#020617" stroke="#334155" stroke-width="2"/>
            <circle cx="70" cy="71" r="9.5" fill="url(#visorGrad)" class="ai-eye"/>
            <circle cx="110" cy="71" r="9.5" fill="url(#visorGrad)" class="ai-eye"/>
            <circle cx="73" cy="68" r="3.2" fill="#FFFFFF"/>
            <circle cx="113" cy="68" r="3.2" fill="#FFFFFF"/>
            <rect x="50" y="104" width="80" height="30" rx="13" fill="#020617" stroke="{color_orbe}" stroke-width="2"/>
            <g id="mouthBars" class="mouth-idle">
                <rect x="60" y="115" width="7" height="8" rx="3.5" fill="{color_acento}" class="mbar b1"/>
                <rect x="73" y="113" width="7" height="12" rx="3.5" fill="{color_orbe}" class="mbar b2"/>
                <rect x="86" y="111" width="7" height="16" rx="3.5" fill="#FFFFFF" class="mbar b3"/>
                <rect x="99" y="113" width="7" height="12" rx="3.5" fill="{color_orbe}" class="mbar b4"/>
                <rect x="112" y="115" width="7" height="8" rx="3.5" fill="{color_acento}" class="mbar b5"/>
            </g>
        </svg>
        """

    boton_html = (
        f'<button onclick="hablarIA(true)" style="margin-top:8px; background: linear-gradient(90deg, {color_orbe}, {color_acento}); border: none; color: #000; font-weight: 900; padding: 6px 16px; border-radius: 20px; cursor: pointer; font-size: 0.82rem;">'
        f'🔊 Escuchar / Repetir Voz IA</button>'
        if mostrar_boton else ""
    )

    return f"""
<div class="ai-stage-center">
    <div class="status-pill">
        <span class="live-dot"></span>
        <span>{etiqueta_estado} • {categoria}</span>
    </div>
    <div class="avatar-box">
        {visual_avatar}
    </div>
    <div class="user-target">
        {('Respondiendo a <b>@' + usuario + '</b>') if mostrar_boton else '🤖 <b>IA Lista para responder el chat</b>'}
    </div>
    <div id="statusVoz" class="status-sub">
        {('🎙️ Sincronizando voz en directo...' if mostrar_boton else 'Escribe tu pregunta o comentario en el chat')}
    </div>
    {boton_html}
</div>
<style>
body {{
    margin: 0;
    padding: 0;
    background: transparent;
}}
.ai-stage-center {{
    background: radial-gradient(circle at top, #0F2942 0%, #080C16 78%);
    border: 2px solid {color_orbe};
    border-radius: 22px;
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    font-family: sans-serif;
    box-shadow: 0 0 28px rgba(6, 182, 212, 0.28);
}}
.status-pill {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    background: rgba(2, 6, 23, 0.78);
    border: 1px solid {color_orbe};
    color: {color_orbe};
    font-weight: 900;
    font-size: 0.78rem;
    letter-spacing: 1px;
    padding: 4px 12px;
    border-radius: 20px;
    margin-bottom: 8px;
}}
.avatar-box {{
    width: 158px;
    height: 158px;
    display: flex;
    align-items: center;
    justify-content: center;
    margin: 0 auto;
}}
.ai-face-svg {{
    width: 156px;
    height: 156px;
    filter: drop-shadow(0 0 14px {color_orbe});
}}
.custom-avatar-frame {{
    position: relative;
    width: 148px;
    height: 148px;
    border-radius: 50%;
    border: 3px solid {color_orbe};
    box-shadow: 0 0 24px {color_orbe};
    overflow: hidden;
    margin: 0 auto;
}}
.custom-avatar-img {{
    width: 100%;
    height: 100%;
    object-fit: cover;
}}
.voice-bars-overlay {{
    position: absolute;
    bottom: 8px;
    left: 50%;
    transform: translateX(-50%);
    display: flex;
    gap: 4px;
    background: rgba(2, 6, 23, 0.82);
    padding: 4px 10px;
    border-radius: 12px;
}}
.voice-bars-overlay span {{
    width: 4px;
    height: 10px;
    background: {color_orbe};
    border-radius: 2px;
}}
.speaking .voice-bars-overlay span {{
    animation: barBounce 0.35s ease-in-out infinite alternate;
}}
.speaking .voice-bars-overlay span:nth-child(2) {{ animation-delay: 0.1s; }}
.speaking .voice-bars-overlay span:nth-child(3) {{ animation-delay: 0.2s; }}
.speaking .voice-bars-overlay span:nth-child(4) {{ animation-delay: 0.15s; }}
.spin-ring {{
    transform-origin: 90px 90px;
    animation: spinSlow 14s linear infinite;
}}
@keyframes spinSlow {{
    100% {{ transform: rotate(360deg); }}
}}
.ai-eye {{
    transform-origin: center;
    animation: blinkEye 4.5s infinite;
}}
@keyframes blinkEye {{
    0%, 94%, 100% {{ transform: scaleY(1); }}
    97% {{ transform: scaleY(0.1); }}
}}
.speaking .mbar {{
    transform-origin: center 119px;
    animation: mouthTalk 0.26s ease-in-out infinite alternate;
}}
.speaking .b1 {{ animation-duration: 0.22s; }}
.speaking .b2 {{ animation-duration: 0.31s; animation-delay: 0.06s; }}
.speaking .b3 {{ animation-duration: 0.19s; animation-delay: 0.12s; }}
.speaking .b4 {{ animation-duration: 0.28s; animation-delay: 0.04s; }}
.speaking .b5 {{ animation-duration: 0.24s; animation-delay: 0.09s; }}
@keyframes mouthTalk {{
    0% {{ transform: scaleY(0.45); }}
    100% {{ transform: scaleY(1.6); }}
}}
@keyframes barBounce {{
    0% {{ height: 5px; }}
    100% {{ height: 18px; }}
}}
.live-dot {{
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #10B981;
    box-shadow: 0 0 10px #10B981;
    display: inline-block;
}}
.user-target {{
    color: #FFFFFF;
    font-size: 1.38rem;
    margin-top: 6px;
}}
.status-sub {{
    color: #94A3B8;
    font-size: 0.85rem;
    margin-top: 2px;
}}
</style>
<script>
var b64Voz = "{b64_voz}";
var textoIA = "{texto_js}";
var itemId = "{item_id}";
var audioObj = null;

function activarAnimacionHabla(activa) {{
    var cont = document.querySelector(".avatar-box");
    var st = document.getElementById("statusVoz");
    if (!cont) return;
    if (activa) {{
        cont.classList.add("speaking");
        if (st) st.innerText = "🗣️ IA hablando en vivo...";
    }} else {{
        cont.classList.remove("speaking");
        if (st) st.innerText = "🤖 Escuchando el chat del directo...";
    }}
}}

function hablarIA(forzar) {{
    var clave = "ialive_hablo_" + itemId;
    if (!forzar && sessionStorage.getItem(clave) === "1") return;
    if (b64Voz) {{
        if (audioObj) audioObj.pause();
        audioObj = new Audio("data:audio/mp3;base64," + b64Voz);
        audioObj.volume = 1.0;
        audioObj.onplay = function() {{
            sessionStorage.setItem(clave, "1");
            activarAnimacionHabla(true);
        }};
        audioObj.onended = function() {{ activarAnimacionHabla(false); }};
        audioObj.onerror = function() {{ activarAnimacionHabla(false); }};
        audioObj.play().catch(function() {{ hablarNativo(clave); }});
    }} else {{
        hablarNativo(clave);
    }}
}}

function hablarNativo(clave) {{
    if (!('speechSynthesis' in window) || !textoIA) return;
    window.speechSynthesis.cancel();
    var u = new SpeechSynthesisUtterance(textoIA);
    u.lang = 'es-ES';
    u.rate = 1.08;
    u.onstart = function() {{
        sessionStorage.setItem(clave, "1");
        activarAnimacionHabla(true);
    }};
    u.onend = function() {{ activarAnimacionHabla(false); }};
    window.speechSynthesis.speak(u);
}}

hablarIA(false);
</script>
"""

# ---------------- PANEL LATERAL ----------------
with st.sidebar:
    st.header("🤖 Control Avatar IA Live")

    clave_detectada = bool(obtener_clave_gemini())
    if GENAI_DISPONIBLE and clave_detectada and not st.session_state.ultimo_error_gemini:
        st.success("✅ Gemini IA leyendo y respondiendo")
    else:
        st.warning(f"⚠️ Gemini IA: {st.session_state.ultimo_error_gemini or 'Configura GEMINI_API_KEY válida en Secrets'}")

    margen_arriba_vh = st.slider(
        "⬇️ Bajar posición en pantalla (%)",
        min_value=0,
        max_value=35,
        value=14,
        help="Empuja todo el bloque hacia el centro vertical de la pantalla del Live"
    )

    url_avatar_custom = st.text_input(
        "URL Imagen Avatar IA (Opcional)",
        value="",
        placeholder="Deja vacío para usar el Robot IA animado"
    )

    personalidades = {
        "🤖 Asistente Inteligente y Directo": "Claro, amable, preciso y fácil de entender para todo público",
        "🔥 Comentarista Carismático y Divertido": "Con humor ligero, chispa, energía de streamer y lenguaje cercano",
        "🧠 Experto Sabio y Analítico": "Profundo, objetivo, con datos concretos y explicaciones bien fundamentadas",
    }
    pers_sel = st.selectbox("Estilo de la IA", list(personalidades.keys()))
    personalidad_activa = personalidades[pers_sel]

    narrar_todas = st.toggle("Leer en voz alta todos los comentarios", value=True)
    voces_ia = {
        "🎙️ Voz Masculina Natural": ("es-MX-JorgeNeural", "+8%", "-2Hz"),
        "👩 Voz Femenina Clara": ("es-CO-SalomeNeural", "+8%", "0Hz"),
        "🔥 Locutor Dinámico": ("es-CO-GonzaloNeural", "+10%", "-2Hz"),
    }
    voz_sel = st.selectbox("Voz del Avatar IA", list(voces_ia.keys()))
    voz_code, ritmo_voz, tono_voz = voces_ia[voz_sel]

    tiempo_normal = st.slider("Segundos en pantalla (Chat Normal)", min_value=12, max_value=45, value=20)
    tiempo_vip = st.slider("Segundos en pantalla (Turno VIP 👑)", min_value=18, max_value=65, value=32)

    st.divider()
    if st.button("⏭️ Siguiente Comentario Ahora", type="primary", use_container_width=True):
        avanzar_siguiente_pregunta(pd.DataFrame(obtener_datos_seguros(forzar=True)))
        st.rerun()

    if st.button("🗑️ Limpiar Cola de Chat", use_container_width=True):
        ws.clear()
        ws.append_row(ENCABEZADOS_9)
        st.session_state.pregunta_actual_id = None
        st.session_state.respaldo_ia = []
        st.session_state.cache_respuestas_live = {}
        st.session_state.ts_lectura_ia = 0.0
        st.rerun()

# Estilos globales aplicando el desplazamiento vertical hacia el centro
st.markdown(f"""
<style>
.stApp {{
    background-color: #060913;
    color: #FFFFFF;
}}
header[data-testid="stHeader"] {{
    background: transparent !important;
}}
.block-container {{
    max-width: 520px !important;
    padding-top: {margen_arriba_vh}vh !important;
    padding-bottom: 1.5rem !important;
    padding-left: 0.9rem !important;
    padding-right: 0.9rem !important;
    margin: 0 auto !important;
}}
.cmd-banner {{
    background: linear-gradient(90deg, #0F172A, #164E63, #0F172A);
    border: 1px solid #06B6D4;
    padding: 9px 12px;
    border-radius: 14px;
    text-align: center;
    font-size: 0.92rem;
    margin: 0 auto 10px auto;
}}
.ai-card {{
    background: radial-gradient(circle at top, #0F2942 0%, #0F172A 65%, #080C16 100%);
    border: 2px solid #06B6D4;
    border-radius: 20px;
    padding: 16px 18px;
    box-shadow: 0 0 32px rgba(6, 182, 212, 0.28);
    text-align: center;
    margin: 0 auto;
}}
.ai-card-vip {{
    background: radial-gradient(circle at top, #422006 0%, #1E1B4B 60%, #080C16 100%);
    border: 3px solid #F59E0B;
    border-radius: 20px;
    padding: 16px 18px;
    box-shadow: 0 0 38px rgba(245, 158, 11, 0.45);
    text-align: center;
    margin: 0 auto;
}}
.cat-badge {{
    background: #164E63;
    color: #CFFAFE;
    border: 1px solid #06B6D4;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 0.78rem;
    font-weight: 800;
    letter-spacing: 0.8px;
    display: inline-block;
}}
.vip-badge {{
    background: linear-gradient(90deg, #FFD700, #F59E0B);
    color: #000000;
    font-weight: 900;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 0.78rem;
    margin-left: 6px;
    display: inline-block;
}}
.question-box {{
    background: rgba(30, 41, 59, 0.82);
    border: 1px solid #334155;
    border-top: 3px solid #38BDF8;
    border-radius: 12px;
    padding: 10px 13px;
    margin-top: 10px;
    font-size: 1rem;
    color: #E2E8F0;
    text-align: center;
}}
.answer-box {{
    background: rgba(15, 23, 42, 0.95);
    border: 1px solid #475569;
    border-top: 3px solid #10B981;
    border-radius: 14px;
    padding: 13px 15px;
    margin-top: 10px;
    font-size: 1.1rem;
    line-height: 1.5;
    color: #F8FAFC;
    text-align: center;
}}
.queue-box-title {{
    text-align: center;
    font-size: 1rem;
    font-weight: 800;
    color: #94A3B8;
    margin-top: 12px;
    margin-bottom: 6px;
}}
.queue-item {{
    background-color: #0F172A;
    border: 1px solid #1E293B;
    border-left: 4px solid #06B6D4;
    padding: 7px 10px;
    border-radius: 10px;
    margin-bottom: 6px;
    text-align: center;
}}
.queue-item-vip {{
    background-color: #271C08;
    border: 1px solid #B45309;
    border-left: 4px solid #F59E0B;
    padding: 7px 10px;
    border-radius: 10px;
    margin-bottom: 6px;
    text-align: center;
}}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="cmd-banner">
🤖 <b>¡Escribe tu pregunta o comentario en el chat y la IA te responde en vivo!</b><br>
🎁 <b>Regalo = 👑 Prioridad VIP #1</b>
</div>
""", unsafe_allow_html=True)

datos_base = obtener_datos_seguros(forzar=False)
df_base = pd.DataFrame(datos_base)

item_id_activo = None
respuesta_activa = ""
b64_voz_activa = ""
usuario_activo = ""
pregunta_activa = ""
categoria_activa = "💬 COMENTARIO CHAT"
es_vip_activo = False

if not df_base.empty and "estado" in df_base.columns:
    df_base["estado"] = df_base["estado"].astype(str).str.strip()
    mostrando_base = df_base[df_base["estado"] == "mostrando"]
    if not mostrando_base.empty:
        fila_idx = int(mostrando_base.index[0]) + 2
        fila = mostrando_base.iloc[0]
        item_id_activo = str(fila["id"])
        usuario_activo = str(fila["usuario_nombre"])
        pregunta_activa = str(fila["pregunta"])
        categoria_activa = str(fila.get("categoria") or "💬 COMENTARIO CHAT")
        es_vip_activo = str(fila.get("vip", "NO")).upper() == "SI"

        respuesta_activa, b64_voz_activa = responder_pregunta_en_vivo(
            item_id_activo,
            fila_idx,
            usuario_activo,
            pregunta_activa,
            es_vip_activo,
            personalidad_activa,
            voz_code,
            ritmo_voz,
            tono_voz,
            narrar_todas
        )

if item_id_activo:
    es_preg = "?" in pregunta_activa or "¿" in pregunta_activa
    intro_js = f"{usuario_activo} pregunta: {pregunta_activa}." if es_preg else f"{usuario_activo} comenta: {pregunta_activa}."
    texto_js = f"{intro_js} {respuesta_activa}".replace('"', "'").replace("\n", " ")

    avatar_html = construir_html_avatar_centrado(
        item_id_activo,
        usuario_activo,
        categoria_activa,
        es_vip_activo,
        b64_voz_activa,
        texto_js,
        url_avatar_custom
    )
    components.html(avatar_html, height=295)
else:
    avatar_reposo = construir_html_avatar_centrado(
        "reposo",
        "el chat en vivo",
        "🤖 LISTO PARA RESPONDER",
        False,
        "",
        "",
        url_avatar_custom
    )
    components.html(avatar_reposo, height=260)

@st.fragment(run_every=8)
def render_ia_live_centrada():
    datos = obtener_datos_seguros(forzar=False)
    df = pd.DataFrame(datos)

    if df.empty or "estado" not in df.columns:
        st.info("🤖 Avatar IA listo en vivo. ¡Escribe cualquier pregunta o comentario en el chat del Live!")
        return

    df["estado"] = df["estado"].astype(str).str.strip()
    mostrando_df = df[df["estado"] == "mostrando"]
    en_cola_df = df[df["estado"] == "en_cola"].copy()

    if mostrando_df.empty and not en_cola_df.empty:
        avanzar_siguiente_pregunta(df)
        st.rerun()

    if not mostrando_df.empty:
        actual = mostrando_df.iloc[0]
        item_id = str(actual["id"])

        if st.session_state.pregunta_actual_id != item_id:
            st.session_state.pregunta_actual_id = item_id
            st.session_state.inicio_pregunta = time.time()
            st.rerun()

        usuario = str(actual["usuario_nombre"])
        pregunta = str(actual["pregunta"])
        categoria = str(actual.get("categoria") or "💬 COMENTARIO CHAT")
        es_vip = str(actual.get("vip", "NO")).upper() == "SI"

        duracion_turno = tiempo_vip if es_vip else tiempo_normal
        transcurrido = int(time.time() - st.session_state.inicio_pregunta)

        if transcurrido >= duracion_turno:
            avanzar_siguiente_pregunta(df)
            st.rerun()

        clase_card = "ai-card-vip" if es_vip else "ai-card"
        badge_vip = '<span class="vip-badge">👑 TURNO VIP</span>' if es_vip else ""

        tarjeta_html = (
            f'<div class="{clase_card}">'
            f'<div><span class="cat-badge">{categoria}</span>{badge_vip}</div>'
            f'<div class="question-box">💬 <b>@{usuario}:</b> "{pregunta}"</div>'
            f'<div class="answer-box">🤖 <b>IA:</b> {respuesta_activa}</div>'
            f'</div>'
        )
        st.markdown(tarjeta_html, unsafe_allow_html=True)

        restante = max(0, duracion_turno - transcurrido)
        progreso = min(1.0, max(0.0, transcurrido / max(1, duracion_turno)))
        st.progress(progreso, text=f"⏳ Siguiente comentario en {restante}s")
    else:
        st.info("⏳ Esperando preguntas o comentarios en el chat del Live...")

    st.markdown(f'<div class="queue-box-title">💬 Siguientes en Cola ({len(en_cola_df)})</div>', unsafe_allow_html=True)
    if en_cola_df.empty:
        st.markdown('<div style="text-align:center; color:#64748B; font-size:0.86rem;">Cola vacía. ¡Escribe tu pregunta en el chat!</div>', unsafe_allow_html=True)
    else:
        en_cola_df["es_vip"] = en_cola_df["vip"].astype(str).str.upper() == "SI"
        en_cola_df = en_cola_df.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
        for idx, (_, item) in enumerate(en_cola_df.head(3).iterrows(), start=1):
            es_vip_item = item["es_vip"]
            clase_css = "queue-item-vip" if es_vip_item else "queue-item"
            etiqueta = "👑 #1 VIP • " if es_vip_item else f"#{idx} • "
            cola_html = (
                f'<div class="{clase_css}">'
                f'<div style="font-weight: bold; font-size: 0.9rem;">{etiqueta}@{item["usuario_nombre"]}</div>'
                f'<div style="font-size: 0.82rem; color: #CBD5E1; margin-top: 2px;">"{item["pregunta"]}"</div>'
                f'</div>'
            )
            st.markdown(cola_html, unsafe_allow_html=True)

render_ia_live_centrada()
