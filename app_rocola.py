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

st.set_page_config(page_title="IA Lectora de Chat en Vivo - TikTok Live", page_icon="🤖", layout="wide")

st.markdown("""
<style>
.stApp { background-color: #060913; color: #FFFFFF; }
.ai-card {
    background: radial-gradient(circle at top right, #0F2942 0%, #0F172A 65%, #080C16 100%);
    border: 2px solid #06B6D4;
    border-radius: 20px;
    padding: 22px 26px;
    box-shadow: 0 0 32px rgba(6, 182, 212, 0.28);
}
.ai-card-vip {
    background: radial-gradient(circle at top right, #422006 0%, #1E1B4B 60%, #080C16 100%);
    border: 3px solid #F59E0B;
    border-radius: 20px;
    padding: 22px 26px;
    box-shadow: 0 0 38px rgba(245, 158, 11, 0.45);
}
.cat-badge {
    background: #164E63;
    color: #CFFAFE;
    border: 1px solid #06B6D4;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 0.84rem;
    font-weight: 800;
    letter-spacing: 0.8px;
    display: inline-block;
}
.vip-badge {
    background: linear-gradient(90deg, #FFD700, #F59E0B);
    color: #000000;
    font-weight: 900;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 0.84rem;
    margin-left: 8px;
    display: inline-block;
}
.question-box {
    background: rgba(30, 41, 59, 0.78);
    border: 1px solid #334155;
    border-left: 5px solid #38BDF8;
    border-radius: 12px;
    padding: 13px 16px;
    margin-top: 14px;
    font-size: 1.08rem;
    color: #E2E8F0;
}
.answer-box {
    background: rgba(15, 23, 42, 0.94);
    border: 1px solid #475569;
    border-left: 5px solid #10B981;
    border-radius: 14px;
    padding: 16px 20px;
    margin-top: 12px;
    font-size: 1.15rem;
    line-height: 1.55;
    color: #F8FAFC;
}
.queue-item {
    background-color: #0F172A;
    border-left: 4px solid #06B6D4;
    padding: 10px 14px;
    border-radius: 10px;
    margin-bottom: 8px;
}
.queue-item-vip {
    background-color: #271C08;
    border-left: 4px solid #F59E0B;
    padding: 10px 14px;
    border-radius: 10px;
    margin-bottom: 8px;
}
.cmd-banner {
    background: linear-gradient(90deg, #0F172A, #164E63, #0F172A);
    border: 1px solid #06B6D4;
    padding: 12px 16px;
    border-radius: 14px;
    text-align: center;
    font-size: 1.04rem;
    margin-bottom: 16px;
}
</style>
""", unsafe_allow_html=True)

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
            limite_palabras = "60 palabras" if es_vip else "38 palabras"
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

# ---------------- PANEL LATERAL ----------------
with st.sidebar:
    st.header("🤖 Control IA Lectora de Chat")

    clave_detectada = bool(obtener_clave_gemini())
    if GENAI_DISPONIBLE and clave_detectada and not st.session_state.ultimo_error_gemini:
        st.success("✅ Gemini IA leyendo y respondiendo")
    else:
        st.warning(f"⚠️ Gemini IA: {st.session_state.ultimo_error_gemini or 'Configura GEMINI_API_KEY válida en Secrets'}")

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
    voz_sel = st.selectbox("Voz del Locutor IA", list(voces_ia.keys()))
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

st.markdown("""
<div class="cmd-banner">
🤖 <b>¡Escribe tu pregunta o comentario en el chat y la IA te lee y responde en vivo!</b>
&nbsp;|&nbsp; 🎁 <b>Envía un regalo = 👑 Prioridad VIP #1</b>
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

col_main, col_queue = st.columns([6, 4], gap="large")

with col_main:
    if item_id_activo:
        es_preg = "?" in pregunta_activa or "¿" in pregunta_activa
        intro_js = f"{usuario_activo} pregunta: {pregunta_activa}." if es_preg else f"{usuario_activo} comenta: {pregunta_activa}."
        texto_js = f"{intro_js} {respuesta_activa}".replace('"', "'").replace("\n", " ")
        color_orbe = "#F59E0B" if es_vip_activo else "#06B6D4"

        ai_core_html = f"""
<div class="ai-stage">
    <div class="ai-orb-wrap">
        <div class="ai-orb">
            <span style="font-size: 2rem;">🤖</span>
        </div>
    </div>
    <div class="ai-info">
        <div style="color: {color_orbe}; font-weight: 900; font-size: 0.82rem; letter-spacing: 1.4px;">
            INTELIGENCIA ARTIFICIAL EN VIVO • {categoria_activa}
        </div>
        <div style="color: #FFFFFF; font-size: 1.55rem; font-weight: 900; margin: 4px 0 10px 0;">
            Leyendo a @{usuario_activo}
        </div>
        <button onclick="hablarIA(true)" style="background: linear-gradient(90deg, {color_orbe}, #10B981); border: none; color: #000; font-weight: 900; padding: 7px 15px; border-radius: 8px; cursor: pointer; font-size: 0.84rem;">
            🔊 Escuchar / Repetir Voz IA
        </button>
    </div>
</div>
<style>
.ai-stage {{
    background: radial-gradient(circle at left, #0F2942 0%, #080C16 75%);
    border: 2px solid {color_orbe};
    border-radius: 18px;
    padding: 18px 22px;
    display: flex;
    align-items: center;
    gap: 20px;
    font-family: sans-serif;
    box-shadow: 0 0 26px rgba(6, 182, 212, 0.25);
}}
.ai-orb-wrap {{ flex-shrink: 0; }}
.ai-orb {{
    width: 96px;
    height: 96px;
    border-radius: 50%;
    background: radial-gradient(circle, #1E293B 20%, {color_orbe} 100%);
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 0 24px {color_orbe};
    animation: aiPulse 2s ease-in-out infinite alternate;
}}
@keyframes aiPulse {{
    0% {{ transform: scale(0.95); }}
    100% {{ transform: scale(1.05); }}
}}
.ai-info {{ flex-grow: 1; }}
</style>
<script>
var b64Voz = "{b64_voz_activa}";
var textoIA = "{texto_js}";
var itemId = "{item_id_activo}";
var audioObj = null;

function hablarIA(forzar) {{
    var clave = "ialive_hablo_" + itemId;
    if (!forzar && sessionStorage.getItem(clave) === "1") return;
    if (b64Voz) {{
        if (audioObj) audioObj.pause();
        audioObj = new Audio("data:audio/mp3;base64," + b64Voz);
        audioObj.volume = 1.0;
        audioObj.onplay = function() {{ sessionStorage.setItem(clave, "1"); }};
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
    u.onstart = function() {{ sessionStorage.setItem(clave, "1"); }};
    window.speechSynthesis.speak(u);
}}

hablarIA(false);
</script>
"""
        components.html(ai_core_html, height=150)

@st.fragment(run_every=8)
def render_ia_live_sincronizada():
    datos = obtener_datos_seguros(forzar=False)
    df = pd.DataFrame(datos)

    with col_main:
        if df.empty or "estado" not in df.columns:
            st.info("🤖 IA lista en vivo. ¡Escribe cualquier pregunta o comentario en el chat del Live!")
        else:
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

    with col_queue:
        if df.empty or "estado" not in df.columns:
            st.subheader("💬 Comentarios en Cola (0)")
            st.caption("La IA lee automáticamente el chat del directo.")
        else:
            en_cola_df = df[df["estado"].astype(str).str.strip() == "en_cola"].copy()
            st.subheader(f"💬 Comentarios en Cola ({len(en_cola_df)})")
            if en_cola_df.empty:
                st.caption("Cola vacía. ¡Escribe cualquier pregunta en el chat!")
            else:
                en_cola_df["es_vip"] = en_cola_df["vip"].astype(str).str.upper() == "SI"
                en_cola_df = en_cola_df.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
                for idx, (_, item) in enumerate(en_cola_df.head(8).iterrows(), start=1):
                    es_vip_item = item["es_vip"]
                    clase_css = "queue-item-vip" if es_vip_item else "queue-item"
                    etiqueta = "👑 #1 VIP • " if es_vip_item else f"#{idx} • "
                    cola_html = (
                        f'<div class="{clase_css}">'
                        f'<div style="font-weight: bold; font-size: 0.96rem;">{etiqueta}@{item["usuario_nombre"]} <span style="color:#38BDF8; font-size:0.82rem;">({item.get("categoria", "")})</span></div>'
                        f'<div style="font-size: 0.86rem; color: #CBD5E1; margin-top: 3px;">"{item["pregunta"]}"</div>'
                        f'</div>'
                    )
                    st.markdown(cola_html, unsafe_allow_html=True)

render_ia_live_sincronizada()
