import streamlit as st
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import time
import asyncio
import edge_tts
import base64
from google import genai

# --- CONFIGURACIÓN DE PÁGINA (FORMATO VERTICAL LIVE) ---
st.set_page_config(page_title="Tribunal del Chat", page_icon="⚖️", layout="centered")

# --- ESTILOS CSS (TEMA CORTE SUPREMA OSCURO + BARRA DE VEREDICTO) ---
st.markdown("""
    <style>
    .stApp {
        background: radial-gradient(circle at top, #2b1d0e 0%, #0f0a06 100%);
        color: #f5e6d3;
        font-family: 'Georgia', serif;
    }
    .titulo-corte {
        text-align: center;
        color: #d4af37;
        font-size: 28px;
        font-weight: bold;
        text-transform: uppercase;
        letter-spacing: 2px;
        text-shadow: 0px 2px 10px rgba(212, 175, 55, 0.5);
        margin-bottom: 5px;
    }
    .tarjeta-acusado {
        background: rgba(35, 23, 14, 0.9);
        border: 2px solid #d4af37;
        border-radius: 18px;
        padding: 18px;
        text-align: center;
        box-shadow: 0 8px 25px rgba(0,0,0,0.8);
        margin-bottom: 15px;
    }
    .foto-perfil {
        width: 90px;
        height: 90px;
        border-radius: 50%;
        border: 3px solid #d4af37;
        object-fit: cover;
        margin-bottom: 8px;
    }
    .nombre-acusado {
        font-size: 20px;
        font-weight: bold;
        color: #ffd700;
        margin-bottom: 10px;
    }
    .pergamino-confesion {
        background: #f4e4bc;
        color: #2c1e16;
        padding: 15px;
        border-radius: 10px;
        font-size: 18px;
        font-style: italic;
        font-weight: bold;
        border-left: 6px solid #8b0000;
        box-shadow: inset 0 0 10px rgba(0,0,0,0.2);
    }
    .barra-contenedor {
        width: 100%;
        height: 38px;
        background-color: #222;
        border-radius: 20px;
        overflow: hidden;
        display: flex;
        border: 2px solid #d4af37;
        margin: 12px 0;
        font-family: sans-serif;
        font-weight: bold;
        font-size: 15px;
    }
    .barra-culpable {
        background: linear-gradient(90deg, #8b0000, #ff2a2a);
        color: white;
        display: flex;
        align-items: center;
        justify-content: flex-start;
        padding-left: 12px;
        transition: width 0.5s ease-in-out;
    }
    .barra-inocente {
        background: linear-gradient(90deg, #00b050, #006400);
        color: white;
        display: flex;
        align-items: center;
        justify-content: flex-end;
        padding-right: 12px;
        transition: width 0.5s ease-in-out;
    }
    .reloj-box {
        text-align: center;
        font-size: 32px;
        font-weight: bold;
        color: #ff4b4b;
        background: rgba(0,0,0,0.6);
        border-radius: 12px;
        padding: 5px;
        border: 1px solid #555;
        margin-bottom: 10px;
    }
    .sentencia-box {
        background: linear-gradient(135deg, #3a0ca3 0%, #7209b7 100%);
        border: 2px solid #f72585;
        border-radius: 15px;
        padding: 15px;
        color: white;
        font-size: 17px;
        text-align: center;
        margin-top: 10px;
        box-shadow: 0 0 20px rgba(247, 37, 133, 0.5);
    }
    .guia-regalos {
        background: rgba(0,0,0,0.65);
        border: 1px dashed #d4af37;
        border-radius: 12px;
        padding: 10px;
        font-size: 13px;
        text-align: center;
        color: #e0d0b8;
        margin-top: 12px;
    }
    </style>
""", unsafe_allow_html=True)

# --- CONEXIÓN A GOOGLE SHEETS (CON CACHÉ PARA EVITAR ERROR 429) ---
@st.cache_resource
def conectar_sheets():
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds_dict = dict(st.secrets["gcp_service_account"])
    creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
    client = gspread.authorize(creds)
    # Usa tu SHEET_ID desde st.secrets para evitar SpreadsheetNotFound
    sheet = client.open_by_key(st.secrets["SHEET_ID"])
    return sheet

# --- FUNCIÓN PARA GENERAR VOZ DEL JUEZ (EDGE TTS) ---
async def generar_audio_juez(texto, archivo="sentencia.mp3"):
    # Voz grave autoritaria en español
    communicate = edge_tts.Communicate(texto, "es-VE-SebastianNeural", rate="+5%", pitch="-5Hz")
    await communicate.save(archivo)

def reproducir_audio_oculto(archivo):
    with open(archivo, "rb") as f:
        data = f.read()
        b64 = base64.b64encode(data).decode()
        md = f"""
            <audio autoplay="true">
            <source src="data:audio/mp3;base64,{b64}" type="audio/mp3">
            </audio>
            """
        st.markdown(md, unsafe_allow_html=True)

# --- GENERAR VEREDICTO CON GEMINI ---
def dictar_sentencia_ia(usuario, confesion, veredicto):
    try:
        client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
        prompt = (
            f"Eres el Juez Supremo de un tribunal viral de TikTok Live. Eres sarcástico, dramático y divertido. "
            f"El acusado @{usuario} confesó: '{confesion}'. "
            f"El jurado del chat lo declaró: {veredicto}. "
            f"Dicta una sentencia muy corta (máximo 35 palabras) en español, graciosa y contundente para leerla en voz alta."
        )
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )
        return response.text.strip()
    except Exception as e:
        return f"¡Orden en la sala! El jurado ha hablado: @{usuario} es {veredicto}. ¡Que se cumpla la ley del chat!"

# --- CONTROLES EN SIDEBAR (PARA PROBAR SIN TIKTOK O PASAR DE CASO) ---
with st.sidebar:
    st.header("⚖️ Control del Juez")
    if st.button("⏭️ Siguiente Caso de la Cola", use_container_width=True):
        sheet = conectar_sheets()
        hoja_casos = sheet.worksheet("Casos")
        hoja_actual = sheet.worksheet("Juicio_Actual")
        registros = hoja_casos.get_all_records()
        
        # Priorizar VIPs pendientes primero, luego pendientes normales
        pendientes = [ (i+2, r) for i, r in enumerate(registros) if str(r.get("Estado")).lower() == "pendiente" ]
        pendientes.sort(key=lambda x: 0 if str(x[1].get("Es_VIP")).upper() == "SI" else 1)
        
        if pendientes:
            fila_idx, caso = pendientes[0]
            tiempo_fin = int(time.time()) + 60  # 60 segundos de juicio
            hoja_actual.update("A2:H2", [[
                caso["ID"], caso["Usuario"], caso["Foto"], caso["Confesion"], 0, 0, tiempo_fin, ""
            ]])
            hoja_casos.update_cell(fila_idx, 5, "en_juicio")
            st.session_state["audio_reproducido"] = False
            st.rerun()
        else:
            st.warning("No hay confesiones pendientes en la fila.")

    st.divider()
    st.subheader("🧪 Modo Prueba (Sin Sheets)")
    if st.button("Cargar Caso de Prueba", use_container_width=True):
        st.session_state["demo_mode"] = True
        st.session_state["demo_fin"] = int(time.time()) + 25
        st.session_state["demo_culpable"] = 45
        st.session_state["demo_inocente"] = 55
        st.session_state["demo_sentencia"] = ""
        st.session_state["audio_reproducido"] = False

# --- INTERFAZ PRINCIPAL ---
st.markdown('<div class="titulo-corte">⚖️ TRIBUNAL DEL CHAT ⚖️</div>', unsafe_allow_html=True)

# Obtener datos (Modo Demo o Google Sheets)
if st.session_state.get("demo_mode"):
    usuario = "carlos_99"
    foto = "https://cdn-icons-png.flaticon.com/512/149/149071.png"
    confesion = "Le dije a mi novia que iba a jugar fútbol con mis amigos, pero me fui a comer tacos con mi ex."
    v_culpable = st.session_state["demo_culpable"]
    v_inocente = st.session_state["demo_inocente"]
    tiempo_fin = st.session_state["demo_fin"]
    sentencia = st.session_state["demo_sentencia"]
else:
    try:
        sheet = conectar_sheets()
        hoja_actual = sheet.worksheet("Juicio_Actual")
        datos = hoja_actual.row_values(2)
        if len(datos) < 7:
            st.info("Esperando el primer caso... Escribe **!confieso [tu historia]** en el chat.")
            st.stop()
        id_caso, usuario, foto, confesion = datos[0], datos[1], datos[2], datos[3]
        v_culpable = int(datos[4]) if datos[4] else 0
        v_inocente = int(datos[5]) if datos[5] else 0
        tiempo_fin = int(datos[6]) if datos[6] else 0
        sentencia = datos[7] if len(datos) > 7 else ""
    except Exception as e:
        st.error(f"Error conectando con la Corte (Sheets): {e}")
        st.stop()

# Calcular tiempo restante y porcentajes
restante = max(0, tiempo_fin - int(time.time()))
total_votos = v_culpable + v_inocente
if total_votos == 0:
    pct_culpable, pct_inocente = 50, 50
else:
    pct_culpable = round((v_culpable / total_votos) * 100)
    pct_inocente = 100 - pct_culpable

# 1. RELOJ
if restante > 0:
    st.markdown(f'<div class="reloj-box">⏳ 00:{restante:02d}</div>', unsafe_allow_html=True)
else:
    st.markdown('<div class="reloj-box" style="color:#ffd700;">🔨 ¡TIEMPO AGOTADO!</div>', unsafe_allow_html=True)

# 2. TARJETA DEL ACUSADO
foto_url = foto if foto.startswith("http") else "https://cdn-icons-png.flaticon.com/512/149/149071.png"
st.markdown(f"""
    <div class="tarjeta-acusado">
        <img src="{foto_url}" class="foto-perfil">
        <div class="nombre-acusado">ACUSADO: @{usuario}</div>
        <div class="pergamino-confesion">"{confesion}"</div>
    </div>
""", unsafe_allow_html=True)

# 3. BARRA DE VEREDICTO EN VIVO
st.markdown(f"""
    <div class="barra-contenedor">
        <div class="barra-culpable" style="width: {max(15, pct_culpable)}%;">
            🔴 CULPABLE {pct_culpable}% ({v_culpable})
        </div>
        <div class="barra-inocente" style="width: {max(15, pct_inocente)}%;">
            ({v_inocente}) {pct_inocente}% INOCENTE 🟢
        </div>
    </div>
""", unsafe_allow_html=True)

# 4. LÓGICA DE SENTENCIA AL LLEGAR A CERO
if restante == 0:
    veredicto_final = "CULPABLE" if v_culpable >= v_inocente else "INOCENTE"
    
    if not sentencia:
        with st.spinner("⚖️ El Juez Supremo está redactando la sentencia..."):
            sentencia = dictar_sentencia_ia(usuario, confesion, veredicto_final)
            if st.session_state.get("demo_mode"):
                st.session_state["demo_sentencia"] = sentencia
            else:
                hoja_actual.update_cell(2, 8, sentencia)

    st.markdown(f"""
        <div class="sentencia-box">
            <strong>🔨 VEREDICTO: {veredicto_final}</strong><br><br>
            "{sentencia}"
        </div>
    """, unsafe_allow_html=True)

    # Reproducir voz del Juez una sola vez por caso
    if not st.session_state.get("audio_reproducido", False):
        asyncio.run(generar_audio_juez(sentencia))
        reproducir_audio_oculto("sentencia.mp3")
        st.session_state["audio_reproducido"] = True

# 5. GUÍA DE PARTICIPACIÓN PARA EL PÚBLICO
st.markdown("""
    <div class="guia-regalos">
        💬 <b>!confieso [historia]</b> para subir a juicio<br>
        🗳️ Vota gratis: <b>!culpable</b> o <b>!inocente</b><br>
        🌹 <b>Rosa</b> = +10 Inocente | 🍦 <b>Helado/GG</b> = +100 Culpable | 🧢 <b>Gorra</b> = +20s Extra
    </div>
""", unsafe_allow_html=True)

# --- AUTO-REFRESCO CADA 2 SEGUNDOS MIENTRAS EL JUICIO ESTÉ ACTIVO ---
if restante > 0:
    time.sleep(2)
    st.rerun()
