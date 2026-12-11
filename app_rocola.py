import asyncio
import base64
import io
import time
import requests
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

st.set_page_config(page_title="NBA Live Scouting & Stats - TikTok Live", page_icon="🏀", layout="wide")

st.markdown("""
<style>
.stApp { background-color: #080B12; color: #FFFFFF; }
.nba-card {
    background: linear-gradient(135deg, #111827 0%, #1E293B 60%, #0F172A 100%);
    border: 2px solid #3B82F6;
    border-radius: 18px;
    padding: 18px 22px;
    box-shadow: 0 0 30px rgba(59, 130, 246, 0.28);
}
.nba-card-vip {
    background: linear-gradient(135deg, #291804 0%, #1E293B 60%, #0F172A 100%);
    border: 3px solid #F59E0B;
    border-radius: 18px;
    padding: 18px 22px;
    box-shadow: 0 0 36px rgba(245, 158, 11, 0.45);
}
.stat-grid {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 10px;
    margin-top: 14px;
}
.stat-box {
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid #334155;
    border-radius: 12px;
    padding: 10px 8px;
    text-align: center;
}
.stat-val {
    font-size: 1.45rem;
    font-weight: 900;
    color: #38BDF8;
}
.stat-lbl {
    font-size: 0.76rem;
    color: #94A3B8;
    font-weight: 700;
    letter-spacing: 0.8px;
}
.analyst-box {
    background: rgba(15, 23, 42, 0.92);
    border: 1px solid #475569;
    border-left: 5px solid #F97316;
    border-radius: 12px;
    padding: 13px 16px;
    margin-top: 14px;
    font-size: 1.05rem;
    line-height: 1.5;
    color: #F8FAFC;
}
.vip-badge {
    background: linear-gradient(90deg, #FFD700, #F59E0B);
    color: #000000;
    font-weight: 900;
    padding: 4px 12px;
    border-radius: 16px;
    font-size: 0.82rem;
    margin-left: 8px;
    display: inline-block;
}
.queue-item {
    background-color: #111827;
    border-left: 4px solid #3B82F6;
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
    background: linear-gradient(90deg, #0F172A, #1E3A8A, #0F172A);
    border: 1px solid #3B82F6;
    padding: 12px 16px;
    border-radius: 14px;
    text-align: center;
    font-size: 1.02rem;
    margin-bottom: 16px;
}
</style>
""", unsafe_allow_html=True)

ENCABEZADOS_10 = [
    "id", "timestamp", "usuario_id", "usuario_nombre",
    "consulta", "estado", "vip", "espn_id", "nombre_oficial", "equipo"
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
        ws = sh.worksheet("NBALive")
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title="NBALive", rows="5000", cols="10")
        ws.append_row(ENCABEZADOS_10)
    return ws

ws = conectar_sheets()

if "respaldo_nba" not in st.session_state:
    st.session_state.respaldo_nba = []
if "ts_lectura_nba" not in st.session_state:
    st.session_state.ts_lectura_nba = 0.0
if "pausa_cuota_hasta" not in st.session_state:
    st.session_state.pausa_cuota_hasta = 0.0
if "cache_analisis_nba" not in st.session_state:
    st.session_state.cache_analisis_nba = {}

def obtener_datos_seguros(forzar: bool = False) -> list[dict]:
    ahora = time.time()
    if ahora < st.session_state.pausa_cuota_hasta:
        return st.session_state.respaldo_nba
    if not forzar and (ahora - st.session_state.ts_lectura_nba) < 8.0:
        return st.session_state.respaldo_nba
    try:
        datos = ws.get_all_records()
        st.session_state.respaldo_nba = datos
        st.session_state.ts_lectura_nba = ahora
        return datos
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = ahora + 20.0
        return st.session_state.respaldo_nba

def obtener_clave_gemini() -> str:
    for clave in ("GEMINI_API_KEY", "gemini_api_key", "GOOGLE_API_KEY", "api_key"):
        if clave in st.secrets and str(st.secrets[clave]).strip():
            return str(st.secrets[clave]).strip()
    return ""

@st.cache_data(ttl=1800, show_spinner=False)
def obtener_ficha_nba_espn(espn_id: str, nombre_fallback: str, equipo_fallback: str) -> dict:
    """Obtiene perfil, estado de lesión, promedios de temporada y últimos 5 partidos desde ESPN NBA."""
    ficha = {
        "espn_id": espn_id,
        "nombre": nombre_fallback,
        "equipo": equipo_fallback,
        "posicion": "NBA",
        "dorsal": "",
        "edad": "",
        "altura_peso": "",
        "estado_salud": "Activo",
        "foto": f"https://a.espncdn.com/i/headshots/nba/players/full/{espn_id}.png" if espn_id else "",
        "pts": "-",
        "reb": "-",
        "ast": "-",
        "fg_pct": "-",
        "tp_pct": "-",
        "ultimos_juegos": []
    }

    if not espn_id:
        return ficha

    # 1. Perfil y estado de salud
    try:
        url_perfil = f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{espn_id}"
        r = requests.get(url_perfil, timeout=6)
        if r.status_code == 200:
            ath = r.json().get("athlete", {})
            ficha["nombre"] = ath.get("displayName", ficha["nombre"])
            ficha["equipo"] = ath.get("team", {}).get("displayName", ficha["equipo"])
            ficha["posicion"] = ath.get("position", {}).get("abbreviation", "NBA")
            ficha["dorsal"] = f"#{ath['jersey']}" if ath.get("jersey") else ""
            ficha["edad"] = f"{ath['age']} años" if ath.get("age") else ""
            alt = ath.get("displayHeight", "")
            peso = ath.get("displayWeight", "")
            ficha["altura_peso"] = f"{alt} • {peso}".strip(" •")
            injuries = ath.get("injuries", [])
            if injuries:
                ficha["estado_salud"] = injuries[0].get("status", "En reporte médico")
    except Exception:
        pass

    # 2. Estadísticas de temporada y game log reciente
    try:
        url_gamelog = f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{espn_id}/gamelog"
        rg = requests.get(url_gamelog, timeout=6)
        if rg.status_code == 200:
            data_g = rg.json()
            labels = data_g.get("labels", [])
            idx_pts = labels.index("PTS") if "PTS" in labels else -1
            idx_reb = labels.index("REB") if "REB" in labels else -1
            idx_ast = labels.index("AST") if "AST" in labels else -1
            idx_fg = labels.index("FG%") if "FG%" in labels else -1
            idx_3p = labels.index("3P%") if "3P%" in labels else -1

            # Promedios de temporada (seasonTypes -> categories -> totals)
            for stype in data_g.get("seasonTypes", []):
                for cat in stype.get("categories", []):
                    totals = cat.get("totals", [])
                    if totals and idx_pts >= 0 and len(totals) > idx_pts:
                        ficha["pts"] = totals[idx_pts]
                        if idx_reb >= 0: ficha["reb"] = totals[idx_reb]
                        if idx_ast >= 0: ficha["ast"] = totals[idx_ast]
                        if idx_fg >= 0: ficha["fg_pct"] = f"{totals[idx_fg]}%"
                        if idx_3p >= 0: ficha["tp_pct"] = f"{totals[idx_3p]}%"
                        break

            # Últimos 5 partidos
            events_meta = data_g.get("events", {})
            juegos = []
            for stype in data_g.get("seasonTypes", []):
                for cat in stype.get("categories", []):
                    for ev in cat.get("events", []):
                        ev_id = str(ev.get("eventId", ""))
                        stats = ev.get("stats", [])
                        meta = events_meta.get(ev_id, {})
                        rival = meta.get("opponent", {}).get("abbreviation", "Rival")
                        res = meta.get("gameResult", "")
                        if stats and idx_pts >= 0 and len(stats) > idx_pts:
                            juegos.append({
                                "Rival": f"{res} vs {rival}".strip(),
                                "PTS": stats[idx_pts],
                                "REB": stats[idx_reb] if idx_reb >= 0 else "-",
                                "AST": stats[idx_ast] if idx_ast >= 0 else "-",
                                "3P%": f"{stats[idx_3p]}%" if idx_3p >= 0 else "-"
                            })
                        if len(juegos) >= 5:
                            break
                    if len(juegos) >= 5:
                        break
            ficha["ultimos_juegos"] = juegos
    except Exception:
        pass

    return ficha

def generar_audio_voz(item_id: str, texto: str, voz_codigo: str, ritmo: str, tono: str) -> str:
    if EDGE_TTS_DISPONIBLE:
        archivo_tmp = f"/tmp/nba_{item_id}.mp3"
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

def generar_analisis_y_voz_nba(
    item_id: str,
    usuario: str,
    ficha: dict,
    es_vip: bool,
    voz_codigo: str,
    ritmo: str,
    tono: str,
    narrar_gratis: bool
) -> tuple[str, str]:
    clave_cache = f"{item_id}_{es_vip}_{voz_codigo}"
    if clave_cache in st.session_state.cache_analisis_nba:
        return st.session_state.cache_analisis_nba[clave_cache]

    nombre = ficha["nombre"]
    equipo = ficha["equipo"]
    pts, reb, ast = ficha["pts"], ficha["reb"], ficha["ast"]
    salud = ficha["estado_salud"]

    resumen_juegos = ", ".join(
        f"{j['Rival']} ({j['PTS']} pts, {j['REB']} reb, {j['AST']} ast)"
        for j in ficha.get("ultimos_juegos", [])[:3]
    )

    reporte = ""
    uso_gemini = False
    api_key = obtener_clave_gemini()

    if GENAI_DISPONIBLE and api_key:
        try:
            client_ai = genai.Client(api_key=api_key)
            if es_vip:
                prompt = (
                    f"Eres un analista estrella de NBA en un directo de TikTok Live. "
                    f"El espectador '{usuario}' desbloqueó un SCOUTING VIP de {nombre} ({equipo}, estado: {salud}). "
                    f"Promedios temporada: {pts} PTS, {reb} REB, {ast} AST. Últimos juegos: {resumen_juegos or 'sin datos recientes'}. "
                    f"Analiza su impacto actual, su racha reciente y da una proyección de rendimiento para su próximo partido. "
                    f"Máximo 55 palabras, enérgico como transmisión deportiva. Sin emojis ni asteriscos."
                )
            else:
                prompt = (
                    f"Eres un comentarista deportivo NBA en un TikTok Live. "
                    f"Presenta a {nombre} ({equipo}, estado: {salud}) pedido por '{usuario}'. "
                    f"Promedia {pts} puntos, {reb} rebotes y {ast} asistencias esta temporada. Últimos juegos: {resumen_juegos or 'en acción'}. "
                    f"Resume su nivel actual en máximo 34 palabras, directo y emocionante. Sin emojis ni asteriscos."
                )
            for modelo in ("gemini-2.5-flash", "gemini-2.0-flash"):
                try:
                    resp = client_ai.models.generate_content(model=modelo, contents=prompt)
                    if resp and resp.text and len(resp.text.strip()) > 12:
                        reporte = resp.text.strip().replace("*", "").replace("#", "")
                        uso_gemini = True
                        break
                except Exception:
                    pass
        except Exception:
            pass

    if not reporte:
        if pts != "-":
            reporte = (
                f"Reporte para {usuario}: {nombre} de {equipo} ({salud}) registra promedios de {pts} puntos, "
                f"{reb} rebotes y {ast} asistencias por noche. "
                + (f"En sus últimos duelos dejó: {resumen_juegos}." if resumen_juegos else "Pieza clave en la rotación actual.")
            )
        else:
            reporte = (
                f"Scouting pedido por {usuario}: {nombre} ({equipo}), estado {salud}. "
                f"Envía un regalo en el chat para activar su análisis VIP completo."
            )

    b64_voz = ""
    if es_vip or narrar_gratis:
        b64_voz = generar_audio_voz(item_id, reporte, voz_codigo, ritmo, tono)

    resultado = (reporte, b64_voz)
    if uso_gemini:
        st.session_state.cache_analisis_nba[clave_cache] = resultado
    return resultado

if "jugador_actual_id" not in st.session_state:
    st.session_state.jugador_actual_id = None
if "inicio_ficha" not in st.session_state:
    st.session_state.inicio_ficha = time.time()

def avanzar_siguiente_jugador(df: pd.DataFrame):
    if df.empty:
        return
    try:
        mostrando = df[df["estado"] == "mostrando"]
        for idx in mostrando.index:
            ws.update_cell(int(idx) + 2, 6, "completado")

        en_cola = df[df["estado"] == "en_cola"].copy()
        if not en_cola.empty:
            en_cola["es_vip"] = en_cola["vip"].astype(str).str.upper() == "SI"
            en_cola = en_cola.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
            sig_idx = en_cola.index[0]
            sig = en_cola.iloc[0]
            ws.update_cell(int(sig_idx) + 2, 6, "mostrando")
            st.session_state.jugador_actual_id = str(sig["id"])
            st.session_state.inicio_ficha = time.time()

        st.session_state.ts_lectura_nba = 0.0
    except Exception as e:
        if "429" in str(e):
            st.session_state.pausa_cuota_hasta = time.time() + 20.0

# ---------------- PANEL LATERAL DEL ANALISTA ----------------
with st.sidebar:
    st.header("🏀 Cabina NBA Live")

    narrar_todas = st.toggle("Narrar con voz todos los jugadores", value=True)
    voces_nba = {
        "🎙️ Narrador NBA Intenso": ("es-CO-GonzaloNeural", "+10%", "-4Hz"),
        "🔥 Comentarista Urbano": ("es-DO-EmilioNeural", "+12%", "-2Hz"),
        "📺 Analista de Estudio": ("es-MX-JorgeNeural", "+6%", "-6Hz"),
    }
    voz_sel = st.selectbox("Voz del Comentarista IA", list(voces_nba.keys()))
    voz_code, ritmo_voz, tono_voz = voces_nba[voz_sel]

    tiempo_normal = st.slider("Segundos en pantalla (Consulta Chat)", min_value=12, max_value=45, value=20)
    tiempo_vip = st.slider("Segundos en pantalla (Scouting VIP 👑)", min_value=18, max_value=65, value=32)

    st.divider()
    if st.button("⏭️ Siguiente Jugador Ahora", type="primary", use_container_width=True):
        avanzar_siguiente_jugador(pd.DataFrame(obtener_datos_seguros(forzar=True)))
        st.rerun()

    if st.button("🗑️ Limpiar Cola NBA", use_container_width=True):
        ws.clear()
        ws.append_row(ENCABEZADOS_10)
        st.session_state.jugador_actual_id = None
        st.session_state.respaldo_nba = []
        st.session_state.cache_analisis_nba = {}
        st.session_state.ts_lectura_nba = 0.0
        st.rerun()

st.markdown("""
<div class="cmd-banner">
🏀 <b>Busca tu jugador NBA en el chat:</b>
<code>!nba LeBron</code> &nbsp;|&nbsp;
<code>!jugador Curry</code> &nbsp;|&nbsp;
<code>!stats Wembanyama</code> &nbsp;|&nbsp;
🎁 <b>Regalo = 👑 Scouting VIP #1 + Proyección Próximo Juego</b>
</div>
""", unsafe_allow_html=True)

datos_base = obtener_datos_seguros(forzar=False)
df_base = pd.DataFrame(datos_base)

item_id_activo = None
ficha_activa = {}
reporte_activo = ""
b64_voz_activa = ""
usuario_activo = ""
es_vip_activo = False

if not df_base.empty and "estado" in df_base.columns:
    df_base["estado"] = df_base["estado"].astype(str).str.strip()
    mostrando_base = df_base[df_base["estado"] == "mostrando"]
    if not mostrando_base.empty:
        fila = mostrando_base.iloc[0]
        item_id_activo = str(fila["id"])
        usuario_activo = str(fila["usuario_nombre"])
        espn_id_act = str(fila.get("espn_id") or "").strip()
        nombre_act = str(fila.get("nombre_oficial") or fila.get("consulta") or "Jugador NBA")
        equipo_act = str(fila.get("equipo") or "NBA")
        es_vip_activo = str(fila.get("vip", "NO")).upper() == "SI"

        ficha_activa = obtener_ficha_nba_espn(espn_id_act, nombre_act, equipo_act)
        reporte_activo, b64_voz_activa = generar_analisis_y_voz_nba(
            item_id_activo,
            usuario_activo,
            ficha_activa,
            es_vip_activo,
            voz_code,
            ritmo_voz,
            tono_voz,
            narrar_todas
        )

col_main, col_queue = st.columns([6, 4], gap="large")

with col_main:
    if item_id_activo and ficha_activa:
        reporte_js = reporte_activo.replace('"', "'").replace("\n", " ")
        borde_color = "#F59E0B" if es_vip_activo else "#3B82F6"
        foto_url = ficha_activa.get("foto") or "https://a.espncdn.com/i/teamlogos/leagues/500/nba.png"

        # Cabecera visual con foto oficial ESPN + Audio automático sin cortes
        player_stage_html = f"""
<div class="player-hero">
    <img src="{foto_url}" onerror="this.src='https://a.espncdn.com/i/teamlogos/leagues/500/nba.png'" class="player-photo" />
    <div class="player-meta">
        <div style="color: #F97316; font-weight: 900; font-size: 0.82rem; letter-spacing: 1.4px;">
            {ficha_activa['equipo'].upper()} &nbsp;•&nbsp; {ficha_activa['posicion']} {ficha_activa['dorsal']}
        </div>
        <div style="color: #FFFFFF; font-size: 1.75rem; font-weight: 900; margin: 2px 0;">
            {ficha_activa['nombre']}
        </div>
        <div style="color: #CBD5E1; font-size: 0.88rem;">
            {ficha_activa['edad']} {('• ' + ficha_activa['altura_peso']) if ficha_activa['altura_peso'] else ''} &nbsp;|&nbsp;
            Estado: <b style="color: #34D399;">{ficha_activa['estado_salud']}</b>
        </div>
        <div style="margin-top: 10px;">
            <button onclick="hablarAnalista(true)" style="background: linear-gradient(90deg, {borde_color}, #F97316); border: none; color: #FFF; font-weight: bold; padding: 6px 14px; border-radius: 8px; cursor: pointer; font-size: 0.82rem;">
                🔊 Escuchar / Repetir Reporte NBA
            </button>
        </div>
    </div>
</div>
<style>
.player-hero {{
    background: radial-gradient(circle at top left, #1E3A8A 0%, #0F172A 70%);
    border: 2px solid {borde_color};
    border-radius: 18px;
    padding: 16px 20px;
    display: flex;
    align-items: center;
    gap: 20px;
    font-family: sans-serif;
    box-shadow: 0 0 28px rgba(59, 130, 246, 0.25);
}}
.player-photo {{
    width: 132px;
    height: 98px;
    object-fit: cover;
    border-radius: 14px;
    background: #090C12;
    border: 2px solid {borde_color};
    flex-shrink: 0;
}}
.player-meta {{ flex-grow: 1; }}
</style>
<script>
var b64Voz = "{b64_voz_activa}";
var textoReporte = "{reporte_js}";
var itemId = "{item_id_activo}";
var audioObj = null;

function hablarAnalista(forzar) {{
    var clave = "nba_hablo_" + itemId;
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
    if (!('speechSynthesis' in window) || !textoReporte) return;
    window.speechSynthesis.cancel();
    var u = new SpeechSynthesisUtterance(textoReporte);
    u.lang = 'es-ES';
    u.rate = 1.12;
    u.onstart = function() {{ sessionStorage.setItem(clave, "1"); }};
    window.speechSynthesis.speak(u);
}}

hablarAnalista(false);
</script>
"""
        components.html(player_stage_html, height=155)

@st.fragment(run_every=8)
def render_nba_sincronizado():
    datos = obtener_datos_seguros(forzar=False)
    df = pd.DataFrame(datos)

    with col_main:
        if df.empty or "estado" not in df.columns:
            st.info("🏀 Cabina NBA lista. ¡Escribe **!nba LeBron**, **!jugador Curry** o **!stats Luka** en el chat!")
        else:
            df["estado"] = df["estado"].astype(str).str.strip()
            mostrando_df = df[df["estado"] == "mostrando"]
            en_cola_df = df[df["estado"] == "en_cola"].copy()

            if mostrando_df.empty and not en_cola_df.empty:
                avanzar_siguiente_jugador(df)
                st.rerun()

            if not mostrando_df.empty:
                actual = mostrando_df.iloc[0]
                item_id = str(actual["id"])

                if st.session_state.jugador_actual_id != item_id:
                    st.session_state.jugador_actual_id = item_id
                    st.session_state.inicio_ficha = time.time()
                    st.rerun()

                usuario = str(actual["usuario_nombre"])
                es_vip = str(actual.get("vip", "NO")).upper() == "SI"

                duracion_turno = tiempo_vip if es_vip else tiempo_normal
                transcurrido = int(time.time() - st.session_state.inicio_ficha)

                if transcurrido >= duracion_turno:
                    avanzar_siguiente_jugador(df)
                    st.rerun()

                clase_card = "nba-card-vip" if es_vip else "nba-card"
                badge_vip = '<span class="vip-badge">👑 SCOUTING VIP</span>' if es_vip else ""

                ficha_html = (
                    f'<div class="{clase_card}">'
                    f'<div style="color: #CBD5E1; font-size: 0.95rem;">Pedido por <b style="color: #38BDF8;">@{usuario}</b>{badge_vip}</div>'
                    f'<div class="stat-grid">'
                    f'<div class="stat-box"><div class="stat-val">{ficha_activa.get("pts", "-")}</div><div class="stat-lbl">PTS / JUEGO</div></div>'
                    f'<div class="stat-box"><div class="stat-val">{ficha_activa.get("reb", "-")}</div><div class="stat-lbl">REBOTES</div></div>'
                    f'<div class="stat-box"><div class="stat-val">{ficha_activa.get("ast", "-")}</div><div class="stat-lbl">ASISTENCIAS</div></div>'
                    f'<div class="stat-box"><div class="stat-val">{ficha_activa.get("fg_pct", "-")}</div><div class="stat-lbl">% CAMPO</div></div>'
                    f'<div class="stat-box"><div class="stat-val">{ficha_activa.get("tp_pct", "-")}</div><div class="stat-lbl">% TRIPLES</div></div>'
                    f'</div>'
                    f'<div class="analyst-box">🎙️ <b>Reporte en Vivo:</b> {reporte_activo}</div>'
                    f'</div>'
                )
                st.markdown(ficha_html, unsafe_allow_html=True)

                ultimos = ficha_activa.get("ultimos_juegos", [])
                if ultimos:
                    st.caption("📊 **Últimos 5 partidos registrados esta temporada:**")
                    st.dataframe(pd.DataFrame(ultimos), use_container_width=True, hide_index=True)

                restante = max(0, duracion_turno - transcurrido)
                progreso = min(1.0, max(0.0, transcurrido / max(1, duracion_turno)))
                st.progress(progreso, text=f"⏱️ Siguiente jugador en {restante}s")
            else:
                st.info("⏳ Esperando pedidos en el chat (`!nba Curry`, `!jugador Jokic`, `!stats Tatum`)...")

    with col_queue:
        if df.empty or "estado" not in df.columns:
            st.subheader("📋 Jugadores en Cola (0)")
            st.caption("Envía `!nba [jugador]` en el chat.")
        else:
            en_cola_df = df[df["estado"].astype(str).str.strip() == "en_cola"].copy()
            st.subheader(f"📋 Jugadores en Cola ({len(en_cola_df)})")
            if en_cola_df.empty:
                st.caption("Cola vacía. ¡Escribe `!nba` seguido de tu jugador favorito!")
            else:
                en_cola_df["es_vip"] = en_cola_df["vip"].astype(str).str.upper() == "SI"
                en_cola_df = en_cola_df.sort_values(by=["es_vip", "timestamp"], ascending=[False, True])
                for idx, (_, item) in enumerate(en_cola_df.head(8).iterrows(), start=1):
                    es_vip_item = item["es_vip"]
                    clase_css = "queue-item-vip" if es_vip_item else "queue-item"
                    etiqueta = "👑 #1 VIP • " if es_vip_item else f"#{idx} • "
                    cola_html = (
                        f'<div class="{clase_css}">'
                        f'<div style="font-weight: bold; font-size: 0.98rem;">{etiqueta}{item["nombre_oficial"]} <span style="color:#38BDF8; font-size:0.84rem;">({item["equipo"]})</span></div>'
                        f'<div style="font-size: 0.85rem; color: #94A3B8; margin-top: 3px;">👤 Pedido por @{item["usuario_nombre"]}</div>'
                        f'</div>'
                    )
                    st.markdown(cola_html, unsafe_allow_html=True)

render_nba_sincronizado()
