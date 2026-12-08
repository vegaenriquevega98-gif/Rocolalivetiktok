import asyncio
import base64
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

st.set_page_config(page_title="Rocola Karaoke IA TikTok Live", page_icon="🎤", layout="wide")

st.markdown("""
    <style>
    .stApp { background-color: #0B0E14; color: #FFFFFF; }
    .now-playing-card {
        background: linear-gradient(135deg, #1E1338 0%, #0F172A 100%);
        border: 2px solid #8B5CF6;
        border-radius: 16px;
        padding: 20px;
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
        box-shadow: 0 0 12px rgba(236, 72, 153, 0.6);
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
        st.error("Falta configurar [gcp_service_account] en los Secrets de Streamlit Cloud.")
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

@st.cache_data(ttl=600)
def generar_audio_voz_ia(song_id: str, usuario: str, pedido: str, voz_codigo: str, ritmo: str, tono: str) -> str:
    if not EDGE_TTS_DISPONIBLE:
        return ""
    guion = (
        f"¡Atención mi gente en el live! Esta pista va dedicada especialmente para {usuario}. "
        f"Sonando ahora al ritmo de {pedido}. ¡Súbele el volumen y deja tu like en pantalla!"
    )
    archivo_tmp = f"/tmp/voz_{song_id}.mp3"

    async def _sintetizar():
        comm = edge_tts.Communicate(text=guion, voice=voz_codigo, rate=ritmo, pitch=tono)
        await comm.save(archivo_tmp)

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_sintetizar())
    finally:
        loop.close()

    with open(archivo_tmp, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")

if "cancion_actual_id" not in st.session_state:
    st.session_state.cancion_actual_id = None
if "inicio_reproduccion" not in st.session_state:
    st.session_state.inicio_reproduccion = time.time()

def avanzar_siguiente_cancion(df: pd.DataFrame, motivo="reproducida"):
    if df.empty:
        return
    sonando = df[df["estado"] == "sonando"]
    for _, row in sonando.iterrows():
        celda = ws.find(str(row["id"]), in_column=1)
        if celda:
            ws.update_cell(celda.row, 9, motivo)

    en_cola = df[df["estado"] == "en_cola"].copy()
    if not en_cola.empty:
        en_cola["es_vip"] = en_cola["vip"].astype(str).str.upper() == "SI"
        en_cola = en_cola.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
        siguiente = en_cola.iloc[0]
        celda_sig = ws.find(str(siguiente["id"]), in_column=1)
        if celda_sig:
            ws.update_cell(celda_sig.row, 9, "sonando")
            st.session_state.cancion_actual_id = str(siguiente["id"])
            st.session_state.inicio_reproduccion = time.time()

# ---------------- PANEL LATERAL DEL DJ ----------------
with st.sidebar:
    st.header("🎤 Voz IA & Escudo Copyright")
    if not EDGE_TTS_DISPONIBLE:
        st.warning("edge-tts no instalado aún en requirements.txt. La pista sonará sin voz IA.")

    activar_voz_ia = st.toggle(
        "Activar Voz IA Rítmica encima de pista",
        value=EDGE_TTS_DISPONIBLE,
        disabled=not EDGE_TTS_DISPONIBLE
    )
    voces_disponibles = {
        "🔥 DJ Urbano Caribeño (Masculina)": ("es-DO-EmilioNeural", "+18%", "-4Hz"),
        "🤠 Vallenato / Colombiano (Masculina)": ("es-CO-GonzaloNeural", "+12%", "-2Hz"),
        "💃 Animadora Latina (Femenina)": ("es-CO-SalomeNeural", "+15%", "+4Hz"),
        "🎙️ Locutor Grave Profundo": ("es-MX-JorgeNeural", "+10%", "-12Hz"),
    }
    estilo_voz = st.selectbox("Estilo de Voz IA", list(voces_disponibles.keys()))
    voz_code, ritmo_voz, tono_voz = voces_disponibles[estilo_voz]

    mostrar_karaoke = st.toggle("Mostrar pantalla Karaoke (Letra)", value=True)
    max_segundos_preview = st.slider("Segundos base por canción", min_value=15, max_value=60, value=25)
    bono_regalo_seg = st.number_input("Segundos extra por regalo", min_value=5, max_value=60, value=15, step=5)
    velocidad_pista = st.select_slider("Velocidad de pista", options=[1.0, 1.04, 1.06, 1.08], value=1.05)

    st.divider()
    skips_necesarios = st.number_input("Votos !skip para saltar", min_value=1, max_value=50, value=3)

    if st.button("⏭️ Siguiente Pista Ahora", type="primary", use_container_width=True):
        avanzar_siguiente_cancion(pd.DataFrame(ws.get_all_records()), motivo="saltada_dj")
        st.rerun()

    if st.button("🗑️ Limpiar Cola", use_container_width=True):
        ws.clear()
        ws.append_row(ENCABEZADOS_12)
        st.session_state.cancion_actual_id = None
        st.rerun()

st.markdown(f"""
<div class="cmd-banner">
    🎤 <b>Rocola Karaoke IA:</b> <code>!pedir nombre y artista</code> &nbsp;|&nbsp;
    ⏭️ <b>Saltar:</b> <code>!skip</code> &nbsp;|&nbsp;
    🎁 <b>Envía regalo:</b> <b>+{bono_regalo_seg}s extra</b> en vivo o <b>Puesto #1 VIP</b> en cola
</div>
""", unsafe_allow_html=True)

@st.fragment(run_every=2)
def render_rocola():
    try:
        datos = ws.get_all_records()
    except Exception as e:
        st.warning(f"Sincronizando... ({e})")
        return

    df = pd.DataFrame(datos)
    if df.empty or "estado" not in df.columns:
        st.info("🎧 Rocola Karaoke IA lista. ¡Escribe **!pedir [canción]** en el chat de TikTok!")
        return

    df["estado"] = df["estado"].astype(str).str.strip()
    sonando_df = df[df["estado"] == "sonando"]
    en_cola_df = df[df["estado"] == "en_cola"].copy()

    if sonando_df.empty and not en_cola_df.empty:
        avanzar_siguiente_cancion(df, motivo="reproducida")
        st.rerun()

    col_player, col_queue = st.columns([6, 4], gap="large")

    with col_player:
        if not sonando_df.empty:
            actual = sonando_df.iloc[0]
            song_id = str(actual["id"])
            yt_id = str(actual["youtube_id"]).strip()
            titulo = str(actual["titulo_oficial"])
            pedido_raw = str(actual["pedido"])
            pedida_por = str(actual["usuario_nombre"])
            es_vip = str(actual.get("vip", "NO")).upper() == "SI"
            skips_actuales = int(actual.get("skips") or 0)
            duracion_video = int(actual.get("duracion_seg") or 180)
            extra_seg = int(actual.get("extra_seg") or 0)

            if st.session_state.cancion_actual_id != song_id:
                st.session_state.cancion_actual_id = song_id
                st.session_state.inicio_reproduccion = time.time()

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
            etiqueta_voz = "+ VOZ IA" if (activar_voz_ia and EDGE_TTS_DISPONIBLE) else ""

            st.markdown(f"""
            <div class="now-playing-card">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                    <span class="shield-badge">🎹 PISTA KARAOKE {etiqueta_voz} ({velocidad_pista}x)</span>
                    <div>{badge_vip}{badge_bonus}</div>
                </div>
                <h2 style="margin: 10px 0 4px 0; font-size: 1.55rem;">{titulo}</h2>
                <p style="margin: 0; color: #CBD5E1; font-size: 1.05rem;">
                    Pedida por: <b style="color: #38BDF8;">@{pedida_por}</b> &nbsp;•&nbsp;
                    <code>!skip</code>: <b>{skips_actuales}/{skips_necesarios}</b>
                </p>
            </div>
            """, unsafe_allow_html=True)

            st.write("")

            audio_tag_html = ""
            if activar_voz_ia and EDGE_TTS_DISPONIBLE:
                try:
                    b64_audio = generar_audio_voz_ia(song_id, pedida_por, pedido_raw, voz_code, ritmo_voz, tono_voz)
                    if b64_audio:
                        audio_tag_html = f"""
                        <audio id="voz_ia_player" autoplay>
                            <source src="data:audio/mp3;base64,{b64_audio}" type="audio/mp3">
                        </audio>
                        """
                except Exception:
                    audio_tag_html = ""

            altura_iframe = "320px" if mostrar_karaoke else "1px"
            opacidad_iframe = "1" if mostrar_karaoke else "0"
            visualizador_html = """
            <div style="background: #131824; border: 2px solid #2E3748; border-radius: 14px; padding: 30px; text-align: center;">
                <div style="display: flex; justify-content: center; align-items: flex-end; gap: 8px; height: 65px;">
                    <div style="width: 12px; background: #8B5CF6; border-radius: 6px; animation: eq 0.6s infinite alternate;"></div>
                    <div style="width: 12px; background: #38BDF8; border-radius: 6px; animation: eq 0.4s infinite alternate;"></div>
                    <div style="width: 12px; background: #EC4899; border-radius: 6px; animation: eq 0.7s infinite alternate;"></div>
                    <div style="width: 12px; background: #10B981; border-radius: 6px; animation: eq 0.5s infinite alternate;"></div>
                </div>
                <p style="color: #94A3B8; margin-top: 14px; font-weight: bold;">🎤 Voz IA + Instrumental Karaoke en vivo</p>
                <style>@keyframes eq { 0% { height: 15px; } 100% { height: 65px; } }</style>
            </div>
            """ if not mostrar_karaoke else ""

            player_html = f"""
            {audio_tag_html}
            {visualizador_html}
            <div style="height: {altura_iframe}; opacity: {opacidad_iframe}; overflow: hidden; border-radius: 14px; border: 2px solid #2E3748;">
                <div id="ytplayer"></div>
            </div>
            <script>
                var tag = document.createElement('script');
                tag.src = "https://www.youtube.com/iframe_api";
                var firstScriptTag = document.getElementsByTagName('script')[0];
                firstScriptTag.parentNode.insertBefore(tag, firstScriptTag);

                var player;
                function onYouTubeIframeAPIReady() {{
                    player = new YT.Player('ytplayer', {{
                        height: '320',
                        width: '100%',
                        videoId: '{yt_id}',
                        playerVars: {{ 'autoplay': 1, 'controls': 1, 'rel': 0 }},
                        events: {{
                            'onReady': function(event) {{
                                event.target.setVolume(65);
                                event.target.setPlaybackRate({velocidad_pista});
                                event.target.playVideo();
                            }},
                            'onStateChange': function(event) {{
                                if (event.data == YT.PlayerState.PLAYING) {{
                                    event.target.setPlaybackRate({velocidad_pista});
                                }}
                            }}
                        }}
                    }});
                }}
            </script>
            """
            components.html(player_html, height=340 if mostrar_karaoke else 185)

            restante_preview = max(0, tiempo_total_permitido - transcurrido)
            progreso = min(1.0, max(0.0, transcurrido / max(1, tiempo_total_permitido)))
            texto_extra = f" (incluye +{extra_seg}s de regalo)" if extra_seg > 0 else ""
            st.progress(progreso, text=f"⏱️ Cambio automático en {restante_preview}s{texto_extra}")

        else:
            st.info("⏳ Esperando pedidos en el chat...")

    with col_queue:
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

render_rocola()
