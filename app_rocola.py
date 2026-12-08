import asyncio
import base64
import io
import time
import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import gspread
import yt_dlp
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

st.set_page_config(page_title="Rocola DJ + Pitch Shift TikTok Live", page_icon="🎛️", layout="wide")

st.markdown("""
    <style>
    .stApp { background-color: #090C12; color: #FFFFFF; }
    .now-playing-card {
        background: linear-gradient(135deg, #1E1338 0%, #0F172A 100%);
        border: 2px solid #8B5CF6;
        border-radius: 16px;
        padding: 18px 22px;
        box-shadow: 0 0 25px rgba(139, 92, 246, 0.35);
    }
    .shield-badge {
        background: #065F46;
        color: #6EE7B7;
        border: 1px solid #10B981;
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: bold;
    }
    .vip-badge {
        background: linear-gradient(90deg, #FFD700, #FF8C00);
        color: #000000;
        font-weight: 900;
        padding: 4px 11px;
        border-radius: 14px;
        font-size: 0.85rem;
        margin-left: 6px;
    }
    .bonus-badge {
        background: linear-gradient(90deg, #EC4899, #8B5CF6);
        color: #FFFFFF;
        font-weight: 900;
        padding: 4px 12px;
        border-radius: 14px;
        font-size: 0.85rem;
        margin-left: 6px;
    }
    .queue-item {
        background-color: #161B26;
        border-left: 4px solid #3B82F6;
        padding: 10px 14px;
        border-radius: 8px;
        margin-bottom: 8px;
    }
    .queue-item-vip {
        background-color: #241D0D;
        border-left: 4px solid #FFD700;
        padding: 10px 14px;
        border-radius: 8px;
        margin-bottom: 8px;
    }
    .cmd-banner {
        background-color: #161B26;
        border: 1px solid #2E3748;
        padding: 10px 16px;
        border-radius: 12px;
        text-align: center;
        font-size: 1.02rem;
        margin-bottom: 14px;
    }
    </style>
""", unsafe_allow_html=True)

ENCABEZADOS_12 = [
    "id", "timestamp", "usuario_id", "usuario_nombre",
    "pedido", "youtube_id", "titulo_oficial", "duracion_seg",
    "estado", "vip", "skips", "extra_seg"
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
        ws = sh.worksheet("RocolaLive")
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title="RocolaLive", rows="5000", cols="12")
        ws.append_row(ENCABEZADOS_12)
    return ws

ws = conectar_sheets()

if "ultimo_respaldo_datos" not in st.session_state:
    st.session_state.ultimo_respaldo_datos = []
if "ultimo_ts_lectura" not in st.session_state:
    st.session_state.ultimo_ts_lectura = 0.0
if "pausa_cuota_hasta" not in st.session_state:
    st.session_state.pausa_cuota_hasta = 0.0

def obtener_datos_seguros(forzar: bool = False) -> list[dict]:
    """Lee Google Sheets máximo 1 vez cada 8s y conserva el último estado si hay error 429."""
    ahora = time.time()
    if ahora < st.session_state.pausa_cuota_hasta:
        return st.session_state.ultimo_respaldo_datos

    if not forzar and (ahora - st.session_state.ultimo_ts_lectura) < 8.0:
        return st.session_state.ultimo_respaldo_datos

    try:
        datos = ws.get_all_records()
        st.session_state.ultimo_respaldo_datos = datos
        st.session_state.ultimo_ts_lectura = ahora
        return datos
    except Exception as e:
        if "429" in str(e):
            # Si Google pide pausa, esperar 20 segundos sin bloquear la música actual
            st.session_state.pausa_cuota_hasta = ahora + 20.0
        return st.session_state.ultimo_respaldo_datos

def obtener_clave_gemini() -> str:
    for clave in ("GEMINI_API_KEY", "gemini_api_key", "GOOGLE_API_KEY"):
        if clave in st.secrets and str(st.secrets[clave]).strip():
            return str(st.secrets[clave]).strip()
    return ""

@st.cache_data(ttl=900, show_spinner=False)
def obtener_stream_audio_directo(youtube_id: str) -> str:
    url = f"https://www.youtube.com/watch?v={youtube_id}"
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info and "url" in info:
                return info["url"]
    except Exception:
        pass
    return ""

@st.cache_data(ttl=600, show_spinner=False)
def generar_narrador_base64(
    song_id: str,
    usuario: str,
    pedido: str,
    voz_codigo: str,
    ritmo: str,
    tono: str,
    usar_gemini: bool
) -> tuple[str, str]:
    guion = (
        f"¡Atención mi gente en el live! Esta va dedicada especialmente para {usuario}, "
        f"pidiendo {pedido}. ¡Súbele el volumen!"
    )

    api_key = obtener_clave_gemini()
    if usar_gemini and GENAI_DISPONIBLE and api_key:
        try:
            client_ai = genai.Client(api_key=api_key)
            prompt = (
                f"Escribe una presentación corta y explosiva de locutor DJ de radio (máximo 22 palabras) "
                f"dedicando la canción '{pedido}' al espectador '{usuario}' en un TikTok Live. "
                f"Sin emojis ni hashtags."
            )
            resp = client_ai.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
            )
            if resp and resp.text:
                limpio = resp.text.strip().replace("*", "").replace("#", "")
                if 10 < len(limpio) < 220:
                    guion = limpio
        except Exception:
            pass

    if EDGE_TTS_DISPONIBLE:
        archivo_tmp = f"/tmp/narrador_{song_id}.mp3"
        async def _sintetizar():
            comm = edge_tts.Communicate(text=guion, voice=voz_codigo, rate=ritmo, pitch=tono)
            await comm.save(archivo_tmp)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_sintetizar())
            with open(archivo_tmp, "rb") as f:
                data = f.read()
            if len(data) > 500:
                return base64.b64encode(data).decode("utf-8"), guion
        except Exception:
            pass
        finally:
            loop.close()

    if GTTS_DISPONIBLE:
        try:
            buf = io.BytesIO()
            tts = gTTS(text=guion, lang="es", slow=False)
            tts.write_to_fp(buf)
            data_gtts = buf.getvalue()
            if len(data_gtts) > 500:
                return base64.b64encode(data_gtts).decode("utf-8"), guion
        except Exception:
            pass

    return "", guion

if "cancion_actual_id" not in st.session_state:
    st.session_state.cancion_actual_id = None
if "inicio_reproduccion" not in st.session_state:
    st.session_state.inicio_reproduccion = time.time()

def avanzar_siguiente_cancion(df: pd.DataFrame, motivo="reproducida"):
    if df.empty:
        return
    try:
        # Calcular fila exacta en Google Sheets (+2 por encabezado y base 0) sin hacer ws.find() extra
        sonando = df[df["estado"] == "sonando"]
        for idx in sonando.index:
            ws.update_cell(int(idx) + 2, 9, motivo)

        en_cola = df[df["estado"] == "en_cola"].copy()
        if not en_cola.empty:
            en_cola["es_vip"] = en_cola["vip"].astype(str).str.upper() == "SI"
            en_cola = en_cola.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
            siguiente_idx = en_cola.index[0]
            siguiente = en_cola.iloc[0]
            ws.update_cell(int(siguiente_idx) + 2, 9, "sonando")
            st.session_state.cancion_actual_id = str(siguiente["id"])
            st.session_state.inicio_reproduccion = time.time()

        st.session_state.ultimo_ts_lectura = 0.0
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = time.time() + 20.0

# ---------------- PANEL LATERAL DEL DJ ----------------
with st.sidebar:
    st.header("🎛️ Narrador DJ & Voz Canción")

    activar_narrador = st.toggle("Activar Narrador DJ al inicio", value=True)
    tiene_gemini = bool(obtener_clave_gemini()) and GENAI_DISPONIBLE
    usar_gemini_frases = st.toggle(
        "Frases creativas de DJ con Gemini",
        value=tiene_gemini,
        disabled=not tiene_gemini
    )

    voces_narrador = {
        "🔥 DJ Urbano Caribeño": ("es-DO-EmilioNeural", "+16%", "-3Hz"),
        "🤠 Locutor Vallenato / Colombiano": ("es-CO-GonzaloNeural", "+12%", "-2Hz"),
        "💃 Animadora Latina": ("es-CO-SalomeNeural", "+14%", "+4Hz"),
        "🎙️ Voz Grave Radio": ("es-MX-JorgeNeural", "+10%", "-10Hz"),
    }
    estilo_narrador = st.selectbox("Voz del Narrador DJ", list(voces_narrador.keys()))
    voz_code, ritmo_voz, tono_voz = voces_narrador[estilo_narrador]

    st.divider()
    modos_voz_cancion = {
        "🐻 Cantante Grave / Slowed (0.88x)": 0.88,
        "🎙️ Cantante Grave Suave (0.93x)": 0.93,
        "🐿️ Cantante Agudo / Nightcore (1.14x)": 1.14,
        "⚡ Cantante Agudo Suave (1.08x)": 1.08,
        "🎵 Tono Original (1.00x)": 1.00,
    }
    modo_cancion = st.selectbox("Efecto en la voz de la canción", list(modos_voz_cancion.keys()), index=0)
    factor_pitch = modos_voz_cancion[modo_cancion]

    tema_visual = st.selectbox(
        "Animación de Pantalla",
        ["💿 Vinilo Neón + Ecualizador", "🌊 Onda Espectral Cyber", "🔥 Cabina DJ Fuego"]
    )
    max_segundos_preview = st.slider("Segundos base por canción", min_value=20, max_value=75, value=35)
    bono_regalo_seg = st.number_input("Segundos extra por regalo", min_value=5, max_value=60, value=15, step=5)

    st.divider()
    skips_necesarios = st.number_input("Votos !skip para saltar", min_value=1, max_value=50, value=3)

    if st.button("⏭️ Siguiente Pista Ahora", type="primary", use_container_width=True):
        avanzar_siguiente_cancion(pd.DataFrame(obtener_datos_seguros(forzar=True)), motivo="saltada_dj")
        st.rerun()

    if st.button("🗑️ Limpiar Cola", use_container_width=True):
        ws.clear()
        ws.append_row(ENCABEZADOS_12)
        st.session_state.cancion_actual_id = None
        st.session_state.ultimo_respaldo_datos = []
        st.session_state.ultimo_ts_lectura = 0.0
        st.rerun()

st.markdown(f"""
<div class="cmd-banner">
    🎧 <b>Rocola DJ en Vivo:</b> <code>!pedir nombre y artista</code> &nbsp;|&nbsp;
    ⏭️ <b>Saltar:</b> <code>!skip</code> &nbsp;|&nbsp;
    🎁 <b>Envía regalo:</b> <b>+{bono_regalo_seg}s extra</b> en vivo o <b>Puesto #1 VIP</b> en cola
</div>
""", unsafe_allow_html=True)

datos_base = obtener_datos_seguros(forzar=False)
df_base = pd.DataFrame(datos_base)
song_id_activo = None
yt_id_activo = ""
stream_url_activo = ""
pedida_por_activa = ""
b64_narrador_activo = ""
guion_narrador_activo = ""

if not df_base.empty and "estado" in df_base.columns:
    df_base["estado"] = df_base["estado"].astype(str).str.strip()
    sonando_base = df_base[df_base["estado"] == "sonando"]
    if not sonando_base.empty:
        fila_act = sonando_base.iloc[0]
        song_id_activo = str(fila_act["id"])
        yt_id_activo = str(fila_act["youtube_id"]).strip()
        pedida_por_activa = str(fila_act["usuario_nombre"])
        stream_url_activo = obtener_stream_audio_directo(yt_id_activo)
        if activar_narrador:
            b64_narrador_activo, guion_narrador_activo = generar_narrador_base64(
                song_id_activo,
                pedida_por_activa,
                str(fila_act["pedido"]),
                voz_code,
                ritmo_voz,
                tono_voz,
                usar_gemini_frases
            )

if "Fuego" in tema_visual:
    c1, c2, c3 = "#FF2A54", "#FF8C00", "#FFD700"
elif "Cyber" in tema_visual:
    c1, c2, c3 = "#00F5D4", "#00BBF9", "#9B5DE5"
else:
    c1, c2, c3 = "#8B5CF6", "#EC4899", "#38BDF8"

col_player, col_queue = st.columns([6, 4], gap="large")

with col_player:
    if song_id_activo:
        guion_js = guion_narrador_activo.replace('"', "'").replace("\n", " ")
        usar_narrador_js = "true" if activar_narrador else "false"

        escenario_completo_html = f"""
        <div class="dj-stage">
            <div class="vinyl-wrapper">
                <div class="vinyl-disc">
                    <div class="vinyl-grooves"></div>
                    <div class="vinyl-label">
                        <span>{factor_pitch}x</span>
                    </div>
                </div>
            </div>

            <div class="stage-info">
                <div class="dedicatoria-tag">DEDICADA EN VIVO PARA</div>
                <div class="user-highlight">@{pedida_por_activa}</div>
                <div class="eq-bars">
                    <span style="animation-delay: 0.05s;"></span>
                    <span style="animation-delay: 0.20s;"></span>
                    <span style="animation-delay: 0.35s;"></span>
                    <span style="animation-delay: 0.10s;"></span>
                    <span style="animation-delay: 0.45s;"></span>
                    <span style="animation-delay: 0.15s;"></span>
                    <span style="animation-delay: 0.30s;"></span>
                    <span style="animation-delay: 0.50s;"></span>
                    <span style="animation-delay: 0.12s;"></span>
                    <span style="animation-delay: 0.38s;"></span>
                    <span style="animation-delay: 0.22s;"></span>
                    <span style="animation-delay: 0.08s;"></span>
                </div>
                <div style="margin-top: 12px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                    <button onclick="activarTodoManual()" style="background: linear-gradient(90deg, {c1}, {c2}); border: none; color: #FFF; font-weight: bold; padding: 6px 14px; border-radius: 8px; cursor: pointer; font-size: 0.82rem;">
                        🔊 Iniciar / Repetir DJ + Música
                    </button>
                    <span id="estado-motor" style="color: #94A3B8; font-size: 0.78rem;">Listo</span>
                </div>
            </div>
        </div>

        <audio id="pitch-audio" preload="auto" crossorigin="anonymous"></audio>

        <div style="width: 1px; height: 1px; opacity: 0.01; overflow: hidden; position: absolute; pointer-events: none;">
            <div id="ytplayer"></div>
        </div>

        <style>
            .dj-stage {{
                background: radial-gradient(circle at top left, #1E1B4B 0%, #0F172A 60%, #090C12 100%);
                border: 2px solid {c1};
                border-radius: 18px;
                padding: 20px 22px;
                display: flex;
                align-items: center;
                gap: 22px;
                box-shadow: 0 0 30px rgba(139, 92, 246, 0.25), inset 0 0 25px rgba(0,0,0,0.6);
                position: relative;
                overflow: hidden;
            }}
            .vinyl-wrapper {{ flex-shrink: 0; }}
            .vinyl-disc {{
                width: 124px;
                height: 124px;
                border-radius: 50%;
                background: conic-gradient(from 0deg, #111 0%, #27272A 25%, #111 50%, #27272A 75%, #111 100%);
                border: 4px solid {c2};
                box-shadow: 0 0 22px {c1};
                display: flex;
                align-items: center;
                justify-content: center;
                animation: spinVinyl 4s linear infinite;
            }}
            .vinyl-grooves {{
                width: 88px;
                height: 88px;
                border-radius: 50%;
                border: 1px dashed rgba(255,255,255,0.2);
                display: flex;
                align-items: center;
                justify-content: center;
            }}
            .vinyl-label {{
                width: 44px;
                height: 44px;
                border-radius: 50%;
                background: linear-gradient(135deg, {c1}, {c2});
                display: flex;
                align-items: center;
                justify-content: center;
                color: #FFF;
                font-family: sans-serif;
                font-weight: 900;
                font-size: 0.72rem;
                border: 3px solid #090C12;
            }}
            @keyframes spinVinyl {{
                0% {{ transform: rotate(0deg); }}
                100% {{ transform: rotate(360deg); }}
            }}
            .stage-info {{ flex-grow: 1; font-family: sans-serif; }}
            .dedicatoria-tag {{
                color: {c3};
                font-size: 0.76rem;
                font-weight: 800;
                letter-spacing: 1.8px;
                margin-bottom: 3px;
            }}
            .user-highlight {{
                color: #FFFFFF;
                font-size: 1.6rem;
                font-weight: 900;
                text-shadow: 0 0 14px {c1};
                margin-bottom: 10px;
            }}
            .eq-bars {{
                display: flex;
                align-items: flex-end;
                gap: 6px;
                height: 38px;
            }}
            .eq-bars span {{
                width: 9px;
                height: 12px;
                border-radius: 5px;
                background: linear-gradient(180deg, {c3} 0%, {c2} 50%, {c1} 100%);
                animation: bounceEq 0.55s ease-in-out infinite alternate;
            }}
            @keyframes bounceEq {{
                0% {{ height: 10px; opacity: 0.6; }}
                100% {{ height: 36px; opacity: 1; }}
            }}
        </style>

        <script>
            var streamUrl = "{stream_url_activo}";
            var pitchRate = {factor_pitch};
            var b64Narrador = "{b64_narrador_activo}";
            var guionNarrador = "{guion_js}";
            var activarNarrador = {usar_narrador_js};
            var songId = "{song_id_activo}";

            var audioEl = document.getElementById("pitch-audio");
            var statusEl = document.getElementById("estado-motor");
            var ytPlayer = null;
            var usandoYoutubeFallback = false;
            var narradorObj = null;

            function ajustarVolumenMusica(vol) {{
                if (!usandoYoutubeFallback && audioEl) {{
                    audioEl.volume = vol;
                }} else if (ytPlayer && ytPlayer.setVolume) {{
                    ytPlayer.setVolume(Math.round(vol * 100));
                }}
            }}

            function lanzarNarrador(forzar) {{
                if (!activarNarrador) return;
                var clave = "dj_hablo_" + songId;
                if (!forzar && sessionStorage.getItem(clave) === "1") return;

                if (b64Narrador) {{
                    if (narradorObj) narradorObj.pause();
                    narradorObj = new Audio("data:audio/mp3;base64," + b64Narrador);
                    narradorObj.volume = 1.0;

                    narradorObj.onplay = function() {{
                        sessionStorage.setItem(clave, "1");
                        ajustarVolumenMusica(0.20);
                        statusEl.innerText = "🎙️ Narrador DJ en vivo...";
                    }};
                    narradorObj.onended = function() {{
                        ajustarVolumenMusica(0.90);
                        statusEl.innerText = "🎛️ Canción con voz modificada (" + pitchRate + "x)";
                    }};
                    narradorObj.play().catch(function() {{
                        hablarSintesisNavegador(clave);
                    }});
                }} else {{
                    hablarSintesisNavegador(clave);
                }}
            }}

            function hablarSintesisNavegador(clave) {{
                if (!('speechSynthesis' in window) || !guionNarrador) return;
                window.speechSynthesis.cancel();
                var utter = new SpeechSynthesisUtterance(guionNarrador);
                utter.lang = 'es-ES';
                utter.rate = 1.15;
                utter.onstart = function() {{
                    sessionStorage.setItem(clave, "1");
                    ajustarVolumenMusica(0.20);
                    statusEl.innerText = "🎙️ Narrador DJ en vivo...";
                }};
                utter.onend = function() {{
                    ajustarVolumenMusica(0.90);
                    statusEl.innerText = "🎛️ Canción con voz modificada (" + pitchRate + "x)";
                }};
                window.speechSynthesis.speak(utter);
            }}

            function aplicarPitchReal(el, rate) {{
                if ('preservesPitch' in el) el.preservesPitch = false;
                if ('mozPreservesPitch' in el) el.mozPreservesPitch = false;
                if ('webkitPreservesPitch' in el) el.webkitPreservesPitch = false;
                el.playbackRate = rate;
            }}

            function iniciarYoutubeFallback() {{
                if (usandoYoutubeFallback) return;
                usandoYoutubeFallback = true;
                var tag = document.createElement('script');
                tag.src = "https://www.youtube.com/iframe_api";
                var firstScriptTag = document.getElementsByTagName('script')[0];
                firstScriptTag.parentNode.insertBefore(tag, firstScriptTag);
            }}

            window.onYouTubeIframeAPIReady = function() {{
                ytPlayer = new YT.Player('ytplayer', {{
                    height: '10',
                    width: '10',
                    videoId: '{yt_id_activo}',
                    playerVars: {{ 'autoplay': 1, 'controls': 0, 'rel': 0 }},
                    events: {{
                        'onReady': function(event) {{
                            event.target.setVolume(activarNarrador ? 20 : 90);
                            event.target.setPlaybackRate(pitchRate);
                            event.target.playVideo();
                            lanzarNarrador(false);
                        }}
                    }}
                }});
            }};

            function activarTodoManual() {{
                if (!usandoYoutubeFallback && streamUrl) {{
                    aplicarPitchReal(audioEl, pitchRate);
                    audioEl.play().then(function() {{
                        lanzarNarrador(true);
                    }}).catch(function() {{
                        iniciarYoutubeFallback();
                        lanzarNarrador(true);
                    }});
                }} else {{
                    if (ytPlayer && ytPlayer.playVideo) ytPlayer.playVideo();
                    lanzarNarrador(true);
                }}
            }}

            if (streamUrl) {{
                audioEl.src = streamUrl;
                aplicarPitchReal(audioEl, pitchRate);
                audioEl.volume = activarNarrador ? 0.20 : 0.90;
                audioEl.onerror = function() {{
                    iniciarYoutubeFallback();
                }};
                audioEl.play().then(function() {{
                    statusEl.innerText = "🎛️ Canción activa (" + pitchRate + "x)";
                    lanzarNarrador(false);
                }}).catch(function() {{
                    statusEl.innerText = "Pulsa el botón para iniciar DJ + Música";
                }});
            }} else {{
                iniciarYoutubeFallback();
            }}
        </script>
        """
        components.html(escenario_completo_html, height=215)

# Refresco cada 8 segundos (máximo ~7 lecturas por minuto, muy por debajo del límite de 60)
@st.fragment(run_every=8)
def render_panel_sincronizado():
    datos = obtener_datos_seguros(forzar=False)
    df = pd.DataFrame(datos)

    with col_player:
        if df.empty or "estado" not in df.columns:
            st.info("🎧 Rocola DJ lista. ¡Escribe **!pedir [canción]** en el chat de TikTok!")
        else:
            df["estado"] = df["estado"].astype(str).str.strip()
            sonando_df = df[df["estado"] == "sonando"]
            en_cola_df = df[df["estado"] == "en_cola"].copy()

            if sonando_df.empty and not en_cola_df.empty:
                avanzar_siguiente_cancion(df, motivo="reproducida")
                st.rerun()

            if not sonando_df.empty:
                actual = sonando_df.iloc[0]
                song_id = str(actual["id"])

                if st.session_state.cancion_actual_id != song_id:
                    st.session_state.cancion_actual_id = song_id
                    st.session_state.inicio_reproduccion = time.time()
                    st.rerun()

                titulo = str(actual["titulo_oficial"])
                pedida_por = str(actual["usuario_nombre"])
                es_vip = str(actual.get("vip", "NO")).upper() == "SI"
                skips_actuales = int(actual.get("skips") or 0)
                duracion_video = int(actual.get("duracion_seg") or 180)
                extra_seg = int(actual.get("extra_seg") or 0)

                tiempo_total_permitido = min(duracion_video, max_segundos_preview + extra_seg)
                transcurrido = int(time.time() - st.session_state.inicio_reproduccion)

                if skips_actuales >= skips_necesarios:
                    avanzar_siguiente_cancion(df, motivo="saltada_chat")
                    st.rerun()
                elif transcurrido >= tiempo_total_permitido:
                    avanzar_siguiente_cancion(df, motivo="preview_completado")
                    st.rerun()

                badge_vip = '<span class="vip-badge">👑 VIP</span>' if es_vip else ""
                badge_bonus = f'<span class="bonus-badge">🎁 +{extra_seg}s EXTRA</span>' if extra_seg > 0 else ""

                st.markdown(f"""
                <div class="now-playing-card">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                        <span class="shield-badge">🎛️ NARRADOR DJ + VOZ {factor_pitch}x</span>
                        <div>{badge_vip}{badge_bonus}</div>
                    </div>
                    <h2 style="margin: 10px 0 4px 0; font-size: 1.5rem;">{titulo}</h2>
                    <p style="margin: 0; color: #CBD5E1; font-size: 1.02rem;">
                        Pedida por: <b style="color: #38BDF8;">@{pedida_por}</b> &nbsp;•&nbsp;
                        <code>!skip</code>: <b>{skips_actuales}/{skips_necesarios}</b>
                    </p>
                </div>
                """, unsafe_allow_html=True)

                restante_preview = max(0, tiempo_total_permitido - transcurrido)
                progreso = min(1.0, max(0.0, transcurrido / max(1, tiempo_total_permitido)))
                texto_extra = f" (incluye +{extra_seg}s de regalo)" if extra_seg > 0 else ""
                st.progress(progreso, text=f"⏱️ Cambio automático en {restante_preview}s{texto_extra}")
            else:
                st.info("⏳ Esperando pedidos en el chat...")

    with col_queue:
        if df.empty or "estado" not in df.columns:
            st.subheader("📋 Próximas en Cola (0)")
            st.caption("Cola vacía. ¡Escribe `!pedir` en el chat!")
        else:
            en_cola_df = df[df["estado"].astype(str).str.strip() == "en_cola"].copy()
            st.subheader(f"📋 Próximas en Cola ({len(en_cola_df)})")
            if en_cola_df.empty:
                st.caption("Cola vacía. ¡Escribe `!pedir` en el chat!")
            else:
                en_cola_df["es_vip"] = en_cola_df["vip"].astype(str).str.upper() == "SI"
                en_cola_df = en_cola_df.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
                for idx, (_, item) in enumerate(en_cola_df.head(8).iterrows(), start=1):
                    es_vip_item = item["es_vip"]
                    clase_css = "queue-item-vip" if es_vip_item else "queue-item"
                    etiqueta = "👑 #1 VIP • " if es_vip_item else f"#{idx} • "
                    st.markdown(f"""
                    <div class="{clase_css}">
                        <div style="font-weight: bold; font-size: 1rem;">{etiqueta}{item['titulo_oficial']}</div>
                        <div style="font-size: 0.88rem; color: #94A3B8; margin-top: 3px;">
                            👤 @{item['usuario_nombre']}
                        </div>
                    </div>
                    """, unsafe_allow_html=True)

render_panel_sincronizado()
