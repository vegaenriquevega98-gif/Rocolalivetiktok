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

st.set_page_config(page_title="Oráculo & Horóscopo del Día IA - TikTok Live", page_icon="🔮", layout="wide")

st.markdown("""
<style>
.stApp { background-color: #070510; color: #FFFFFF; }
.oracle-card {
    background: radial-gradient(circle at top right, #2E1065 0%, #0F172A 65%, #090C12 100%);
    border: 2px solid #A855F7;
    border-radius: 20px;
    padding: 20px 24px;
    box-shadow: 0 0 35px rgba(168, 85, 247, 0.35);
}
.oracle-card-vip {
    background: radial-gradient(circle at top right, #451A03 0%, #1E1B4B 60%, #090C12 100%);
    border: 3px solid #F59E0B;
    border-radius: 20px;
    padding: 20px 24px;
    box-shadow: 0 0 40px rgba(245, 158, 11, 0.5);
}
.type-badge {
    background: #4C1D95;
    color: #E9D5FF;
    border: 1px solid #A855F7;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 0.84rem;
    font-weight: 800;
    letter-spacing: 1px;
    display: inline-block;
}
.zodiac-badge {
    background: #1E293B;
    color: #38BDF8;
    border: 1px solid #38BDF8;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 0.84rem;
    font-weight: 800;
    margin-left: 8px;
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
.horoscope-day-box {
    background: rgba(30, 27, 75, 0.72);
    border: 1px solid #6366F1;
    border-left: 5px solid #38BDF8;
    border-radius: 12px;
    padding: 12px 16px;
    margin-top: 12px;
    font-size: 0.98rem;
    line-height: 1.45;
    color: #E0F2FE;
}
.verdict-box {
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid #475569;
    border-left: 5px solid #EC4899;
    border-radius: 14px;
    padding: 14px 18px;
    margin-top: 12px;
    font-size: 1.1rem;
    line-height: 1.55;
    color: #F8FAFC;
}
.queue-item {
    background-color: #131126;
    border-left: 4px solid #8B5CF6;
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
    background: linear-gradient(90deg, #1E1B4B, #311042, #1E1B4B);
    border: 1px solid #6D28D9;
    padding: 12px 16px;
    border-radius: 14px;
    text-align: center;
    font-size: 1.02rem;
    margin-bottom: 16px;
}
</style>
""", unsafe_allow_html=True)

ENCABEZADOS_11 = [
    "id", "timestamp", "usuario_id", "usuario_nombre",
    "tipo", "consulta", "estado", "vip", "respuesta_ia", "porcentaje", "signo"
]

DIAS_SEMANA_ES = [
    "Lunes (Regente: La Luna — Intuición y Emociones)",
    "Martes (Regente: Marte — Pasión, Impulso y Decisiones)",
    "Miércoles (Regente: Mercurio — Mensajes, Verdades y Movimientos)",
    "Jueves (Regente: Júpiter — Expansión, Suerte y Abundancia)",
    "Viernes (Regente: Venus — Amor, Atracción y Vínculos)",
    "Sábado (Regente: Saturno — Destino, Pruebas y Compromisos)",
    "Domingo (Regente: El Sol — Claridad, Éxito y Revelaciones)",
]

MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"
]

def obtener_contexto_fecha_hoy() -> tuple[str, str, str]:
    """Devuelve (clave_fecha, fecha_legible, energia_planetaria_hoy) en UTC-4."""
    tz_ve = datetime.timezone(datetime.timedelta(hours=-4))
    ahora = datetime.datetime.now(tz_ve)
    clave_fecha = ahora.strftime("%Y-%m-%d")
    fecha_legible = f"{ahora.day} de {MESES_ES[ahora.month]} de {ahora.year}"
    energia_dia = DIAS_SEMANA_ES[ahora.weekday()]
    return clave_fecha, fecha_legible, energia_dia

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
        ws = sh.worksheet("OraculoLive")
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title="OraculoLive", rows="5000", cols="11")
        ws.append_row(ENCABEZADOS_11)
    return ws

ws = conectar_sheets()

if "respaldo_oraculo" not in st.session_state:
    st.session_state.respaldo_oraculo = []
if "ts_lectura_oraculo" not in st.session_state:
    st.session_state.ts_lectura_oraculo = 0.0
if "pausa_cuota_hasta" not in st.session_state:
    st.session_state.pausa_cuota_hasta = 0.0
if "cache_respuestas_ia" not in st.session_state:
    st.session_state.cache_respuestas_ia = {}
if "cache_horoscopo_hoy" not in st.session_state:
    st.session_state.cache_horoscopo_hoy = {}
if "ultimo_error_gemini" not in st.session_state:
    st.session_state.ultimo_error_gemini = ""

def obtener_datos_seguros(forzar: bool = False) -> list[dict]:
    ahora = time.time()
    if ahora < st.session_state.pausa_cuota_hasta:
        return st.session_state.respaldo_oraculo
    if not forzar and (ahora - st.session_state.ts_lectura_oraculo) < 8.0:
        return st.session_state.respaldo_oraculo
    try:
        datos = ws.get_all_records()
        st.session_state.respaldo_oraculo = datos
        st.session_state.ts_lectura_oraculo = ahora
        return datos
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = ahora + 20.0
        return st.session_state.respaldo_oraculo

def obtener_clave_gemini() -> str:
    for clave in ("GEMINI_API_KEY", "gemini_api_key", "GOOGLE_API_KEY", "api_key"):
        if clave in st.secrets and str(st.secrets[clave]).strip():
            return str(st.secrets[clave]).strip()
    return ""

def llamar_gemini(prompt: str) -> str:
    api_key = obtener_clave_gemini()
    if not GENAI_DISPONIBLE:
        st.session_state.ultimo_error_gemini = "Falta 'google-genai' en requirements.txt"
        return ""
    if not api_key:
        st.session_state.ultimo_error_gemini = "Falta GEMINI_API_KEY en Secrets"
        return ""

    try:
        client_ai = genai.Client(api_key=api_key)
        for modelo in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                resp = client_ai.models.generate_content(model=modelo, contents=prompt)
                if resp and resp.text and len(resp.text.strip()) > 10:
                    st.session_state.ultimo_error_gemini = ""
                    return resp.text.strip().replace("*", "").replace("#", "")
            except Exception as err_mod:
                st.session_state.ultimo_error_gemini = str(err_mod)
    except Exception as e:
        st.session_state.ultimo_error_gemini = str(e)
    return ""

def obtener_horoscopo_del_dia(signo: str) -> str:
    """Obtiene y guarda en caché el horóscopo del día de hoy para ese signo."""
    clave_fecha, fecha_legible, energia_dia = obtener_contexto_fecha_hoy()
    tiene_signo = "No Indicado" not in signo
    clave_cache = f"{clave_fecha}_{signo if tiene_signo else 'GENERAL'}"

    if clave_cache in st.session_state.cache_horoscopo_hoy:
        return st.session_state.cache_horoscopo_hoy[clave_cache]

    if tiene_signo:
        prompt_horo = (
            f"Hoy es {fecha_legible}, {energia_dia}. "
            f"Redacta el horóscopo diario real de hoy para {signo} en máximo 26 palabras, "
            f"enfocado en su energía emocional, decisiones y oportunidades del día. Sin emojis ni asteriscos."
        )
    else:
        prompt_horo = (
            f"Hoy es {fecha_legible}, {energia_dia}. "
            f"Redacta el clima astral general de hoy en máximo 24 palabras, "
            f"indicando qué energía domina hoy para todos los signos. Sin emojis ni asteriscos."
        )

    texto_horo = llamar_gemini(prompt_horo)
    if texto_horo:
        st.session_state.cache_horoscopo_hoy[clave_cache] = texto_horo
        return texto_horo

    if tiene_signo:
        return f"Hoy {fecha_legible} ({energia_dia.split('—')[0].strip()}), {signo} recibe un impulso clave para aclarar vínculos y mover planes pendientes."
    return f"Hoy {fecha_legible} ({energia_dia.split('—')[0].strip()}), la energía astral favorece las decisiones valientes y mensajes inesperados."

def generar_audio_voz(item_id: str, texto: str, voz_codigo: str, ritmo: str, tono: str) -> str:
    if EDGE_TTS_DISPONIBLE:
        archivo_tmp = f"/tmp/oraculo_{item_id}.mp3"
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

def consultar_oraculo_y_voz(
    item_id: str,
    usuario: str,
    tipo: str,
    consulta: str,
    signo: str,
    porcentaje: int,
    es_vip: bool,
    voz_codigo: str,
    ritmo: str,
    tono: str,
    narrar_gratis: bool
) -> tuple[str, str, str]:
    """Devuelve (horoscopo_del_dia, veredicto_relacionado, b64_voz)."""
    clave_cache = f"{item_id}_{es_vip}_{voz_codigo}"
    if clave_cache in st.session_state.cache_respuestas_ia:
        return st.session_state.cache_respuestas_ia[clave_cache]

    clave_fecha, fecha_legible, energia_dia = obtener_contexto_fecha_hoy()
    horoscopo_hoy = obtener_horoscopo_del_dia(signo)
    tiene_signo = "No Indicado" not in signo

    if es_vip:
        prompt = (
            f"Eres un Astrólogo y Oráculo experto en un TikTok Live hoy {fecha_legible} ({energia_dia}). "
            f"El espectador '{usuario}' desbloqueó su LECTURA VIP sobre {tipo}: '{consulta}'. "
            f"Signo: '{signo}'. Intensidad marcada: {porcentaje}%. "
            f"Horóscopo del día de hoy para este caso: '{horoscopo_hoy}'. "
            f"Relaciona directamente lo que marca su horóscopo de hoy con su pregunta de {tipo.lower()}, "
            f"explicando cómo influye la energía de hoy en su situación y cerrando con 2 números de la suerte. "
            f"Máximo 55 palabras, profundo y envolvente. Sin emojis ni asteriscos."
        )
    else:
        guia_signo = (
            f"Conecta directamente el horóscopo de hoy de '{signo}' ('{horoscopo_hoy}') con su consulta sobre {tipo.lower()}."
            if tiene_signo else
            f"Usa el clima astral de hoy ('{horoscopo_hoy}') para responder su consulta y dile que ponga su signo para personalizarlo al máximo."
        )
        prompt = (
            f"Eres un Astrólogo y Oráculo en un TikTok Live hoy {fecha_legible} ({energia_dia}). "
            f"Responde a '{usuario}' sobre {tipo}: '{consulta}' (marcador: {porcentaje}%). "
            f"{guia_signo} Máximo 36 palabras, certero y directo. Sin emojis ni asteriscos."
        )

    veredicto = llamar_gemini(prompt)
    uso_gemini_real = bool(veredicto)

    if not veredicto:
        if tiene_signo:
            veredicto = (
                f"{usuario}, según tu horóscopo de hoy para {signo} con un {porcentaje}% de intensidad en {tipo.lower()}, "
                f"la energía del día impulsa una respuesta clara en tu camino; mantente receptivo a una señal hoy mismo."
            )
        else:
            veredicto = (
                f"{usuario}, los astros hoy marcan un {porcentaje}% de intensidad en {tipo.lower()}. "
                f"Escribe tu signo en el chat (ej. !amor Leo) para cruzar tu pregunta con tu horóscopo del día."
            )

    b64_voz = ""
    if es_vip or narrar_gratis:
        b64_voz = generar_audio_voz(item_id, veredicto, voz_codigo, ritmo, tono)

    resultado = (horoscopo_hoy, veredicto, b64_voz)
    if uso_gemini_real:
        st.session_state.cache_respuestas_ia[clave_cache] = resultado
    return resultado

if "lectura_actual_id" not in st.session_state:
    st.session_state.lectura_actual_id = None
if "inicio_lectura" not in st.session_state:
    st.session_state.inicio_lectura = time.time()

def avanzar_siguiente_lectura(df: pd.DataFrame):
    if df.empty:
        return
    try:
        mostrando = df[df["estado"] == "mostrando"]
        for idx in mostrando.index:
            ws.update_cell(int(idx) + 2, 7, "completada")

        en_cola = df[df["estado"] == "en_cola"].copy()
        if not en_cola.empty:
            en_cola["es_vip"] = en_cola["vip"].astype(str).str.upper() == "SI"
            en_cola = en_cola.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
            sig_idx = en_cola.index[0]
            sig = en_cola.iloc[0]
            ws.update_cell(int(sig_idx) + 2, 7, "mostrando")
            st.session_state.lectura_actual_id = str(sig["id"])
            st.session_state.inicio_lectura = time.time()

        st.session_state.ts_lectura_oraculo = 0.0
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = time.time() + 20.0

# ---------------- PANEL LATERAL DEL ORÁCULO ----------------
_, fecha_hoy_str, energia_hoy_str = obtener_contexto_fecha_hoy()

with st.sidebar:
    st.header("🔮 Horóscopo & Oráculo")
    st.caption(f"📅 **{fecha_hoy_str}**\n\n🪐 {energia_hoy_str}")

    clave_detectada = bool(obtener_clave_gemini())
    if GENAI_DISPONIBLE and clave_detectada and not st.session_state.ultimo_error_gemini:
        st.success("✅ Motor Gemini IA conectado")
    else:
        st.warning(f"⚠️ Gemini IA: {st.session_state.ultimo_error_gemini or 'Revisar GEMINI_API_KEY en Secrets'}")

    narrar_todas = st.toggle("Narrar con voz también las consultas gratis", value=True)
    voces_oraculo = {
        "🎙️ Voz Mística Grave (Masculina)": ("es-MX-JorgeNeural", "+4%", "-10Hz"),
        "🔮 Pitonisa Enigmática (Femenina)": ("es-CO-SalomeNeural", "+6%", "-2Hz"),
        "🔥 Narrador Intenso (Masculina)": ("es-CO-GonzaloNeural", "+10%", "-4Hz"),
    }
    voz_sel = st.selectbox("Voz del Oráculo IA", list(voces_oraculo.keys()))
    voz_code, ritmo_voz, tono_voz = voces_oraculo[voz_sel]

    tiempo_gratis = st.slider("Segundos en pantalla (Consulta Gratis)", min_value=12, max_value=45, value=22)
    tiempo_vip = st.slider("Segundos en pantalla (Lectura VIP 👑)", min_value=18, max_value=65, value=34)

    st.divider()
    if st.button("⏭️ Siguiente Consulta Ahora", type="primary", use_container_width=True):
        avanzar_siguiente_lectura(pd.DataFrame(obtener_datos_seguros(forzar=True)))
        st.rerun()

    if st.button("🗑️ Reiniciar Hoja (11 Columnas)", use_container_width=True):
        ws.clear()
        ws.append_row(ENCABEZADOS_11)
        st.session_state.lectura_actual_id = None
        st.session_state.respaldo_oraculo = []
        st.session_state.cache_respuestas_ia = {}
        st.session_state.cache_horoscopo_hoy = {}
        st.session_state.ts_lectura_oraculo = 0.0
        st.rerun()

st.markdown(f"""
<div class="cmd-banner">
🔮 <b>Horóscopo de Hoy ({fecha_hoy_str}):</b>
<code>!amor Virgo con Leo</code> &nbsp;|&nbsp;
<code>!suerte Escorpio</code> &nbsp;|&nbsp;
<code>!futuro Aries</code> &nbsp;|&nbsp;
🎁 <b>Regalo = 👑 Carta Astral VIP #1</b>
</div>
""", unsafe_allow_html=True)

datos_base = obtener_datos_seguros(forzar=False)
df_base = pd.DataFrame(datos_base)

item_id_activo = None
horoscopo_dia_activo = ""
b64_voz_activa = ""
veredicto_activo = ""
usuario_activo = ""
tipo_activo = ""
consulta_activa = ""
signo_activo = "✨ Signo No Indicado"
porcentaje_activo = 50
es_vip_activo = False

if not df_base.empty and "estado" in df_base.columns:
    df_base["estado"] = df_base["estado"].astype(str).str.strip()
    mostrando_base = df_base[df_base["estado"] == "mostrando"]
    if not mostrando_base.empty:
        fila = mostrando_base.iloc[0]
        item_id_activo = str(fila["id"])
        usuario_activo = str(fila["usuario_nombre"])
        tipo_activo = str(fila["tipo"]).upper()
        consulta_activa = str(fila["consulta"])
        signo_activo = str(fila.get("signo") or "✨ Signo No Indicado")
        porcentaje_activo = int(fila.get("porcentaje") or 75)
        es_vip_activo = str(fila.get("vip", "NO")).upper() == "SI"

        horoscopo_dia_activo, veredicto_activo, b64_voz_activa = consultar_oraculo_y_voz(
            item_id_activo,
            usuario_activo,
            tipo_activo,
            consulta_activa,
            signo_activo,
            porcentaje_activo,
            es_vip_activo,
            voz_code,
            ritmo_voz,
            tono_voz,
            narrar_todas
        )

col_main, col_queue = st.columns([6, 4], gap="large")

with col_main:
    if item_id_activo:
        veredicto_js = veredicto_activo.replace('"', "'").replace("\n", " ")
        color_orbe = "#F59E0B" if es_vip_activo else "#A855F7"
        color_sec = "#EF4444" if tipo_activo == "AMOR" else ("#10B981" if tipo_activo == "SUERTE" else "#38BDF8")

        orbe_html = f"""
<div class="crystal-stage">
    <div class="orb-container">
        <div class="crystal-orb">
            <div class="orb-core">{porcentaje_activo}%</div>
        </div>
    </div>
    <div class="orb-details">
        <div style="color: {color_sec}; font-weight: 900; font-size: 0.82rem; letter-spacing: 1.5px;">
            {tipo_activo} &nbsp;•&nbsp; {signo_activo.upper()}
        </div>
        <div style="color: #FFFFFF; font-size: 1.65rem; font-weight: 900; margin: 4px 0 10px 0;">
            @{usuario_activo}
        </div>
        <div class="meter-bg">
            <div class="meter-fill" style="width: {porcentaje_activo}%;"></div>
        </div>
        <div style="margin-top: 12px;">
            <button onclick="hablarOraculo(true)" style="background: linear-gradient(90deg, {color_orbe}, {color_sec}); border: none; color: #FFF; font-weight: bold; padding: 6px 14px; border-radius: 8px; cursor: pointer; font-size: 0.82rem;">
                🔊 Escuchar / Repetir Voz Astral
            </button>
        </div>
    </div>
</div>
<style>
.crystal-stage {{
    background: radial-gradient(circle at left, #1E1B4B 0%, #0B091A 75%);
    border: 2px solid {color_orbe};
    border-radius: 18px;
    padding: 20px 22px;
    display: flex;
    align-items: center;
    gap: 22px;
    box-shadow: 0 0 28px rgba(168, 85, 247, 0.28);
    font-family: sans-serif;
}}
.orb-container {{ flex-shrink: 0; }}
.crystal-orb {{
    width: 118px;
    height: 118px;
    border-radius: 50%;
    background: radial-gradient(circle at 30% 30%, {color_sec}, {color_orbe} 55%, #090514 90%);
    box-shadow: 0 0 28px {color_orbe}, inset 0 0 18px rgba(255,255,255,0.45);
    display: flex;
    align-items: center;
    justify-content: center;
    animation: pulseOrb 2.4s ease-in-out infinite alternate;
}}
.orb-core {{
    font-size: 1.6rem;
    font-weight: 900;
    color: #FFFFFF;
    text-shadow: 0 2px 10px rgba(0,0,0,0.85);
}}
@keyframes pulseOrb {{
    0% {{ transform: scale(0.95); box-shadow: 0 0 18px {color_orbe}; }}
    100% {{ transform: scale(1.04); box-shadow: 0 0 36px {color_sec}; }}
}}
.orb-details {{ flex-grow: 1; }}
.meter-bg {{
    width: 100%;
    height: 14px;
    background: #1E293B;
    border-radius: 10px;
    overflow: hidden;
    border: 1px solid #334155;
}}
.meter-fill {{
    height: 100%;
    background: linear-gradient(90deg, {color_orbe}, {color_sec});
    border-radius: 10px;
    transition: width 0.8s ease;
}}
</style>
<script>
var b64Voz = "{b64_voz_activa}";
var textoOraculo = "{veredicto_js}";
var itemId = "{item_id_activo}";
var audioObj = null;

function hablarOraculo(forzar) {{
    var clave = "oraculo_hablo_" + itemId;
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
    if (!('speechSynthesis' in window) || !textoOraculo) return;
    window.speechSynthesis.cancel();
    var u = new SpeechSynthesisUtterance(textoOraculo);
    u.lang = 'es-ES';
    u.rate = 1.05;
    u.pitch = 0.9;
    u.onstart = function() {{ sessionStorage.setItem(clave, "1"); }};
    window.speechSynthesis.speak(u);
}}

hablarOraculo(false);
</script>
"""
        components.html(orbe_html, height=185)

@st.fragment(run_every=8)
def render_oraculo_sincronizado():
    datos = obtener_datos_seguros(forzar=False)
    df = pd.DataFrame(datos)

    with col_main:
        if df.empty or "estado" not in df.columns:
            st.info("🔮 Oráculo listo. ¡Escribe **!amor [tu signo]**, **!suerte [tu signo]** o **!futuro [tu signo]**!")
        else:
            df["estado"] = df["estado"].astype(str).str.strip()
            mostrando_df = df[df["estado"] == "mostrando"]
            en_cola_df = df[df["estado"] == "en_cola"].copy()

            if mostrando_df.empty and not en_cola_df.empty:
                avanzar_siguiente_lectura(df)
                st.rerun()

            if not mostrando_df.empty:
                actual = mostrando_df.iloc[0]
                item_id = str(actual["id"])

                if st.session_state.lectura_actual_id != item_id:
                    st.session_state.lectura_actual_id = item_id
                    st.session_state.inicio_lectura = time.time()
                    st.rerun()

                usuario = str(actual["usuario_nombre"])
                tipo = str(actual["tipo"]).upper()
                consulta = str(actual["consulta"])
                signo = str(actual.get("signo") or "✨ Signo No Indicado")
                es_vip = str(actual.get("vip", "NO")).upper() == "SI"

                duracion_turno = tiempo_vip if es_vip else tiempo_gratis
                transcurrido = int(time.time() - st.session_state.inicio_lectura)

                if transcurrido >= duracion_turno:
                    avanzar_siguiente_lectura(df)
                    st.rerun()

                clase_card = "oracle-card-vip" if es_vip else "oracle-card"
                badge_vip = '<span class="vip-badge">👑 LECTURA VIP DESBLOQUEADA</span>' if es_vip else ""

                tarjeta_html = (
                    f'<div class="{clase_card}">'
                    f'<div><span class="type-badge">✨ {tipo}</span><span class="zodiac-badge">{signo}</span>{badge_vip}</div>'
                    f'<p style="margin: 12px 0 0 0; color: #CBD5E1; font-size: 1rem;">Consulta de <b style="color: #38BDF8;">@{usuario}</b>: <i>"{consulta}"</i></p>'
                    f'<div class="horoscope-day-box">🪐 <b>Horóscopo de Hoy ({fecha_hoy_str}):</b> {horoscopo_dia_activo}</div>'
                    f'<div class="verdict-box">🔮 <b>Respuesta para tu consulta:</b> {veredicto_activo}</div>'
                    f'</div>'
                )
                st.markdown(tarjeta_html, unsafe_allow_html=True)

                restante = max(0, duracion_turno - transcurrido)
                progreso = min(1.0, max(0.0, transcurrido / max(1, duracion_turno)))
                st.progress(progreso, text=f"⏳ Siguiente consulta en {restante}s")
            else:
                st.info("⏳ Esperando preguntas en el chat (`!amor Aries`, `!suerte Leo`, `!futuro Piscis`)...")

    with col_queue:
        if df.empty or "estado" not in df.columns:
            st.subheader("📜 Consultas en Espera (0)")
            st.caption("Envía `!amor [signo]` o `!suerte [signo]` en el chat.")
        else:
            en_cola_df = df[df["estado"].astype(str).str.strip() == "en_cola"].copy()
            st.subheader(f"📜 Consultas en Espera ({len(en_cola_df)})")
            if en_cola_df.empty:
                st.caption("Cola vacía. ¡Escribe `!amor` o `!suerte` con tu signo en el chat!")
            else:
                en_cola_df["es_vip"] = en_cola_df["vip"].astype(str).str.upper() == "SI"
                en_cola_df = en_cola_df.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
                for idx, (_, item) in enumerate(en_cola_df.head(8).iterrows(), start=1):
                    es_vip_item = item["es_vip"]
                    clase_css = "queue-item-vip" if es_vip_item else "queue-item"
                    etiqueta = "👑 #1 VIP • " if es_vip_item else f"#{idx} • "
                    signo_item = item.get("signo") or ""
                    cola_html = (
                        f'<div class="{clase_css}">'
                        f'<div style="font-weight: bold; font-size: 0.98rem;">{etiqueta}[{item["tipo"]}] @{item["usuario_nombre"]} <span style="color:#38BDF8; font-size:0.85rem;">({signo_item})</span></div>'
                        f'<div style="font-size: 0.86rem; color: #94A3B8; margin-top: 3px;">"{item["consulta"]}"</div>'
                        f'</div>'
                    )
                    st.markdown(cola_html, unsafe_allow_html=True)

render_oraculo_sincronizado()
