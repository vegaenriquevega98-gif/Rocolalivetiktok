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

try:
    from google import genai
    GENAI_DISPONIBLE = True
except ImportError:
    GENAI_DISPONIBLE = False

st.set_page_config(page_title="Rocola Karaoke IA TikTok Live", page_icon="🎧", layout="wide")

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
        box-shadow: 0 0 12px rgba(236, 72, 153, 0.6);
    }
    .lyrics-box {
        background: rgba(15, 23, 42, 0.85);
        border: 1px solid #334155;
        border-left: 4px solid #EC4899;
        border-radius: 12px;
        padding: 12px 16px;
        margin-top: 10px;
        font-size: 0.96rem;
        color: #F8FAFC;
        line-height: 1.5;
        white-space: pre-line;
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

def obtener_clave_gemini() -> str:
    for clave in ("GEMINI_API_KEY", "gemini_api_key", "GOOGLE_API_KEY"):
        if clave in st.secrets and str(st.secrets[clave]).strip():
            return str(st.secrets[clave]).strip()
    return ""

@st.cache_data(ttl=600)
def generar_versos_y_voz_ia(
    song_id: str,
    usuario: str,
    pedido: str,
    voz_codigo: str,
    ritmo: str,
    tono: str,
    usar_gemini: bool
) -> tuple[str, str, str]:
    """Devuelve (audio_base64, letra_generada, mensaje_error)."""
    if not EDGE_TTS_DISPONIBLE:
        return "", "", "La librería edge-tts no está instalada."

    # Respaldo local rítmico si no hay API key o falla la cuota de Gemini
    letra_final = (
        f"¡Ey, sube ese volumen que ya llegó {usuario}!\n"
        f"Pidió {pedido} y aquí nadie se quedó frío.\n"
        f"En el live la pista suena con todo el flow,\n"
        f"toca la pantalla y prende este show."
    )

    api_key = obtener_clave_gemini()
    if usar_gemini and GENAI_DISPONIBLE and api_key:
        try:
            client_ai = genai.Client(api_key=api_key)
            prompt = (
                f"Escribe exactamente 2 estrofas cortas y muy rítmicas (8 líneas en total, máximo 12 palabras por línea) "
                f"completamente originales para ser cantadas/rapeadas en un TikTok Live dedicadas a {usuario}, "
                f"inspiradas en el ambiente y temática de '{pedido}'. "
                f"No copies ni cites letras de canciones reales. No uses emojis, hashtags ni títulos como 'Estrofa 1', "
                f"solo los versos limpios listos para ser leídos con ritmo por un sintetizador de voz."
            )
            resp = client_ai.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
            )
            if resp and resp.text:
                texto_limpio = resp.text.strip().replace("*", "").replace("#", "")
                if len(texto_limpio) > 15:
                    letra_final = texto_limpio
        except Exception:
            pass

    archivo_tmp = f"/tmp/voz_ia_{song_id}.mp3"

    async def _sintetizar():
        comm = edge_tts.Communicate(text=letra_final, voice=voz_codigo, rate=ritmo, pitch=tono)
        await comm.save(archivo_tmp)

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_sintetizar())
        with open(archivo_tmp, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        return b64, letra_final, ""
    except Exception as e:
        return "", letra_final, str(e)
    finally:
        loop.close()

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
    st.header("🎤 Cantante IA & Escudo")
    activar_voz_ia = st.toggle(
        "Activar Cantante IA encima de pista",
        value=EDGE_TTS_DISPONIBLE,
        disabled=not EDGE_TTS_DISPONIBLE
    )
    tiene_gemini = bool(obtener_clave_gemini()) and GENAI_DISPONIBLE
    usar_gemini_rimas = st.toggle(
        "Improvisar rimas originales con Gemini",
        value=tiene_gemini,
        disabled=not tiene_gemini,
        help="Requiere GEMINI_API_KEY en Secrets y google-genai en requirements.txt"
    )
    mostrar_versos_pantalla = st.toggle("Mostrar versos IA en pantalla", value=True)

    voces_disponibles = {
        "🔥 Cantante Urbano Caribeño": ("es-DO-EmilioNeural", "+16%", "-3Hz"),
        "🤠 Vallenato / Tropical Colombiano": ("es-CO-GonzaloNeural", "+12%", "-2Hz"),
        "💃 Cantante Femenina Latina": ("es-CO-SalomeNeural", "+14%", "+4Hz"),
        "🎙️ Flow Grave Profundo": ("es-MX-JorgeNeural", "+10%", "-10Hz"),
    }
    estilo_voz = st.selectbox("Voz del Cantante IA", list(voces_disponibles.keys()))
    voz_code, ritmo_voz, tono_voz = voces_disponibles[estilo_voz]

    tema_visual = st.selectbox(
        "Animación de Pantalla",
        ["💿 Vinilo Neón + Ecualizador", "🌊 Onda Espectral Cyber", "🔥 Cabina DJ Fuego"]
    )
    max_segundos_preview = st.slider("Segundos base por canción", min_value=20, max_value=75, value=35)
    bono_regalo_seg = st.number_input("Segundos extra por regalo", min_value=5, max_value=60, value=15, step=5)
    velocidad_pista = st.select_slider("Velocidad de pista", options=[1.0, 1.04, 1.06, 1.08], value=1.06)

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
    🎧 <b>Rocola IA en Vivo:</b> <code>!pedir nombre y artista</code> &nbsp;|&nbsp;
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
        st.info("🎧 Rocola IA lista. ¡Escribe **!pedir [canción]** en el chat de TikTok!")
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

            b64_audio = ""
            versos_ia = ""
            error_voz = ""
            if activar_voz_ia and EDGE_TTS_DISPONIBLE:
                b64_audio, versos_ia, error_voz = generar_versos_y_voz_ia(
                    song_id, pedida_por, pedido_raw, voz_code, ritmo_voz, tono_voz, usar_gemini_rimas
                )

            etiqueta_voz = "+ CANTANTE IA" if b64_audio else ""

            st.markdown(f"""
            <div class="now-playing-card">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                    <span class="shield-badge">🛡️ PISTA + RIMAS ORIGINALES {etiqueta_voz} ({velocidad_pista}x)</span>
                    <div>{badge_vip}{badge_bonus}</div>
                </div>
                <h2 style="margin: 10px 0 4px 0; font-size: 1.5rem;">{titulo}</h2>
                <p style="margin: 0; color: #CBD5E1; font-size: 1.02rem;">
                    Pedida por: <b style="color: #38BDF8;">@{pedida_por}</b> &nbsp;•&nbsp;
                    <code>!skip</code>: <b>{skips_actuales}/{skips_necesarios}</b>
                </p>
            </div>
            """, unsafe_allow_html=True)

            if mostrar_versos_pantalla and versos_ia:
                st.markdown(f'<div class="lyrics-box">🎤 <b>Versos IA en vivo:</b><br>{versos_ia}</div>', unsafe_allow_html=True)

            if error_voz:
                st.caption(f"⚠️ Aviso Voz IA: {error_voz}")

            st.write("")

            if "Fuego" in tema_visual:
                c1, c2, c3 = "#FF2A54", "#FF8C00", "#FFD700"
            elif "Cyber" in tema_visual:
                c1, c2, c3 = "#00F5D4", "#00BBF9", "#9B5DE5"
            else:
                c1, c2, c3 = "#8B5CF6", "#EC4899", "#38BDF8"

            escenario_animado_html = f"""
            <div class="dj-stage">
                <div class="vinyl-wrapper">
                    <div class="vinyl-disc">
                        <div class="vinyl-grooves"></div>
                        <div class="vinyl-label">
                            <span>ON AIR</span>
                        </div>
                    </div>
                </div>

                <div class="stage-info">
                    <div class="dedicatoria-tag">FREESTYLE IA DEDICADO A</div>
                    <div class="user-highlight">@{pedida_por}</div>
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
                        <span style="animation-delay: 0.42s;"></span>
                        <span style="animation-delay: 0.18s;"></span>
                    </div>
                    <button id="btn-test-voz" onclick="reproducirVozManual()" style="margin-top: 12px; background: rgba(139, 92, 246, 0.25); border: 1px solid {c1}; color: #FFF; padding: 5px 12px; border-radius: 8px; cursor: pointer; font-size: 0.8rem;">
                        🔊 Repetir Cantante IA / Activar Audio
                    </button>
                </div>
            </div>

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
                .vinyl-wrapper {{ flex-shrink: 0; position: relative; }}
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
                    font-size: 0.62rem;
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
                    height: 42px;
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
                    100% {{ height: 40px; opacity: 1; }}
                }}
            </style>

            <script>
                var player;
                var b64Voz = "{b64_audio}";
                var songIdActual = "{song_id}";
                var audioVozObj = null;

                function iniciarVozIA(forzar) {{
                    if (!b64Voz) return;
                    var clave = "voz_reproducida_" + songIdActual;
                    if (!forzar && sessionStorage.getItem(clave) === "1") {{
                        return;
                    }}
                    try {{
                        if (audioVozObj) {{
                            audioVozObj.pause();
                        }}
                        audioVozObj = new Audio("data:audio/mp3;base64," + b64Voz);
                        audioVozObj.volume = 1.0;

                        audioVozObj.onplay = function() {{
                            sessionStorage.setItem(clave, "1");
                            if (player && player.setVolume) player.setVolume(32);
                        }};
                        audioVozObj.onended = function() {{
                            if (player && player.setVolume) player.setVolume(75);
                        }};
                        audioVozObj.play().catch(function(err) {{
                            console.log("Autoplay bloqueado hasta interacción:", err);
                        }});
                    }} catch (e) {{
                        console.log("Error reproduciendo voz IA:", e);
                    }}
                }}

                function reproducirVozManual() {{
                    iniciarVozIA(true);
                    if (player && player.playVideo) player.playVideo();
                }}

                iniciarVozIA(false);

                var tag = document.createElement('script');
                tag.src = "https://www.youtube.com/iframe_api";
                var firstScriptTag = document.getElementsByTagName('script')[0];
                firstScriptTag.parentNode.insertBefore(tag, firstScriptTag);

                function onYouTubeIframeAPIReady() {{
                    player = new YT.Player('ytplayer', {{
                        height: '10',
                        width: '10',
                        videoId: '{yt_id}',
                        playerVars: {{ 'autoplay': 1, 'controls': 0, 'rel': 0 }},
                        events: {{
                            'onReady': function(event) {{
                                event.target.setVolume(audioVozObj && !audioVozObj.paused ? 32 : 75);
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
            components.html(escenario_animado_html, height=215)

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
