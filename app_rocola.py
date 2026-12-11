import asyncio
import base64
import datetime
import html
import io
import random
import time
import uuid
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

st.set_page_config(page_title="NOVA • Asistente IA HUD Live", page_icon="🔮", layout="centered")

ENCABEZADOS_9 = [
    "id", "timestamp", "usuario_id", "usuario_nombre",
    "pregunta", "estado", "vip", "categoria", "respuesta_ia"
]
ENCABEZADOS_GIFTS = ["timestamp", "usuario_id", "usuario_nombre", "cantidad"]

PREGUNTAS_EJEMPLO = [
    ("CarlosTech", "¿Qué diferencia real hay entre pantalla AMOLED y OLED?"),
    ("Valeria_VE", "¿Cuál es el mejor teléfono calidad precio para juegos hoy?"),
    ("Andres99", "¿Cómo puedo mejorar la duración de la batería de mi celular?"),
    ("SofiaLive", "¿Qué consejo me das para crecer rápido en transmisiones en vivo?"),
    ("LuisGamer", "¿Es mejor 120Hz en pantalla o un procesador más potente?"),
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

    try:
        ws_gifts = sh.worksheet("RegalosIALive")
    except gspread.WorksheetNotFound:
        ws_gifts = sh.add_worksheet(title="RegalosIALive", rows="5000", cols="4")
        ws_gifts.append_row(ENCABEZADOS_GIFTS)

    return ws, ws_gifts

ws, ws_gifts = conectar_sheets()

if "respaldo_ia" not in st.session_state:
    st.session_state.respaldo_ia = []
if "respaldo_gifts" not in st.session_state:
    st.session_state.respaldo_gifts = []
if "ts_lectura_ia" not in st.session_state:
    st.session_state.ts_lectura_ia = 0.0
if "pausa_cuota_hasta" not in st.session_state:
    st.session_state.pausa_cuota_hasta = 0.0
if "pausa_gemini_hasta" not in st.session_state:
    st.session_state.pausa_gemini_hasta = 0.0
if "cache_respuestas_live" not in st.session_state:
    st.session_state.cache_respuestas_live = {}
if "ultimo_error_gemini" not in st.session_state:
    st.session_state.ultimo_error_gemini = ""
if "pregunta_actual_id" not in st.session_state:
    st.session_state.pregunta_actual_id = None
if "inicio_pregunta" not in st.session_state:
    st.session_state.inicio_pregunta = time.time()

def obtener_datos_seguros(forzar: bool = False) -> tuple[list[dict], list[dict]]:
    ahora = time.time()
    if ahora < st.session_state.pausa_cuota_hasta:
        return st.session_state.respaldo_ia, st.session_state.respaldo_gifts
    if not forzar and (ahora - st.session_state.ts_lectura_ia) < 6.0:
        return st.session_state.respaldo_ia, st.session_state.respaldo_gifts
    try:
        datos = ws.get_all_records()
        regalos = ws_gifts.get_all_records()
        st.session_state.respaldo_ia = datos
        st.session_state.respaldo_gifts = regalos
        st.session_state.ts_lectura_ia = ahora
        return datos, regalos
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = ahora + 20.0
        return st.session_state.respaldo_ia, st.session_state.respaldo_gifts

def inyectar_pregunta_prueba(texto_custom: str, es_vip: bool):
    datos_actuales, _ = obtener_datos_seguros(forzar=True)
    hay_mostrando = any(str(r.get("estado", "")).strip() == "mostrando" for r in datos_actuales)
    estado_dest = "en_cola" if hay_mostrando else "mostrando"

    usuario_demo, pregunta_demo = random.choice(PREGUNTAS_EJEMPLO)
    if texto_custom.strip():
        usuario_demo = "Gina_Test"
        pregunta_demo = texto_custom.strip()

    nuevo_id = f"tst_{str(uuid.uuid4())[:5]}"
    ts_str = time.strftime("%Y-%m-%d %H:%M:%S")
    fila = [
        nuevo_id,
        ts_str,
        usuario_demo.lower(),
        usuario_demo,
        pregunta_demo,
        estado_dest,
        "SI" if es_vip else "NO",
        "PREGUNTA",
        ""
    ]
    ws.append_row(fila, value_input_option="USER_ENTERED")

    if es_vip:
        ws_gifts.append_row([ts_str, usuario_demo.lower(), usuario_demo, 5], value_input_option="USER_ENTERED")

    if estado_dest == "mostrando":
        st.session_state.pregunta_actual_id = nuevo_id
        st.session_state.inicio_pregunta = time.time()

    st.session_state.ts_lectura_ia = 0.0

def obtener_claves_gemini() -> list[str]:
    claves = []
    nombres = (
        "GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3",
        "gemini_api_key", "gemini_api_key_2", "GOOGLE_API_KEY", "api_key"
    )
    for clave in nombres:
        if clave in st.secrets:
            val = str(st.secrets[clave]).strip().strip('"').strip("'")
            if val.startswith("AIza") and len(val) >= 35 and val not in claves:
                claves.append(val)
    if "gcp_service_account" in st.secrets:
        sub = st.secrets["gcp_service_account"]
        for clave in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "gemini_api_key"):
            if clave in sub:
                val = str(sub[clave]).strip().strip('"').strip("'")
                if val.startswith("AIza") and len(val) >= 35 and val not in claves:
                    claves.append(val)
    return claves

def generar_respaldo_local(usuario: str, pregunta: str, es_vip: bool, nombre_ia: str) -> str:
    txt = pregunta.lower().strip()
    if any(p in txt for p in ("hola", "saludo", "salúdame", "saludame", "buenas", "hey")):
        opciones = [
            f"Un saludo enorme para ti, @{usuario}. Bienvenido a la cabina de {nombre_ia}, qué bueno tenerte activo en el directo.",
            f"Hola @{usuario}, ya estás conectado en vivo con {nombre_ia}. Deja tu pregunta en el chat y la analizamos al instante."
        ]
    elif any(p in txt for p in ("quien eres", "qué eres", "que eres", "cómo funcionas", "como funcionas", "ia")):
        opciones = [
            f"Soy {nombre_ia}, tu asistente de inteligencia artificial en tiempo real. Leo el chat del directo y respondo tus preguntas con voz sintetizada.",
            f"@{usuario}, soy {nombre_ia}, una IA conectada en vivo a esta transmisión. Escribe cualquier duda o tema y te respondo al momento."
        ]
    elif "?" in pregunta or "¿" in pregunta:
        opciones = [
            f"Excelente pregunta, @{usuario}. En este momento hay mucha actividad en cabina, vuelve a enviarla en unos segundos para darte el análisis completo.",
            f"@{usuario}, tu consulta sobre '{pregunta[:45]}' está buenísima. Quédate en el Live porque seguimos respondiendo en tiempo real."
        ]
    else:
        opciones = [
            f"Excelente aporte, @{usuario}. Gracias por participar en el chat y mantener la energía arriba en este directo.",
            f"Te leo fuerte y claro en cabina, @{usuario}. Sigue comentando o deja una pregunta con signo de interrogación para analizarla en vivo."
        ]

    base = random.choice(opciones)
    if es_vip:
        base += " Muchas gracias por tu apoyo VIP en el directo, tienes prioridad máxima en cabina."
    return base

def generar_audio_voz(item_id: str, texto: str, voz_codigo: str, ritmo: str, tono: str) -> str:
    if EDGE_TTS_DISPONIBLE:
        archivo_tmp = f"/tmp/hud_ia_{item_id}.mp3"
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
    respuesta_guardada: str,
    es_vip: bool,
    nombre_ia: str,
    personalidad: str,
    voz_codigo: str,
    ritmo: str,
    tono: str,
    narrar_gratis: bool
) -> tuple[str, str]:
    clave_cache = f"{item_id}_{es_vip}_{voz_codigo}_{nombre_ia}"
    if clave_cache in st.session_state.cache_respuestas_live:
        return st.session_state.cache_respuestas_live[clave_cache]

    es_pregunta_chat = "?" in pregunta or "¿" in pregunta
    intro_voz = f"{usuario} pregunta: {pregunta}." if es_pregunta_chat else f"{usuario} comenta: {pregunta}."

    if respuesta_guardada and len(respuesta_guardada.strip()) > 8:
        resp_limpia = respuesta_guardada.strip()
        b64_voz = generar_audio_voz(item_id, f"{intro_voz} {resp_limpia}", voz_codigo, ritmo, tono) if (es_vip or narrar_gratis) else ""
        resultado = (resp_limpia, b64_voz)
        st.session_state.cache_respuestas_live[clave_cache] = resultado
        return resultado

    fecha_hoy = datetime.datetime.now().strftime("%Y-%m-%d")
    respuesta = ""
    uso_gemini = False
    claves_api = obtener_claves_gemini()
    ahora_ts = time.time()

    if GENAI_DISPONIBLE and claves_api and ahora_ts >= st.session_state.pausa_gemini_hasta:
        limite_palabras = "46 palabras" if es_vip else "32 palabras"
        nivel_vip = (
            "El usuario envió un regalo VIP: dale una respuesta brillante, completa y con un dato extra."
            if es_vip else
            "Responde directo al grano, natural y con personalidad."
        )
        tipo_msg = "pregunta" if es_pregunta_chat else "comenta"
        prompt = (
            f"Hoy es {fecha_hoy}. Eres '{nombre_ia}', una asistente virtual de IA en un directo de TikTok Live. "
            f"Personalidad: {personalidad}. "
            f"El espectador '{usuario}' {tipo_msg}: '{pregunta}'. "
            f"{nivel_vip} "
            f"Responde en español natural en máximo {limite_palabras}, listo para leerse en voz alta, "
            f"sin emojis, asteriscos ni viñetas."
        )

        hubo_429 = False
        for api_key in claves_api:
            try:
                client_ai = genai.Client(api_key=api_key)
                for modelo in ("gemini-2.5-flash-lite", "gemini-2.5-flash"):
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
                        msg_err = str(err_mod)
                        st.session_state.ultimo_error_gemini = msg_err
                        if "429" in msg_err or "RESOURCE_EXHAUSTED" in msg_err:
                            hubo_429 = True
                            break
                        if "API_KEY_INVALID" in msg_err or "400" in msg_err:
                            break
                if uso_gemini:
                    break
            except Exception as e:
                st.session_state.ultimo_error_gemini = str(e)

        if not uso_gemini and hubo_429:
            st.session_state.pausa_gemini_hasta = time.time() + 45.0
    else:
        if not GENAI_DISPONIBLE:
            st.session_state.ultimo_error_gemini = "Falta 'google-genai' en requirements.txt"
        elif not claves_api:
            st.session_state.ultimo_error_gemini = "Falta GEMINI_API_KEY válida en Secrets"

    if not respuesta:
        respuesta = generar_respaldo_local(usuario, pregunta, es_vip, nombre_ia)

    texto_locucion = f"{intro_voz} {respuesta}"
    b64_voz = ""
    if es_vip or narrar_gratis:
        b64_voz = generar_audio_voz(item_id, texto_locucion, voz_codigo, ritmo, tono)

    resultado = (respuesta, b64_voz)
    if uso_gemini:
        st.session_state.cache_respuestas_live[clave_cache] = resultado
    return resultado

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
    st.header("🔮 Cabina HUD NOVA IA")

    claves_detectadas = obtener_claves_gemini()
    seg_pausa_429 = int(max(0, st.session_state.pausa_gemini_hasta - time.time()))

    if seg_pausa_429 > 0:
        st.info(f"⏳ Pausa automática por cuota 429 ({seg_pausa_429}s). Respaldo local activo.")
        if st.button("🔄 Reactivar Gemini Ahora", use_container_width=True):
            st.session_state.pausa_gemini_hasta = 0.0
            st.session_state.ultimo_error_gemini = ""
            st.rerun()
    elif GENAI_DISPONIBLE and claves_detectadas and not st.session_state.ultimo_error_gemini:
        st.success(f"✅ Gemini IA conectado ({len(claves_detectadas)} clave{'s' if len(claves_detectadas) > 1 else ''})")
    else:
        st.warning(f"⚠️ Gemini IA: {st.session_state.ultimo_error_gemini or 'Revisar GEMINI_API_KEY en Secrets'}")

    st.subheader("🧪 Modo Prueba (Sin Live)")
    texto_prueba_custom = st.text_input(
        "Pregunta de prueba (opcional)",
        value="",
        placeholder="Vacío = pregunta aleatoria automática"
    )
    col_p1, col_p2 = st.columns(2)
    with col_p1:
        if st.button("💬 Probar Normal", use_container_width=True):
            inyectar_pregunta_prueba(texto_prueba_custom, es_vip=False)
            st.rerun()
    with col_p2:
        if st.button("👑 Probar VIP", use_container_width=True):
            inyectar_pregunta_prueba(texto_prueba_custom, es_vip=True)
            st.rerun()

    st.divider()
    nombre_ia = st.text_input("Nombre del Avatar IA", value="NOVA")
    marca_canal = st.text_input("Marca / Canal en cabecera", value="TUCELLDATA • @ginamelendez198")
    meta_regalos = st.number_input("Meta de Regalos del Live", min_value=10, max_value=10000, value=500, step=50)

    margen_arriba_vh = st.slider(
        "⬇️ Bajar cabina hacia el centro (%)",
        min_value=0,
        max_value=30,
        value=12
    )

    url_avatar_custom = st.text_input(
        "URL Imagen Avatar (Opcional)",
        value="",
        placeholder="Deja vacío para el Avatar Holográfico NOVA"
    )

    personalidades = {
        "🔮 NOVA Carismática y Cercana": "Cálida, ingeniosa, directa y con energía de presentadora en vivo",
        "⚡ Experta Tech & Analítica": "Precisa, inteligente, moderna y con datos claros sin rodeos",
        "🔥 Divertida y Espontánea": "Con chispa, humor ligero y respuestas ágiles para entretener el chat",
    }
    pers_sel = st.selectbox("Personalidad", list(personalidades.keys()))
    personalidad_activa = personalidades[pers_sel]

    narrar_todas = st.toggle("Narrar con voz todos los comentarios", value=True)
    voces_ia = {
        "👩 Voz Femenina NOVA (Salomé)": ("es-CO-SalomeNeural", "+8%", "+2Hz"),
        "✨ Voz Femenina Suave (Dalia)": ("es-MX-DaliaNeural", "+6%", "+2Hz"),
        "🎙️ Voz Masculina Estudio (Jorge)": ("es-MX-JorgeNeural", "+8%", "-2Hz"),
    }
    voz_sel = st.selectbox("Voz Sintetizada", list(voces_ia.keys()))
    voz_code, ritmo_voz, tono_voz = voces_ia[voz_sel]

    tiempo_normal = st.slider("Segundos por respuesta (Normal)", min_value=12, max_value=45, value=20)
    tiempo_vip = st.slider("Segundos por respuesta (VIP 👑)", min_value=18, max_value=65, value=32)

    st.divider()
    if st.button("⏭️ Siguiente Comentario Ahora", type="primary", use_container_width=True):
        d_act, _ = obtener_datos_seguros(forzar=True)
        avanzar_siguiente_pregunta(pd.DataFrame(d_act))
        st.rerun()

    if st.button("🗑️ Reiniciar Cola y Regalos", use_container_width=True):
        ws.clear()
        ws.append_row(ENCABEZADOS_9)
        ws_gifts.clear()
        ws_gifts.append_row(ENCABEZADOS_GIFTS)
        st.session_state.pregunta_actual_id = None
        st.session_state.respaldo_ia = []
        st.session_state.respaldo_gifts = []
        st.session_state.cache_respuestas_live = {}
        st.session_state.ts_lectura_ia = 0.0
        st.rerun()

st.markdown(f"""
<style>
.stApp {{
    background: radial-gradient(circle at 50% 35%, #160B28 0%, #07050F 65%, #030208 100%) !important;
    color: #FFFFFF;
}}
header[data-testid="stHeader"] {{
    background: transparent !important;
}}
.block-container {{
    max-width: 470px !important;
    padding-top: {margen_arriba_vh}vh !important;
    padding-bottom: 0.5rem !important;
    padding-left: 0.4rem !important;
    padding-right: 0.4rem !important;
    margin: 0 auto !important;
}}
</style>
""", unsafe_allow_html=True)

def construir_hud_completo(
    item_id: str,
    usuario: str,
    pregunta: str,
    respuesta: str,
    es_vip: bool,
    en_cola_lista: list[dict],
    top_regalos: list[tuple[str, int]],
    total_regalos: int,
    meta_regalos_val: int,
    nombre_ia_str: str,
    marca_str: str,
    b64_voz: str,
    texto_js: str,
    url_custom: str,
    restante_seg: int,
    duracion_seg: int
) -> str:
    tz_ve = datetime.timezone(datetime.timedelta(hours=-4))
    hora_actual = datetime.datetime.now(tz_ve).strftime("%H:%M")

    c_prim = "#F59E0B" if es_vip else "#D946EF"
    c_sec = "#FB7185" if es_vip else "#38BDF8"
    c_glow = "rgba(245, 158, 11, 0.38)" if es_vip else "rgba(217, 70, 239, 0.34)"
    estado_der = "👑 MODO VIP" if es_vip else ("RESPONDIENDO" if item_id != "reposo" else "EN ESPERA")

    if top_regalos:
        top_html = ""
        for u_reg, cant in top_regalos[:2]:
            u_safe = html.escape(str(u_reg)[:12])
            top_html += (
                f'<div class="gift-row">'
                f'<span class="gift-user">💎 @{u_safe}</span>'
                f'<span class="gift-count">{cant}</span>'
                f'</div>'
            )
    else:
        top_html = (
            '<div class="gift-row"><span class="gift-user">💎 @sé_el_1ro</span><span class="gift-count">0</span></div>'
            '<div class="gift-row"><span class="gift-user">💎 @en_apoyar</span><span class="gift-count">0</span></div>'
        )

    pct_meta = min(100, int((total_regalos / max(1, meta_regalos_val)) * 100))

    if en_cola_lista:
        pills_html = ""
        for idx, item in enumerate(en_cola_lista[:3], start=1):
            u_q = html.escape(str(item.get("usuario_nombre", "user"))[:12])
            vip_q = str(item.get("vip", "NO")).upper() == "SI"
            clase_p = "queue-pill vip-pill" if vip_q else "queue-pill"
            num_badge = "👑" if vip_q else str(idx)
            pills_html += f'<span class="{clase_p}"><span class="q-num">{num_badge}</span> @{u_q}</span>'
        if len(en_cola_lista) > 3:
            pills_html += f'<span class="queue-pill extra-pill">+{len(en_cola_lista) - 3}</span>'
    else:
        pills_html = '<span class="queue-pill"><span class="q-num">•</span> Escribe tu pregunta en el chat</span>'

    if url_custom.strip():
        avatar_visual = f'<img src="{html.escape(url_custom.strip())}" class="custom-avatar-pic" />'
    else:
        avatar_visual = f"""
        <svg viewBox="0 0 220 230" class="anime-holo-svg">
            <defs>
                <radialGradient id="holoBg" cx="50%" cy="45%" r="55%">
                    <stop offset="0%" stop-color="#3B0764" stop-opacity="0.75"/>
                    <stop offset="70%" stop-color="#1E1B4B" stop-opacity="0.35"/>
                    <stop offset="100%" stop-color="#090514" stop-opacity="0"/>
                </radialGradient>
                <linearGradient id="hairGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stop-color="#F0ABFC"/>
                    <stop offset="50%" stop-color="{c_prim}"/>
                    <stop offset="100%" stop-color="#4C1D95"/>
                </linearGradient>
                <linearGradient id="skinHolo" x1="0%" y1="0%" x2="0%" y2="100%">
                    <stop offset="0%" stop-color="#FCE7F3"/>
                    <stop offset="100%" stop-color="#DDD6FE"/>
                </linearGradient>
                <linearGradient id="suitGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                    <stop offset="0%" stop-color="#1E1B4B"/>
                    <stop offset="50%" stop-color="#581C87"/>
                    <stop offset="100%" stop-color="#1E1B4B"/>
                </linearGradient>
            </defs>

            <circle cx="110" cy="115" r="95" fill="url(#holoBg)"/>

            <path d="M52,95 C42,145 48,185 66,205 C80,185 82,155 82,135 L138,135 C138,155 140,185 154,205 C172,185 178,145 168,95 C165,50 142,26 110,26 C78,26 55,50 52,95 Z" fill="url(#hairGrad)" opacity="0.92"/>

            <path d="M68,218 C72,185 88,175 110,175 C132,175 148,185 152,218 Z" fill="url(#suitGrad)" stroke="{c_sec}" stroke-width="2"/>
            <path d="M92,177 L110,196 L128,177" fill="none" stroke="{c_prim}" stroke-width="2.5"/>
            <rect x="98" y="155" width="24" height="24" rx="8" fill="url(#skinHolo)"/>

            <path d="M74,84 C74,56 90,44 110,44 C130,44 146,56 146,84 C146,118 131,148 110,154 C89,148 74,118 74,84 Z" fill="url(#skinHolo)" stroke="{c_prim}" stroke-width="1.5"/>

            <rect x="64" y="84" width="10" height="30" rx="5" fill="#0F172A" stroke="{c_sec}" stroke-width="2"/>
            <rect x="146" y="84" width="10" height="30" rx="5" fill="#0F172A" stroke="{c_sec}" stroke-width="2"/>
            <circle cx="69" cy="99" r="3" fill="{c_prim}"/>
            <circle cx="151" cy="99" r="3" fill="{c_prim}"/>

            <g class="holo-eyes">
                <ellipse cx="93" cy="96" rx="8.5" ry="6.5" fill="#1E1B4B"/>
                <ellipse cx="127" cy="96" rx="8.5" ry="6.5" fill="#1E1B4B"/>
                <circle cx="93" cy="96" r="4.5" fill="{c_sec}"/>
                <circle cx="127" cy="96" r="4.5" fill="{c_sec}"/>
                <circle cx="95" cy="94" r="1.8" fill="#FFFFFF"/>
                <circle cx="129" cy="94" r="1.8" fill="#FFFFFF"/>
                <path d="M83,86 Q93,81 102,86" fill="none" stroke="#4C1D95" stroke-width="2.2" stroke-linecap="round"/>
                <path d="M118,86 Q127,81 137,86" fill="none" stroke="#4C1D95" stroke-width="2.2" stroke-linecap="round"/>
            </g>

            <ellipse cx="110" cy="128" rx="7" ry="2.2" fill="#BE185D" class="holo-mouth"/>

            <path d="M68,86 C70,48 92,34 110,34 C128,34 150,48 152,86 C144,68 134,58 124,78 C118,62 112,56 106,76 C98,58 86,64 68,86 Z" fill="url(#hairGrad)"/>

            <line x1="55" y1="75" x2="165" y2="75" stroke="{c_sec}" stroke-width="0.7" opacity="0.28"/>
            <line x1="55" y1="110" x2="165" y2="110" stroke="{c_sec}" stroke-width="0.7" opacity="0.28"/>
            <line x1="60" y1="145" x2="160" y2="145" stroke="{c_sec}" stroke-width="0.7" opacity="0.28"/>
        </svg>
        """

    user_safe = html.escape(usuario)
    preg_safe = html.escape(pregunta)
    resp_safe = html.escape(respuesta)
    nombre_ia_safe = html.escape(nombre_ia_str.upper())
    marca_safe = html.escape(marca_str)

    if item_id == "reposo":
        dialog_content = f"""
        <div class="dialog-header">
            <span class="dialog-title">● {nombre_ia_safe} EN ESPERA DE PREGUNTAS</span>
            <div class="eq-bars" id="eqBars">
                <span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span>
            </div>
        </div>
        <div class="dialog-answer" style="margin-top:8px;">
            Escribe cualquier pregunta o comentario en el chat del Live y {nombre_ia_safe} te responderá en vivo con voz IA.
        </div>
        """
    else:
        dialog_content = f"""
        <div class="dialog-header">
            <span class="dialog-title">{nombre_ia_safe} RESPONDE A @{user_safe}</span>
            <div class="eq-bars" id="eqBars">
                <span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span>
            </div>
        </div>
        <div class="dialog-question">“{preg_safe}”</div>
        <div class="dialog-answer">{resp_safe}</div>
        <div class="dialog-footer">
            <span>⏱️ Siguiente en {restante_seg}s</span>
            <button onclick="hablarHUD(true)" class="replay-btn">🔊 Repetir Voz</button>
        </div>
        """

    return f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
    background: transparent;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    color: #F8FAFC;
    overflow: hidden;
}}
.hud-wrapper {{
    width: 100%;
    max-width: 440px;
    margin: 0 auto;
    padding: 6px;
    display: flex;
    flex-direction: column;
    gap: 8px;
}}
.top-card {{
    background: rgba(14, 10, 28, 0.88);
    border: 1px solid rgba(217, 70, 239, 0.42);
    border-radius: 16px;
    padding: 10px 14px;
    box-shadow: 0 0 22px {c_glow};
    backdrop-filter: blur(8px);
}}
.top-pills {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
}}
.pill-live {{
    font-size: 0.68rem;
    font-weight: 800;
    letter-spacing: 1px;
    padding: 3px 10px;
    border-radius: 20px;
    background: rgba(217, 70, 239, 0.14);
    border: 1px solid rgba(217, 70, 239, 0.45);
    color: #F5D0FE;
    display: inline-flex;
    align-items: center;
    gap: 5px;
}}
.dot-pink {{
    width: 6px; height: 6px; border-radius: 50%;
    background: #F43F5E; box-shadow: 0 0 8px #F43F5E;
}}
.pill-status {{
    font-size: 0.68rem;
    font-weight: 800;
    letter-spacing: 1px;
    padding: 3px 10px;
    border-radius: 20px;
    background: rgba(56, 189, 248, 0.14);
    border: 1px solid {c_sec};
    color: {c_sec};
    display: inline-flex;
    align-items: center;
    gap: 5px;
}}
.dot-cyan {{
    width: 6px; height: 6px; border-radius: 50%;
    background: {c_sec}; box-shadow: 0 0 8px {c_sec};
}}
.main-headline {{
    font-size: 1.48rem;
    font-weight: 900;
    color: #FFFFFF;
    letter-spacing: -0.3px;
    line-height: 1.15;
}}
.sub-brand {{
    font-size: 0.72rem;
    color: #A5B4FC;
    margin-top: 4px;
    font-weight: 600;
}}
.center-tag-wrap {{
    display: flex;
    justify-content: center;
    margin-top: -2px;
    margin-bottom: -4px;
    z-index: 5;
}}
.center-tag {{
    background: rgba(15, 12, 34, 0.94);
    border: 1px solid {c_prim};
    color: #F5D0FE;
    font-size: 0.72rem;
    font-weight: 800;
    letter-spacing: 1.4px;
    padding: 3px 14px;
    border-radius: 20px;
    box-shadow: 0 0 14px {c_glow};
}}
.stage-arena {{
    position: relative;
    height: 245px;
    display: flex;
    align-items: center;
    justify-content: center;
}}
.hud-ring-outer {{
    position: absolute;
    width: 236px;
    height: 236px;
    border-radius: 50%;
    border: 2px dashed rgba(217, 70, 239, 0.55);
    animation: spinCW 22s linear infinite;
}}
.hud-ring-inner {{
    position: absolute;
    width: 198px;
    height: 198px;
    border-radius: 50%;
    border: 1.5px solid rgba(56, 189, 248, 0.45);
    border-left-color: transparent;
    border-right-color: transparent;
    animation: spinCCW 14s linear infinite;
}}
@keyframes spinCW {{ 100% {{ transform: rotate(360deg); }} }}
@keyframes spinCCW {{ 100% {{ transform: rotate(-360deg); }} }}

.avatar-holder {{
    position: relative;
    z-index: 3;
    width: 205px;
    height: 215px;
    display: flex;
    align-items: center;
    justify-content: center;
}}
.anime-holo-svg {{
    width: 205px;
    height: 215px;
    filter: drop-shadow(0 0 16px {c_glow});
}}
.custom-avatar-pic {{
    width: 174px;
    height: 174px;
    border-radius: 50%;
    object-fit: cover;
    border: 2.5px solid {c_prim};
    box-shadow: 0 0 24px {c_glow};
}}
.holo-eyes {{
    transform-origin: 110px 96px;
    animation: eyeBlink 4.2s infinite;
}}
@keyframes eyeBlink {{
    0%, 93%, 100% {{ transform: scaleY(1); }}
    96% {{ transform: scaleY(0.12); }}
}}
.speaking .holo-mouth {{
    transform-origin: 110px 128px;
    animation: mouthMove 0.22s ease-in-out infinite alternate;
}}
@keyframes mouthMove {{
    0% {{ transform: scaleY(0.7) scaleX(1.05); }}
    100% {{ transform: scaleY(2.8) scaleX(0.88); }}
}}
.side-panel {{
    position: absolute;
    top: 14px;
    width: 114px;
    background: rgba(14, 10, 28, 0.85);
    border: 1px solid rgba(217, 70, 239, 0.35);
    border-radius: 12px;
    padding: 7px 9px;
    z-index: 4;
    backdrop-filter: blur(6px);
}}
.left-panel {{ left: 0; }}
.right-panel {{ right: 0; }}
.panel-hdr {{
    font-size: 0.6rem;
    font-weight: 800;
    letter-spacing: 0.9px;
    color: #94A3B8;
    margin-bottom: 5px;
}}
.gift-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: rgba(30, 27, 75, 0.55);
    border-radius: 7px;
    padding: 3px 6px;
    margin-bottom: 4px;
    font-size: 0.68rem;
}}
.gift-user {{
    color: #E2E8F0;
    font-weight: 700;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 74px;
}}
.gift-count {{
    background: rgba(217, 70, 239, 0.25);
    color: #F5D0FE;
    font-weight: 900;
    padding: 1px 5px;
    border-radius: 6px;
    font-size: 0.65rem;
}}
.goal-val {{
    font-size: 0.88rem;
    font-weight: 900;
    color: #FFFFFF;
    margin-bottom: 5px;
}}
.goal-bar-bg {{
    width: 100%;
    height: 6px;
    background: #1E293B;
    border-radius: 6px;
    overflow: hidden;
}}
.goal-bar-fill {{
    height: 100%;
    width: {pct_meta}%;
    background: linear-gradient(90deg, {c_prim}, {c_sec});
    border-radius: 6px;
}}
.vert-txt {{
    position: absolute;
    bottom: 12px;
    font-size: 0.56rem;
    letter-spacing: 2px;
    color: rgba(165, 180, 252, 0.55);
    writing-mode: vertical-rl;
    text-orientation: mixed;
    font-weight: 700;
}}
.vert-left {{ left: 4px; transform: rotate(180deg); }}
.vert-right {{ right: 4px; }}
.queue-strip {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    flex-wrap: wrap;
    padding: 2px 0;
}}
.queue-label {{
    font-size: 0.65rem;
    font-weight: 900;
    letter-spacing: 1px;
    color: #94A3B8;
}}
.queue-pill {{
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid rgba(56, 189, 248, 0.35);
    color: #E2E8F0;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 20px;
    display: inline-flex;
    align-items: center;
    gap: 5px;
}}
.vip-pill {{
    border-color: #F59E0B;
    background: rgba(66, 32, 6, 0.85);
    color: #FDE68A;
}}
.q-num {{
    background: {c_prim};
    color: #000;
    font-weight: 900;
    font-size: 0.64rem;
    padding: 0 5px;
    border-radius: 10px;
}}
.extra-pill {{
    color: {c_sec};
    font-weight: 900;
}}
.dialog-card {{
    background: rgba(12, 10, 26, 0.92);
    border: 1.5px solid {c_prim};
    border-radius: 16px;
    padding: 12px 14px;
    box-shadow: 0 0 24px {c_glow};
}}
.dialog-header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
}}
.dialog-title {{
    font-size: 0.72rem;
    font-weight: 900;
    letter-spacing: 0.8px;
    color: {c_sec};
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}
.eq-bars {{
    display: flex;
    align-items: center;
    gap: 2.5px;
    height: 14px;
}}
.eq-bars span {{
    width: 2.5px;
    height: 5px;
    background: {c_sec};
    border-radius: 2px;
}}
.speaking .eq-bars span {{
    animation: eqWave 0.32s ease-in-out infinite alternate;
}}
.speaking .eq-bars span:nth-child(2n) {{ animation-delay: 0.1s; background: {c_prim}; }}
.speaking .eq-bars span:nth-child(3n) {{ animation-delay: 0.2s; }}
@keyframes eqWave {{
    0% {{ height: 4px; }}
    100% {{ height: 14px; }}
}}
.dialog-question {{
    font-size: 0.86rem;
    color: #CBD5E1;
    margin-top: 6px;
    font-style: italic;
}}
.dialog-answer {{
    font-size: 0.96rem;
    font-weight: 700;
    color: #FFFFFF;
    line-height: 1.42;
    margin-top: 6px;
}}
.dialog-footer {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-top: 9px;
    padding-top: 7px;
    border-top: 1px solid rgba(148, 163, 184, 0.18);
    font-size: 0.72rem;
    color: #94A3B8;
}}
.replay-btn {{
    background: linear-gradient(90deg, {c_prim}, {c_sec});
    border: none;
    color: #050505;
    font-weight: 900;
    font-size: 0.72rem;
    padding: 4px 11px;
    border-radius: 14px;
    cursor: pointer;
}}
</style>
</head>
<body>
<div class="hud-wrapper" id="hudRoot">
    <div class="top-card">
        <div class="top-pills">
            <span class="pill-live"><span class="dot-pink"></span> SOY UNA IA • EN VIVO</span>
            <span class="pill-status"><span class="dot-cyan"></span> {estado_der}</span>
        </div>
        <div class="main-headline">Pregúntame lo que quieras</div>
        <div class="sub-brand">🔮 {marca_safe} &nbsp;•&nbsp; {hora_actual}</div>
    </div>

    <div class="center-tag-wrap">
        <div class="center-tag">● {nombre_ia_safe} &nbsp;•&nbsp; ASISTENTE IA</div>
    </div>

    <div class="stage-arena">
        <div class="hud-ring-outer"></div>
        <div class="hud-ring-inner"></div>

        <div class="side-panel left-panel">
            <div class="panel-hdr">TOP REGALOS</div>
            {top_html}
        </div>

        <div class="side-panel right-panel">
            <div class="panel-hdr">META DE REGALOS</div>
            <div class="goal-val">{total_regalos} / {meta_regalos_val}</div>
            <div class="goal-bar-bg"><div class="goal-bar-fill"></div></div>
        </div>

        <span class="vert-txt vert-left">ASISTENTE VIRTUAL IA</span>
        <span class="vert-txt vert-right">VOZ GENERADA POR IA</span>

        <div class="avatar-holder">
            {avatar_visual}
        </div>
    </div>

    <div class="queue-strip">
        <span class="queue-label">EN FILA</span>
        {pills_html}
    </div>

    <div class="dialog-card">
        {dialog_content}
    </div>
</div>

<script>
var b64Voz = "{b64_voz}";
var textoIA = "{texto_js}";
var itemId = "{item_id}";
var audioObj = null;

function setHablando(activo) {{
    var root = document.getElementById("hudRoot");
    if (!root) return;
    if (activo) root.classList.add("speaking");
    else root.classList.remove("speaking");
}}

function hablarHUD(forzar) {{
    if (itemId === "reposo") return;
    var clave = "nova_hud_" + itemId;
    if (!forzar && sessionStorage.getItem(clave) === "1") return;
    if (b64Voz) {{
        if (audioObj) audioObj.pause();
        audioObj = new Audio("data:audio/mp3;base64," + b64Voz);
        audioObj.volume = 1.0;
        audioObj.onplay = function() {{
            sessionStorage.setItem(clave, "1");
            setHablando(true);
        }};
        audioObj.onended = function() {{ setHablando(false); }};
        audioObj.onerror = function() {{ setHablando(false); }};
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
        setHablando(true);
    }};
    u.onend = function() {{ setHablando(false); }};
    window.speechSynthesis.speak(u);
}}

hablarHUD(false);
</script>
</body>
</html>
"""

@st.fragment(run_every=8)
def render_cabina_hud():
    datos, regalos = obtener_datos_seguros(forzar=False)
    df = pd.DataFrame(datos)

    top_regalos = []
    total_regalos = 0
    if regalos:
        df_g = pd.DataFrame(regalos)
        if not df_g.empty and "usuario_nombre" in df_g.columns and "cantidad" in df_g.columns:
            df_g["cantidad"] = pd.to_numeric(df_g["cantidad"], errors="coerce").fillna(1).astype(int)
            total_regalos = int(df_g["cantidad"].sum())
            agrupado = df_g.groupby("usuario_nombre")["cantidad"].sum().sort_values(ascending=False)
            top_regalos = list(agrupado.items())

    if df.empty or "estado" not in df.columns:
        hud_reposo = construir_hud_completo(
            "reposo", "", "", "", False, [], top_regalos, total_regalos,
            meta_regalos, nombre_ia, marca_canal, "", "", url_avatar_custom, 0, tiempo_normal
        )
        components.html(hud_reposo, height=580)
        return

    df["estado"] = df["estado"].astype(str).str.strip()
    mostrando_df = df[df["estado"] == "mostrando"]
    en_cola_df = df[df["estado"] == "en_cola"].copy()

    if mostrando_df.empty and not en_cola_df.empty:
        avanzar_siguiente_pregunta(df)
        st.rerun()

    en_cola_lista = []
    if not en_cola_df.empty:
        en_cola_df["es_vip"] = en_cola_df["vip"].astype(str).str.upper() == "SI"
        en_cola_df = en_cola_df.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
        en_cola_lista = en_cola_df.to_dict("records")

    if not mostrando_df.empty:
        fila_idx = int(mostrando_df.index[0]) + 2
        actual = mostrando_df.iloc[0]
        item_id = str(actual["id"])

        if st.session_state.pregunta_actual_id != item_id:
            st.session_state.pregunta_actual_id = item_id
            st.session_state.inicio_pregunta = time.time()
            st.rerun()

        usuario = str(actual["usuario_nombre"])
        pregunta = str(actual["pregunta"])
        resp_previa = str(actual.get("respuesta_ia") or "")
        es_vip = str(actual.get("vip", "NO")).upper() == "SI"

        duracion_turno = tiempo_vip if es_vip else tiempo_normal
        transcurrido = int(time.time() - st.session_state.inicio_pregunta)

        if transcurrido >= duracion_turno:
            avanzar_siguiente_pregunta(df)
            st.rerun()

        respuesta_ia, b64_voz = responder_pregunta_en_vivo(
            item_id, fila_idx, usuario, pregunta, resp_previa, es_vip, nombre_ia,
            personalidad_activa, voz_code, ritmo_voz, tono_voz, narrar_todas
        )

        es_preg = "?" in pregunta or "¿" in pregunta
        intro_js = f"{usuario} pregunta: {pregunta}." if es_preg else f"{usuario} comenta: {pregunta}."
        texto_js = f"{intro_js} {respuesta_ia}".replace('"', "'").replace("\n", " ")
        restante = max(0, duracion_turno - transcurrido)

        hud_activo = construir_hud_completo(
            item_id, usuario, pregunta, respuesta_ia, es_vip, en_cola_lista,
            top_regalos, total_regalos, meta_regalos, nombre_ia, marca_canal,
            b64_voz, texto_js, url_avatar_custom, restante, duracion_turno
        )
        components.html(hud_activo, height=610)
    else:
        hud_reposo = construir_hud_completo(
            "reposo", "", "", "", False, en_cola_lista, top_regalos, total_regalos,
            meta_regalos, nombre_ia, marca_canal, "", "", url_avatar_custom, 0, tiempo_normal
        )
        components.html(hud_reposo, height=580)

render_cabina_hud()
