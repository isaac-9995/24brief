import datetime
import hashlib
import heapq
import html
import json
import math
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

import requests
from flask import Flask, jsonify, redirect, request, render_template_string, send_file, session
from werkzeug.middleware.proxy_fix import ProxyFix

try:
    import websocket
except ImportError:
    websocket = None

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
API = "https://24data.ptfs.app"
AERONAV = "https://aeronav.space"
DRIVE_CARPETA = "1LgaFuNboU7XOnN0sHTd53gWDJXO8K9RR"
DRIVE_URL = "https://drive.google.com/drive/folders/" + DRIVE_CARPETA
TTL = {"/acft-data": 3, "/controllers": 6, "/atis": 6}
STUDS_PER_NM = 3307.14286
DC_AUTORIZAR = "https://discord.com/oauth2/authorize"
DC_TOKEN = "https://discord.com/api/oauth2/token"
DC_USUARIO = "https://discord.com/api/users/@me"
DC_GREMIOS = "https://discord.com/api/users/@me/guilds"
DC_MIEMBRO = "https://discord.com/api/users/@me/guilds/{}/member"

AEROPUERTOS_EXTRA = {
    "IBAR": [27901, 37933],
    "ITEY": [-41098, -9363],
    "IBRD": [-1104, -39006],
    "IUFO": [9204, -4581],
}

SECTORES_AIRE = [
    [[-28457, -48141], [-18091, -13063], [-16636, -16844], [9076, -16960]],
    [[9076, -48141], [9076, -16960]],
    [[9076, -16960], [13730, -14633], [16814, -5325]],
    [[16814, -5325], [21991, -8118], [30019, -8118], [30892, -8816], [38280, -14051], [38861, -14110], [46366, -17775], [59339, -17658]],
    [[16814, -5325], [18268, -3929], [20886, -1602], [23213, 725], [31531, 9683], [31881, 15850], [33044, 17071]],
    [[33044, 17071], [35604, 19457], [36767, 20504], [37465, 20969], [59339, 25507]],
    [[13323, 22831], [33044, 17071]],
    [[-22570, -2242], [-18091, -13063]],
    [[-22570, -2242], [-23850, -1370], [-30365, 4157], [-30365, 23238], [-22977, 30859], [-22977, 50870]],
    [[-59801, 12767], [-43513, 14570], [-30365, 19806]],
    [[-22570, -2242], [7215, 6426], [10938, 13639]],
    [[10938, 13639], [12916, 20504], [13323, 22831], [14138, 27892], [2794, 33535], [2677, 50870]],
]

AIRSPACE_AIRPORTS = {
    "Rockford": ("IRFD", "IMLR", "IGAR", "IBLT", "ITRC"),
    "Cyprus": ("ILAR", "IPAP", "IIAB", "IHEN", "IBAR"),
    "Izolirani": ("IZOL", "IJAF", "ISCM"),
    "Orenji": ("ITKO", "IBRD", "IDCS"),
    "Perth": ("IPPH", "ILKL"),
    "Saint Barth": ("IBTH", "ISKP", "IUFO"),
    "Grindavik": ("IKFL", "ITEY"),
    "Sauthemptona": ("ISAU",),
}

ETIQUETAS_AIRE = [
    ["ORENJI / GRINDAVIK", -24199, -27199, 73.7],
    ["PERTH / ORENJI", 8262, -30689, 90.0],
    ["ORENJI / SAINT BARTH", -8608, -18356, 0.0],
    ["GRINDAVIK / SAINT BARTH", -21058, -7187, -67.5],
    ["GRINDAVIK / ROCKFORD", -26061, 492, -40.3],
    ["SAINT BARTH / ROCKFORD", -9539, 957, 16.3],
    ["GRINDAVIK / SAUTHEMPTONA", -38277, 15617, 21.8],
    ["SAUTHEMPTONA / ROCKFORD", -23850, 38538, 90.0],
    ["ROCKFORD / CYPRUS", 1863, 42377, 90.0],
    ["SAINT BARTH / CYPRUS", 23038, 18991, -15.3],
    ["IZOLIRANI / SAINT BARTH", 26529, 4448, 45.7],
    ["PERTH / IZOLIRANI", 37698, -12655, -30.1],
    ["IZOLIRANI / CYPRUS", 41654, 20736, 11.9],
    ["PERTH / SAINT BARTH", 13847, -10677, 71.0],
]


def discord_cfg():
    cfg = {
        "client_id": os.environ.get("DISCORD_CLIENT_ID", "").strip(),
        "client_secret": os.environ.get("DISCORD_CLIENT_SECRET", "").strip(),
        "redirect_uri": os.environ.get("DISCORD_REDIRECT_URI", "").strip(),
        "guild_id": os.environ.get("DISCORD_GUILD_ID", "").strip(),
        "bot_token": os.environ.get("DISCORD_BOT_TOKEN", "").strip(),
        "channel_id": os.environ.get("DISCORD_CHANNEL_ID", "").strip(),
        "plan_hours": os.environ.get("PLAN_HOURS", "").strip(),
    }
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discord.json")
    try:
        with open(ruta, encoding="utf-8") as fh:
            extra = json.load(fh)
        if isinstance(extra, dict):
            for clave in cfg:
                if not cfg[clave] and extra.get(clave):
                    cfg[clave] = str(extra[clave]).strip()
    except (OSError, ValueError):
        pass
    return cfg


_cfg_dc = discord_cfg()
if os.environ.get("SECRET_KEY"):
    app.secret_key = os.environ["SECRET_KEY"]
elif _cfg_dc["client_id"] and _cfg_dc["client_secret"]:
    app.secret_key = hashlib.sha256((_cfg_dc["client_id"] + ":" + _cfg_dc["client_secret"]).encode()).hexdigest()
else:
    app.secret_key = os.urandom(32)

DC_API = "https://discord.com/api/v10"
PLAN_TTL = 8
_planes = {"t": 0.0, "canal_id": "", "canal_nombre": "", "canal_t": 0.0, "msgs": [], "error": ""}
_planes_lock = threading.Lock()


def _dc_headers(token):
    return {"Authorization": "Bot " + token, "Accept": "application/json"}


def _dc_json(r):
    try:
        return r.json()
    except ValueError:
        return {}


def _dc_error(r):
    datos = _dc_json(r)
    if isinstance(datos, dict) and datos.get("message"):
        return str(datos["message"])
    return "HTTP %d" % r.status_code


def _ts_discord(texto):
    try:
        return datetime.datetime.fromisoformat(str(texto).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _texto_mensaje(m):
    partes = []
    if m.get("content"):
        partes.append(str(m["content"]))
    for e in m.get("embeds") or []:
        if not isinstance(e, dict):
            continue
        for clave in ("title", "description"):
            if e.get(clave):
                partes.append(str(e[clave]))
        for f in e.get("fields") or []:
            if isinstance(f, dict):
                partes.append(str(f.get("name", "")) + " " + str(f.get("value", "")))
    return "\n".join(p for p in partes if p).strip()


def _canal_planes(cfg, token):
    ahora = time.time()
    with _planes_lock:
        cid_cache, cnombre_cache, ct = _planes["canal_id"], _planes["canal_nombre"], _planes["canal_t"]
    if cfg["channel_id"]:
        cid = cfg["channel_id"]
        if cid_cache == cid and cnombre_cache and ahora - ct < 600:
            return cid, cnombre_cache
        try:
            r = requests.get(DC_API + "/channels/" + cid, headers=_dc_headers(token), timeout=15)
            datos = _dc_json(r)
            nombre = str(datos.get("name", "")) if r.status_code == 200 and isinstance(datos, dict) else ""
        except (requests.RequestException, ValueError):
            nombre = ""
        if nombre:
            with _planes_lock:
                _planes.update({"canal_id": cid, "canal_nombre": nombre, "canal_t": ahora})
        return cid, nombre
    if cid_cache and ahora - ct < 600:
        return cid_cache, cnombre_cache
    if not cfg["guild_id"]:
        raise ValueError("guild_id is not set in discord.json")
    r = requests.get(DC_API + "/guilds/" + cfg["guild_id"] + "/channels", headers=_dc_headers(token), timeout=15)
    if r.status_code != 200:
        raise ValueError(_dc_error(r))
    canales = _dc_json(r)
    mejor = None
    for ch in canales if isinstance(canales, list) else []:
        if not isinstance(ch, dict) or ch.get("type") not in (0, 5):
            continue
        nombre = str(ch.get("name", ""))
        norm = re.sub(r"[^a-z0-9]+", "", nombre.lower())
        if "flightplan" in norm or ("flight" in norm and "plan" in norm):
            puntaje = 2 if re.search(r"flight[-_ ]?plans?$", nombre.lower().strip()) else 1
            if mejor is None or puntaje > mejor[0]:
                mejor = (puntaje, str(ch.get("id", "")), nombre)
    if not mejor:
        raise ValueError("no flight plan channel found in the ATC24 server")
    with _planes_lock:
        _planes.update({"canal_id": mejor[1], "canal_nombre": mejor[2], "canal_t": ahora})
    return mejor[1], mejor[2]


def _plan_horas(cfg):
    try:
        return max(1, min(168, int(cfg.get("plan_hours") or 24)))
    except (TypeError, ValueError):
        return 24


def mensajes_planes(cfg):
    ahora = time.time()
    if not cfg["bot_token"]:
        return [], "", "off", ""
    with _planes_lock:
        if ahora - _planes["t"] < (30 if _planes["error"] else PLAN_TTL):
            return list(_planes["msgs"]), _planes["canal_nombre"], ("error" if _planes["error"] else "ok"), _planes["error"]
    try:
        cid, cnombre = _canal_planes(cfg, cfg["bot_token"])
        r = requests.get(DC_API + "/channels/" + cid + "/messages?limit=50", headers=_dc_headers(cfg["bot_token"]), timeout=15)
        if r.status_code != 200:
            raise ValueError(_dc_error(r))
        crudos = _dc_json(r)
        limite = time.time() - _plan_horas(cfg) * 3600
        msgs = []
        for m in crudos if isinstance(crudos, list) else []:
            if not isinstance(m, dict):
                continue
            texto = _texto_mensaje(m)
            if not texto:
                continue
            ts = _ts_discord(m.get("timestamp"))
            if ts and ts < limite:
                continue
            autor = m.get("author") or {}
            nombre_autor = autor.get("global_name") or autor.get("username") or "Discord"
            msgs.append({"author": str(nombre_autor)[:40], "ts": ts, "text": texto[:600]})
    except (requests.RequestException, ValueError) as exc:
        with _planes_lock:
            _planes["t"] = time.time()
            _planes["error"] = str(exc)
        return [], "", "error", str(exc)
    with _planes_lock:
        _planes.update({"t": time.time(), "msgs": msgs, "error": ""})
    return list(msgs), cnombre, "ok", ""


def _patron_nombre(nombre):
    partes = [p for p in re.split(r"[^A-Za-z0-9]+", str(nombre)) if p]
    if not partes:
        return None
    return re.compile(r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]{0,3}".join(re.escape(p) for p in partes) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def _planes_activos(acft, msgs):
    if not isinstance(acft, dict) or not msgs:
        return {}
    res = {}
    for call, a in acft.items():
        if not isinstance(a, dict):
            continue
        patrones = []
        for campo in (call, a.get("playerName")):
            if not campo:
                continue
            if campo is not call and len(str(campo).strip()) < 5:
                continue
            p = _patron_nombre(campo)
            if p:
                patrones.append(p)
        for m in msgs:
            if any(p.search(m["text"]) for p in patrones):
                res[call] = {"author": m["author"], "ts": m["ts"], "text": m["text"]}
                break
    return res


WS24 = "wss://24data.ptfs.app/wss"
WS24_PLAN_TTL = 6 * 3600
WS24_PLANES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "planes24.json")
_ws24 = {
    "iniciado": False,
    "conectado": False,
    "error": "",
    "acft": {},
    "acft_t": 0.0,
    "planes": {},
}
_ws24_lock = threading.Lock()


def _norm_id(valor):
    return re.sub(r"[^a-z0-9]+", "", str(valor or "").lower())


def _ws24_persistir(planes):
    try:
        tmp = WS24_PLANES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"planes": planes}, fh)
        os.replace(tmp, WS24_PLANES_FILE)
    except OSError:
        pass


def _ws24_cargar():
    try:
        with open(WS24_PLANES_FILE, encoding="utf-8") as fh:
            datos = json.load(fh)
    except (OSError, ValueError):
        return
    planes = datos.get("planes") if isinstance(datos, dict) else None
    if not isinstance(planes, dict):
        return
    campos = ("robloxName", "callsign", "realcallsign", "aircraft", "flightrules", "departing", "arriving", "route", "flightlevel", "_ts")
    ahora = time.time()
    with _ws24_lock:
        for k, p in planes.items():
            if not isinstance(p, dict):
                continue
            ts = p.get("_ts")
            if not isinstance(ts, (int, float)) or ahora - ts > WS24_PLAN_TTL:
                continue
            _ws24["planes"][str(k)] = {kk: p[kk] for kk in campos if kk in p}


def _ws24_guardar_plan(d, ahora):
    campos = ("robloxName", "callsign", "realcallsign", "aircraft", "flightrules", "departing", "arriving", "route", "flightlevel")
    plan = {k: str(d.get(k)).strip() for k in campos if d.get(k) not in (None, "")}
    clave = "|".join(x for x in (plan.get("robloxName", "").lower(), (plan.get("realcallsign") or plan.get("callsign") or "").lower()) if x)
    if not clave:
        return
    plan["_ts"] = ahora
    planes = _ws24["planes"]
    planes[clave] = plan
    for k, p in list(planes.items()):
        if ahora - p.get("_ts", 0) > WS24_PLAN_TTL:
            planes.pop(k, None)
    _ws24_persistir(planes)


def _ws24_hilo():
    espera = 2
    while True:
        ws = None
        try:
            ws = websocket.create_connection(WS24, timeout=15, suppress_origin=True)
            ws.settimeout(5)
            with _ws24_lock:
                _ws24["conectado"] = True
                _ws24["error"] = ""
            espera = 2
            ultimo_rx = time.time()
            ultimo_ping = 0.0
            while True:
                try:
                    crudo = ws.recv()
                except websocket.WebSocketTimeoutException:
                    crudo = ""
                ahora = time.time()
                if crudo:
                    ultimo_rx = ahora
                    try:
                        m = json.loads(crudo)
                    except ValueError:
                        m = None
                    if isinstance(m, dict):
                        t, d = m.get("t"), m.get("d")
                        if t == "ACFT_DATA" and isinstance(d, dict):
                            with _ws24_lock:
                                _ws24["acft"] = d
                                _ws24["acft_t"] = ahora
                        elif t == "FLIGHT_PLAN" and isinstance(d, dict):
                            with _ws24_lock:
                                _ws24_guardar_plan(d, ahora)
                if ahora - ultimo_rx > 35:
                    raise websocket.WebSocketTimeoutException("no data for 35 s")
                if ahora - ultimo_ping >= 15:
                    ws.send(json.dumps({"t": "PING"}))
                    ultimo_ping = ahora
        except Exception as exc:
            with _ws24_lock:
                _ws24["conectado"] = False
                _ws24["error"] = (str(exc)[:160] or exc.__class__.__name__)
        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass
        time.sleep(espera)
        espera = min(espera * 2, 30)


def _ws24_asegurar():
    if websocket is None:
        with _ws24_lock:
            _ws24["error"] = "websocket-client is not installed (pip install websocket-client)"
        return
    with _ws24_lock:
        if _ws24["iniciado"]:
            return
        _ws24["iniciado"] = True
    _ws24_cargar()
    threading.Thread(target=_ws24_hilo, name="ws24", daemon=True).start()


def _ws24_acft():
    with _ws24_lock:
        if _ws24["acft"] and time.time() - _ws24["acft_t"] < 12:
            return _ws24["acft"]
    return None


def _ws24_activo():
    with _ws24_lock:
        return bool(_ws24["conectado"] or (_ws24["acft"] and time.time() - _ws24["acft_t"] < 12))


def _texto_plan_ws(p):
    lineas = []
    cab = [p[k] for k in ("flightrules", "aircraft") if p.get(k)]
    if cab:
        lineas.append(" · ".join(cab))
    ruta = (p.get("departing") or "????") + " → " + (p.get("arriving") or "????")
    fl = p.get("flightlevel")
    if fl:
        ruta += " · " + ("FL" + fl if fl.isdigit() else fl)
    lineas.append(ruta)
    if p.get("callsign"):
        lineas.append("Callsign: " + p["callsign"])
    if p.get("route"):
        lineas.append("Route: " + p["route"])
    return "\n".join(lineas)


def _planes_ws(acft, planes):
    if not isinstance(acft, dict) or not planes:
        return {}
    ahora = time.time()
    res = {}
    for call, a in acft.items():
        if not isinstance(a, dict):
            continue
        call_l = str(call).strip().lower()
        pn = str(a.get("playerName") or "").strip().lower()
        ncall = _norm_id(call)
        npn = _norm_id(pn)
        if len(ncall) < 4:
            ncall = ""
        if len(npn) < 4:
            npn = ""
        mejor = None
        for p in planes:
            if ahora - p.get("_ts", 0) > WS24_PLAN_TTL:
                continue
            cs = str(p.get("callsign") or "").strip().lower()
            rc = str(p.get("realcallsign") or "").strip().lower()
            rn = str(p.get("robloxName") or "").strip().lower()
            if (call_l and call_l in (cs, rc)) or (pn and pn == rn):
                coincide = True
            elif ncall and ncall in (_norm_id(cs), _norm_id(rc)):
                coincide = True
            elif npn and npn == _norm_id(rn):
                coincide = True
            else:
                coincide = False
            if coincide and (mejor is None or p.get("_ts", 0) > mejor.get("_ts", 0)):
                mejor = p
        if mejor:
            res[call] = {
                "author": mejor.get("robloxName") or "Roblox",
                "ts": mejor.get("_ts", 0),
                "callsign": mejor.get("callsign") or "",
                "aircraft": mejor.get("aircraft") or "",
                "rules": mejor.get("flightrules") or "",
                "from": mejor.get("departing") or "",
                "to": mejor.get("arriving") or "",
                "level": mejor.get("flightlevel") or "",
                "route": mejor.get("route") or "",
                "text": _texto_plan_ws(mejor),
            }
    return res


_cache = {}
_cache_lock = threading.Lock()


def consultar(ruta):
    ttl = TTL.get(ruta, 6)
    with _cache_lock:
        viejo = _cache.get(ruta)
        if viejo and time.time() - viejo[0] < ttl:
            return viejo[1]
        try:
            r = requests.get(API + ruta, timeout=10)
            r.raise_for_status()
            datos = r.json()
        except (requests.RequestException, ValueError) as error:
            print("Error:", error)
            return viejo[1] if viejo else None
        _cache[ruta] = (time.time(), datos)
        return datos


_aero = {"t": 0.0, "intento": 0.0, "airports": [], "nav": {}, "fixes": {}, "proc": {}, "world": {}}
_aero_lock = threading.Lock()
_red_cache = {}
_rutas_cache = {}
_rutas_lock = threading.Lock()


def _bloque(texto, marca, abre, cierra):
    i = texto.index(marca)
    j = texto.index(abre, i)
    nivel = 0
    en_texto = False
    escape = False
    for k in range(j, len(texto)):
        c = texto[k]
        if en_texto:
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                en_texto = False
        elif c == '"':
            en_texto = True
        elif c == abre:
            nivel += 1
        elif c == cierra:
            nivel -= 1
            if nivel == 0:
                return texto[j:k + 1]
    raise ValueError(marca)


def _procedimientos(texto):
    bruto = _bloque(texto, "const NAV_PROCEDURES", "{", "}")
    bruto = re.sub(
        r'([{,])\s*([A-Za-z_][A-Za-z0-9_]*)\s*:',
        lambda m: m.group(1) + '"' + m.group(2) + '":',
        bruto,
    )
    bruto = re.sub(r",(\s*[}\]])", r"\1", bruto)
    return json.loads(bruto)


def _carta_proc(cartas, categoria, nombre):
    if not nombre:
        return None
    palabras = nombre.upper().split()

    def simple(palabra):
        return re.sub(r"(.)\1+", r"\1", palabra)

    for exacto in (True, False):
        for carta in cartas or []:
            if carta.get("category") != categoria:
                continue
            titulo = carta.get("title", "").upper().split()[: len(palabras)]
            if exacto and titulo == palabras:
                return carta
            if not exacto and [simple(p) for p in titulo] == [simple(p) for p in palabras]:
                return carta
    return None


def _drive_id(link):
    if not link or "drive.google.com" not in link:
        return None
    m = re.search(r"/d/([A-Za-z0-9_-]+)", link) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", link)
    return m.group(1) if m else None


def _img_carta(link):
    did = _drive_id(link)
    return f"https://lh3.googleusercontent.com/d/{did}" if did else ""


_DRIVE_UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
}
_DRIVE_CATEGORIA = {
    "Approach": "APP",
    "Reference": "REF",
    "SID": "SID",
    "STAR": "STAR",
    "Taxi": "TAXI",
    "SIDs": "SID",
    "STARs": "STAR",
}
_DRIVE_SOP = [
    ("rockford", "IRFD", "SOP", "ROCKFORD SOP"),
    ("grindavik", "IGRV", "SOP", "GRINDAVIK SOP"),
    ("larnaca", "ILAR", "SOP", "LARNACA SOP"),
    ("per-zlr", "IPPH", "LOA", "PER-ZLR LOA"),
    ("perth", "IPPH", "SOP", "PERTH SOP"),
    ("tokyo", "ITKO", "SOP", "TOKYO SOP"),
    ("keflavik", "IKFL", "SOP", "KEFLAVIK SOP"),
]


def _drive_entradas(fid):
    r = requests.get("https://drive.google.com/embeddedfolderview", params={"id": fid}, headers=_DRIVE_UA, timeout=15)
    r.raise_for_status()
    salida = []
    for m in re.finditer(r'<div class="flip-entry" id="entry-([^"]+)"(.*?)(?=<div class="flip-entry" id="entry-|\Z)', r.text, re.S):
        bloque = m.group(2)
        titulo = re.search(r'flip-entry-title">(.*?)</div>', bloque, re.S)
        if not titulo:
            continue
        href = re.search(r'<a href="([^"]+)"', bloque)
        href = html.unescape(href.group(1)) if href else ""
        salida.append({
            "id": m.group(1),
            "nombre": html.unescape(re.sub(r"<[^>]+>", "", titulo.group(1))).strip(),
            "carpeta": "/drive/folders/" in href,
            "doc": "docs.google.com/" in href,
        })
    return salida


def _drive_link(fid):
    return f"https://drive.google.com/file/d/{fid}/view?usp=drive_link"


def _drive_orden(texto):
    return re.sub(r"\d+", lambda m: m.group(0).zfill(4), texto)


def _drive_carta(icao, categoria, entrada):
    base, ext = os.path.splitext(entrada["nombre"])
    base = base.replace("\\", "").strip()
    ext = ext.lower().lstrip(".")
    if ext and ext not in ("png", "pdf", "jpg", "jpeg", "webp"):
        return None
    m = re.match(r"^(\d+-\w+)\s+(.+)$", base)
    if m:
        cid, titulo = m.group(1), m.group(2).strip().upper()
    elif re.search(r"\b(SOP|LOA)\b", base.upper()):
        cid = "LOA" if re.search(r"\bLOA\b", base.upper()) else "SOP"
        ciudad = re.split(r"\s+(?:ATCT|SOP|LOA)\b", base.upper())[0].strip()
        titulo = f"{ciudad} {cid}".strip()
        categoria = "REF"
    else:
        return None
    if titulo.startswith(icao + " "):
        titulo = titulo[len(icao) + 1:]
    return {"id": cid, "title": titulo, "category": categoria, "link": _drive_link(entrada["id"]), "ext": ext}


def _drive_catalogo():
    raiz = _drive_entradas(DRIVE_CARPETA)
    aeropuertos = {}
    for e in raiz:
        if e["carpeta"] and re.fullmatch(r"[A-Z]{4}", e["nombre"]):
            aeropuertos[e["nombre"]] = {
                "icao": e["nombre"],
                "name": NOMBRES_DISCORD.get(e["nombre"], e["nombre"]),
                "folder": e["id"],
                "charts": [],
            }
    carpetas = {e["nombre"]: e["id"] for e in raiz if e["carpeta"]}
    with ThreadPoolExecutor(max_workers=8) as ex:
        hijos = dict(zip(carpetas, ex.map(lambda n: _drive_entradas(carpetas[n]), list(carpetas))))
    tareas = []
    for nombre, lista in hijos.items():
        if nombre in aeropuertos:
            for h in lista:
                if h["carpeta"] and "OBSOLETE" not in h["nombre"].upper() and h["nombre"] in _DRIVE_CATEGORIA:
                    tareas.append((nombre, _DRIVE_CATEGORIA[h["nombre"]], h["id"]))
        elif nombre == "ITKO New Charts":
            for h in lista:
                if h["carpeta"] and h["nombre"] in _DRIVE_CATEGORIA:
                    tareas.append(("ITKO", _DRIVE_CATEGORIA[h["nombre"]], h["id"]))
    with ThreadPoolExecutor(max_workers=8) as ex:
        resultados = list(ex.map(lambda t: _drive_entradas(t[2]), tareas))
    for (icao, categoria, _fid), lista in zip(tareas, resultados):
        for h in lista:
            if h["carpeta"] or h["doc"]:
                continue
            carta = _drive_carta(icao, categoria, h)
            if carta:
                aeropuertos[icao]["charts"].append(carta)
    for h in hijos.get("SOPs", []):
        if h["carpeta"] or h["doc"]:
            continue
        bajo = h["nombre"].lower()
        for clave, icao, cid, titulo in _DRIVE_SOP:
            if clave not in bajo or icao not in aeropuertos:
                continue
            _, ext = os.path.splitext(h["nombre"])
            ext = ext.lower().lstrip(".") or "pdf"
            existente = any(c["id"] == cid and c["title"] == titulo for c in aeropuertos[icao]["charts"])
            if not existente:
                aeropuertos[icao]["charts"].append({"id": cid, "title": titulo, "category": "REF", "link": _drive_link(h["id"]), "ext": ext})
            break
    for h in hijos.get("VFR Sectionals (FAA style)", []):
        if h["carpeta"] or h["doc"]:
            continue
        m = re.match(r"^([A-Z]{4})\b", h["nombre"])
        if m and m.group(1) in aeropuertos:
            _, ext = os.path.splitext(h["nombre"])
            aeropuertos[m.group(1)]["charts"].append({
                "id": "VFR",
                "title": f"{m.group(1)} VFR SECTIONAL",
                "category": "VFR",
                "link": _drive_link(h["id"]),
                "ext": ext.lower().lstrip(".") or "pdf",
            })
    orden = {c: i for i, (c, _) in enumerate(CATEGORIAS)}
    for a in aeropuertos.values():
        a["charts"].sort(key=lambda c: (orden.get(c["category"], 99), _drive_orden(c["id"])))
    if not aeropuertos:
        raise ValueError("Drive sin carpetas de aeropuertos")
    return [aeropuertos[k] for k in sorted(aeropuertos)]


def _drive_cache_ruta():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "drive24.json")


def _drive_cache_leer():
    try:
        with open(_drive_cache_ruta(), encoding="utf-8") as fh:
            datos = json.load(fh)
        return datos if isinstance(datos, list) and datos else []
    except (OSError, ValueError):
        return []


def _drive_cache_guardar(catalogo):
    ruta = _drive_cache_ruta()
    try:
        with open(ruta + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(catalogo, fh, ensure_ascii=False)
        os.replace(ruta + ".tmp", ruta)
    except OSError:
        pass


def aeronav():
    with _aero_lock:
        ahora = time.time()
        if _aero["airports"] and ahora - _aero["t"] < 6 * 3600:
            return _aero
        if ahora - _aero["intento"] < 60:
            return _aero
        _aero["intento"] = ahora
        try:
            aeropuertos = _drive_catalogo()
            _drive_cache_guardar(aeropuertos)
        except (requests.RequestException, ValueError, KeyError) as error:
            print("Error Google Drive:", error)
            aeropuertos = _drive_cache_leer() or _aero["airports"]
        try:
            nav = requests.get(AERONAV + "/js/navdata.js", timeout=15)
            nav.raise_for_status()
            texto = nav.text
            try:
                procs = _procedimientos(texto)
            except (ValueError, KeyError):
                procs = {}
            mundo = {}
            try:
                indice = requests.get(AERONAV + "/assets/world/tiles.json", timeout=15)
                indice.raise_for_status()
                mundo = indice.json()
            except (requests.RequestException, ValueError):
                mundo = _aero["world"]
            _aero.update(
                t=ahora,
                airports=aeropuertos,
                nav={**json.loads(_bloque(texto, "const NAV_AIRPORTS", "{", "}")), **AEROPUERTOS_EXTRA},
                fixes=json.loads(_bloque(texto, "const NAV_FIXES", "{", "}")),
                proc=procs,
                world=mundo,
            )
            with _rutas_lock:
                _red_cache.clear()
                _rutas_cache.clear()
        except (requests.RequestException, ValueError) as error:
            print("Error AeroNav:", error)
        return _aero


CATEGORIAS = [
    ("SID", "Departures (SID)"),
    ("STAR", "Arrivals (STAR)"),
    ("APP", "Approaches (APP)"),
    ("TAXI", "Ground (TAXI)"),
    ("REF", "Reference (REF)"),
    ("VFR", "VFR sectionals"),
]

NOMBRES_DISCORD = {
    "IRFD": "Greater Rockford",
    "IPPH": "Perth",
    "IZOL": "Izolirani",
    "ITKO": "Tokyo",
    "ILAR": "Larnaca",
    "IIAB": "McConnell AFB",
    "IKFL": "Keflavik",
    "IGRV": "Grindavik",
    "IPAP": "Paphos",
    "ISAU": "Sauthemptona",
    "IMLR": "Mellor",
    "IBTH": "Saint Barth\u00e9lemy",
    "IDCS": "Saba",
    "ITRC": "Training Centre",
    "ILKL": "Lukla",
    "IJAF": "Al Najaf",
    "IGAR": "Airbase Garry",
    "ISCM": "RAF Scampton",
    "IHEN": "Hentsridge Airfield",
    "ISKP": "Skopelos",
    "IBLT": "Boltic Airfield",
    "IBAR": "Barra",
    "ITEY": "Pingeyri",
    "IBRD": "Bird Island",
    "IUFO": "UFO Base",
}


def distancia_nm(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1]) / STUDS_PER_NM


def _cruzan(a, b, c, d):
    def lado(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1, o2 = lado(a, b, c), lado(a, b, d)
    o3, o4 = lado(c, d, a), lado(c, d, b)
    return ((o1 > 0 and o2 < 0) or (o1 < 0 and o2 > 0)) and ((o3 > 0 and o4 < 0) or (o3 < 0 and o4 > 0))


def _sin_cruces(a, b):
    for linea in SECTORES_AIRE:
        for c, d in zip(linea, linea[1:]):
            if _cruzan(a, b, c, d):
                return False
    return True


def espacio_de(codigo):
    for nombre, codigos in AIRSPACE_AIRPORTS.items():
        if codigo in codigos:
            return nombre
    return ""


def mismo_espacio_aire(origen, destino, a, b):
    eo = espacio_de(origen)
    ed = espacio_de(destino)
    if eo and ed:
        return eo == ed
    return _sin_cruces(a, b)


def formato_ete(minutos):
    minutos = int(round(minutos))
    if minutos >= 60:
        return f"{minutos // 60} h {minutos % 60:02d} min"
    return f"{minutos} min"


def _codigo(nombre):
    return re.sub(r"\s+", "", nombre)


def _aleatorio(semilla):
    def a_u(x):
        return x & 0xFFFFFFFF

    def a_i(x):
        x &= 0xFFFFFFFF
        return x - 0x100000000 if x >= 0x80000000 else x

    estado = semilla & 0xFFFFFFFF

    def rand():
        nonlocal estado
        estado = (estado + 0x6D2B79F5) & 0xFFFFFFFF
        t = estado
        t = a_u(a_i(t ^ (t >> 15)) * a_i(t | 1))
        t = a_u(t ^ a_u(t + a_u(a_i(t ^ (t >> 7)) * a_i(t | 61))))
        return (t ^ (t >> 14)) / 4294967296

    return rand


def _lista_proc(proc, fixes, icao, tipo):
    lista = []
    for item in (proc.get(icao) or {}).get(tipo) or []:
        nombre, puntos = item[0], item[1]
        lista.append({"name": nombre, "fixes": [f for f in puntos if f in fixes]})
    return lista


def _puertas(p):
    propias = [f for f in p["fixes"] if p["name"].startswith(f + " ")]
    return propias or p["fixes"]


def _red_ruta(origen, destino, nav, fixes, proc):
    clave = (origen, destino)
    with _rutas_lock:
        if clave in _red_cache:
            return _red_cache[clave]
    vistos = set()
    nodos = []
    for nombre, pos in fixes.items():
        marca = f"{pos[0]},{pos[1]}"
        if len(nombre) < 4 or marca in vistos:
            continue
        vistos.add(marca)
        nodos.append((nombre, pos))

    def span(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    indice = {nombre: i for i, (nombre, _) in enumerate(nodos)}
    enlaces = [dict() for _ in nodos]
    for i, (_, pi) in enumerate(nodos):
        cerca = sorted(
            ((span(pi, pj), j) for j, (_, pj) in enumerate(nodos) if j != i),
            key=lambda x: x[0],
        )[:6]
        for largo, j in cerca:
            enlaces[i][j] = largo
            enlaces[j][i] = largo

    def acceso(icao, tipo):
        pos = nav[icao]
        nombradas = set()
        for p in _lista_proc(proc, fixes, icao, tipo):
            for f in _puertas(p):
                if f in indice:
                    nombradas.add(f)
        if nombradas:
            return {indice[f]: span(pos, nodos[indice[f]][1]) for f in nombradas}
        cercanos = sorted(((span(pos, pos_i), i) for i, (_, pos_i) in enumerate(nodos)), key=lambda x: x[0])[:5]
        return {i: largo for largo, i in cercanos}

    net = {
        "nodos": nodos,
        "enlaces": enlaces,
        "salidas": acceso(origen, "SID"),
        "entradas": acceso(destino, "STAR"),
    }
    with _rutas_lock:
        _red_cache[clave] = net
    return net


def _dijkstra(net, coste):
    enlaces = net["enlaces"]
    n = len(net["nodos"])
    best = [math.inf] * n
    prev = [-1] * n
    cola = []
    for i, largo in net["salidas"].items():
        valor = coste(-1, i, largo)
        if valor < best[i]:
            best[i] = valor
            heapq.heappush(cola, (valor, i))
    while cola:
        d, en = heapq.heappop(cola)
        if d > best[en]:
            continue
        for siguiente, largo in enlaces[en].items():
            total = d + coste(en, siguiente, largo)
            if total < best[siguiente]:
                best[siguiente] = total
                prev[siguiente] = en
                heapq.heappush(cola, (total, siguiente))
    fin = -1
    total = math.inf
    for i, largo in net["entradas"].items():
        valor = best[i] + coste(i, -2, largo)
        if valor < total:
            total = valor
            fin = i
    if fin < 0 or best[fin] == math.inf:
        return None
    camino = []
    i = fin
    while i >= 0:
        camino.append(i)
        i = prev[i]
    camino.reverse()
    return camino


def _tidy(puntos, nombres):
    mantener = [0]
    for i in range(1, len(puntos) - 1):
        a = puntos[mantener[-1]]
        b = puntos[i]
        c = puntos[i + 1]
        giro = abs(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]))
        doblez = min(giro, math.pi * 2 - giro)
        if doblez > 0.12 or i == 1 or i == len(puntos) - 2:
            mantener.append(i)
    mantener.append(len(puntos) - 1)
    return {
        "points": [puntos[i] for i in mantener],
        "names": [nombres[i - 1] for i in mantener[1:-1]],
    }


def _cerca(p, linea):
    mejor = math.inf
    for i in range(1, len(linea)):
        x1, y1 = linea[i - 1]
        x2, y2 = linea[i]
        dx, dy = x2 - x1, y2 - y1
        den = dx * dx + dy * dy or 1
        t = max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / den))
        mejor = min(mejor, math.hypot(p[0] - x1 - t * dx, p[1] - y1 - t * dy))
    return mejor


def _separacion(a, b):
    total = 0.0
    muestras = 0
    for i in range(1, len(a)):
        for paso in range(6):
            t = paso / 6
            p = [
                a[i - 1][0] + (a[i][0] - a[i - 1][0]) * t,
                a[i - 1][1] + (a[i][1] - a[i - 1][1]) * t,
            ]
            total += _cerca(p, b)
            muestras += 1
    return total / (muestras or 1)


def generar_rutas(origen, destino, semilla, nav, fixes, proc):
    inicio = nav.get(origen)
    fin = nav.get(destino)
    if not inicio or not fin or origen == destino:
        return []
    clave = (origen, destino, semilla)
    with _rutas_lock:
        if clave in _rutas_cache:
            return _rutas_cache[clave]
    net = _red_ruta(origen, destino, nav, fixes, proc)
    nodos, enlaces = net["nodos"], net["enlaces"]
    rand = _aleatorio(semilla * 7919 + ord(origen[1]) * 131 + ord(destino[2]))

    def directa_nm(a, b):
        return distancia_nm(a, b)

    def medir(puntos):
        return sum(directa_nm(puntos[i - 1], puntos[i]) for i in range(1, len(puntos)))

    wear = {}
    encontradas = {}
    for ronda in range(36):
        ruido = {}

        def coste(a, b, largo, ronda=ronda, ruido=ruido):
            k = f"{a}>{b}"
            if k not in ruido:
                ruido[k] = 1 + rand() * 0.5 if (ronda or semilla > 1) else 1
            return (largo + 900) * ruido[k] * wear.get(k, 1)

        camino = _dijkstra(net, coste)
        if camino is None:
            break
        cadena = [-1] + camino + [-2]
        for i in range(1, len(cadena)):
            k = f"{cadena[i - 1]}>{cadena[i]}"
            wear[k] = wear.get(k, 1) * 1.25
        tidy = _tidy(
            [inicio] + [nodos[i][1] for i in camino] + [fin],
            [nodos[i][0] for i in camino],
        )
        forma = " ".join(tidy["names"])
        if forma not in encontradas:
            encontradas[forma] = {
                "names": tidy["names"],
                "points": tidy["points"],
                "distance": medir(tidy["points"]),
            }
    directa = {"names": [], "points": [inicio, fin], "distance": directa_nm(inicio, fin)}
    todas = sorted(encontradas.values(), key=lambda o: o["distance"])
    cerca = [o for o in todas if o["distance"] <= directa["distance"] * 1.5]
    pool = cerca if cerca else todas[:3]
    elegidas = []
    if pool:
        indice = math.floor(rand() * min(3, len(pool))) if semilla > 1 else 0
        elegidas.append(pool.pop(indice))
    while len(elegidas) < 5 and pool:
        mejor = 0
        puntaje = -1
        for i, opcion in enumerate(pool):
            aparte = min(_separacion(opcion["points"], otra["points"]) for otra in elegidas)
            valor = aparte / (opcion["distance"] / directa["distance"])
            if valor > puntaje:
                puntaje = valor
                mejor = i
        if puntaje < 400:
            break
        elegidas.append(pool.pop(mejor))

    def etiqueta(tipo, icao, fix):
        for p in _lista_proc(proc, fixes, icao, tipo):
            if fix in _puertas(p):
                return p
        return None

    resultado = []
    for opcion in sorted(elegidas or [directa], key=lambda o: o["distance"]):
        nombres = opcion["names"]
        sid = etiqueta("SID", origen, nombres[0]) if nombres else None
        star = etiqueta("STAR", destino, nombres[-1]) if nombres else None
        if nombres:
            via = " → ".join(x["name"] for x in (sid, star) if x) or f"via {nombres[0]}"
        else:
            via = "Direct"
        texto = " ".join(
            x
            for x in (
                origen,
                _codigo(sid["name"]) if sid else "",
                " ".join(nombres) or "DCT",
                _codigo(star["name"]) if star else "",
                destino,
            )
            if x
        )
        resultado.append({
            "names": nombres,
            "points": opcion["points"],
            "distance": opcion["distance"],
            "sid": sid["name"] if sid else "",
            "star": star["name"] if star else "",
            "via": via,
            "text": texto,
        })
    with _rutas_lock:
        _rutas_cache[clave] = resultado
    return resultado


def comando_discord(plan):
    interior = plan["ruta"].split(" ")[1:-1]
    partes = [
        ("ingamecallsign", plan["callsign"]),
        ("callsign", plan["callsign"]),
        ("aircraft", plan["avion"]),
        ("flightrules", plan["reglas"]),
        ("departing", NOMBRES_DISCORD.get(plan["origen"], plan["origen"])),
        ("arriving", NOMBRES_DISCORD.get(plan["destino"], plan["destino"])),
        ("flightlevel", plan["fl"]),
        ("route", " ".join(interior) or "DCT"),
    ]
    return "/createflightplan " + " ".join(f"{k}:{v}" for k, v in partes if v)


def url_vuelo(plan, **cambios):
    datos = {
        "callsign": plan.get("callsign", ""),
        "avion": plan.get("avion", ""),
        "origen": plan.get("origen", ""),
        "destino": plan.get("destino", ""),
        "nivel": plan.get("nivel", ""),
        "reglas": plan.get("reglas", "IFR"),
        "velocidad": plan.get("velocidad", ""),
        "semilla": plan.get("semilla", 1),
        "opcion": plan.get("opcion", 0),
    }
    datos.update(cambios)
    return "/app?" + urlencode(datos)


PAGINA = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>24Brief · Flight briefing for ATC24</title>
<link rel="icon" type="image/png" href="/logo.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300..900&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
  :root {
    --paper: #f4eddc;
    --paper2: #fbf7ec;
    --paper3: #e9dfc6;
    --ink: #15213b;
    --ink2: #3c4a68;
    --muted: #6d6654;
    --line: #cdbf9f;
    --magenta: #c2185b;
    --magenta-h: #e11d6c;
    --magenta-fill: #c2185b;
    --magenta-fill-h: #e11d6c;
    --sky: #0b6a8f;
    --surface: #fffdf6;
    --header-bg: rgba(244, 237, 220, .9);
    --grid: rgba(21, 33, 59, .05);
    --placeholder: #a79e88;
    --shadow-card: rgba(21, 33, 59, .12);
    --shadow-soft: rgba(21, 33, 59, .16);
    --shadow-map: rgba(21, 33, 59, .18);
    --magenta-soft: rgba(194, 24, 91, .07);
    --magenta-line: rgba(194, 24, 91, .55);
    --magenta-ring: rgba(194, 24, 91, .15);
    --danger: #b91c1c;
    --ring: rgba(21, 33, 59, .5);
    --amber: #f6be00;
    --amber-h: #ffd21f;
  }
  html[data-theme="dark"] {
    --paper: #0c1322;
    --paper2: #121b30;
    --paper3: #1d2a45;
    --ink: #efe8d5;
    --ink2: #c2c9dc;
    --muted: #8e97ae;
    --line: #2d3b58;
    --magenta: #f0468a;
    --magenta-h: #ff5c9c;
    --magenta-fill: #d92678;
    --magenta-fill-h: #ec4a90;
    --sky: #5cc8f0;
    --surface: #0f1729;
    --header-bg: rgba(12, 19, 34, .88);
    --grid: rgba(239, 232, 214, .045);
    --placeholder: #566483;
    --shadow-card: rgba(0, 0, 0, .45);
    --shadow-soft: rgba(0, 0, 0, .5);
    --shadow-map: rgba(0, 0, 0, .55);
    --magenta-soft: rgba(240, 70, 138, .14);
    --magenta-line: rgba(240, 70, 138, .6);
    --magenta-ring: rgba(240, 70, 138, .28);
    --danger: #f87171;
    --ring: rgba(239, 232, 214, .45);
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body { margin: 0; background-color: var(--paper); background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px); background-size: 30px 30px; color: var(--ink); font-family: "Outfit", "Segoe UI", system-ui, sans-serif; -webkit-font-smoothing: antialiased; transition: background-color .2s, color .2s; }
  a { color: var(--ink); }
  header { position: sticky; top: 0; z-index: 10; display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; padding: 13px 32px; background: var(--header-bg); backdrop-filter: blur(12px); border-bottom: 2px solid var(--ink); }
  .marca { display: flex; align-items: center; gap: 11px; text-decoration: none; }
  .logo-badge { width: 42px; height: 42px; border-radius: 10px; display: block; background: #fbf7ec; box-shadow: 3px 3px 0 var(--magenta); flex-shrink: 0; }
  .marca-txt { font-size: 24px; font-weight: 800; letter-spacing: -.03em; line-height: 1; color: var(--ink); }
  .marca-txt i { font-style: normal; color: var(--magenta); }
  .marca-txt small { display: block; font-size: 9.5px; font-weight: 700; letter-spacing: .22em; text-transform: uppercase; color: var(--muted); margin-top: 4px; }
  .aero-pill { display: flex; align-items: center; gap: 10px; padding: 6px 14px 6px 7px; border-radius: 10px; background: var(--paper2); border: 1.5px solid var(--ink); color: var(--ink2); text-decoration: none; font-size: 12.5px; font-weight: 600; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s, background .15s, color .15s; }
  .aero-pill img { width: 26px; height: 26px; object-fit: contain; border-radius: 6px; background: #fff; display: block; border: 1px solid var(--line); }
  .aero-pill b { color: var(--ink); font-weight: 700; }
  .aero-pill:hover { background: var(--surface); color: var(--ink); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .header-izq { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
  .header-der { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .dc-pill svg { width: 20px; height: 20px; color: #5865f2; flex-shrink: 0; }
  .dc-pill:hover { border-color: #5865f2; }
  .yo-inicial { width: 26px; height: 26px; border-radius: 6px; background: var(--magenta-fill); color: #fff; display: grid; place-items: center; font-size: 13px; font-weight: 800; flex-shrink: 0; }
  .user-pill:hover { border-color: var(--magenta); }
  .cuenta-mn { position: relative; }
  .avatar-btn { width: 40px; height: 40px; padding: 0; border-radius: 50%; border: 1.5px solid var(--ink); background: var(--paper3); overflow: hidden; cursor: pointer; display: grid; place-items: center; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s; flex-shrink: 0; }
  .avatar-btn:hover { transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .avatar-btn img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .avatar-fb { font-size: 16px; font-weight: 800; color: var(--ink); }
  .cuenta-pop { position: absolute; top: calc(100% + 8px); right: 0; z-index: 40; min-width: 216px; padding: 6px; border-radius: 12px; background: var(--paper2); border: 1.5px solid var(--ink); box-shadow: 4px 4px 0 var(--shadow-card); }
  .cuenta-op { display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px 12px; border: 0; border-radius: 8px; background: transparent; color: var(--ink2); font: inherit; font-size: 13.5px; font-weight: 600; text-decoration: none; cursor: pointer; text-align: left; white-space: nowrap; }
  .cuenta-op svg { width: 18px; height: 18px; flex-shrink: 0; }
  .cuenta-op:hover { background: var(--paper3); color: var(--ink); }
  .cuenta-op.salir { position: relative; margin-top: 6px; color: var(--danger); }
  .cuenta-op.salir::before { content: ""; position: absolute; left: 8px; right: 8px; top: -4px; border-top: 1px dashed var(--line); }
  .cuenta-op.salir:hover { background: var(--paper3); color: var(--danger); }
  .cuenta-fondo { position: fixed; inset: 0; z-index: 60; display: flex; align-items: center; justify-content: center; padding: 20px; background: rgba(12, 19, 34, .55); backdrop-filter: blur(4px); }
  .cuenta-modal { display: flex; width: min(920px, 100%); min-height: 520px; max-height: 90vh; border-radius: 16px; overflow: hidden; background: var(--paper2); color: var(--ink); border: 2px solid var(--ink); box-shadow: 7px 7px 0 var(--shadow-card); }
  .cuenta-lado { width: 236px; flex-shrink: 0; padding: 28px 20px; background: var(--paper3); border-right: 1.5px solid var(--ink); display: flex; flex-direction: column; }
  .cuenta-lado h3 { margin: 0; font-size: 28px; font-weight: 800; letter-spacing: -.03em; color: var(--ink); }
  .cuenta-lado p { margin: 6px 0 26px; font-size: 12.5px; color: var(--muted); line-height: 1.45; }
  .cuenta-tab { display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px; margin-bottom: 4px; border: 1.5px solid transparent; border-radius: 9px; background: transparent; color: var(--ink2); font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; text-align: left; }
  .cuenta-tab svg { width: 18px; height: 18px; flex-shrink: 0; }
  .cuenta-tab:hover { background: var(--surface); color: var(--ink); }
  .cuenta-tab.activo { color: var(--magenta); background: var(--magenta-soft); border-color: var(--magenta-line); }
  .cuenta-panel { position: relative; flex: 1; min-width: 0; padding: 30px 40px 36px; overflow-y: auto; background: var(--paper2); }
  .cuenta-panel h4 { margin: 0 44px 10px 0; padding-bottom: 14px; border-bottom: 2px solid var(--ink); font-size: 22px; font-weight: 800; letter-spacing: -.03em; color: var(--ink); }
  .cuenta-x { position: absolute; top: 16px; right: 18px; width: 34px; height: 34px; border: 1.5px solid transparent; border-radius: 9px; background: transparent; color: var(--muted); font-size: 24px; line-height: 1; cursor: pointer; display: grid; place-items: center; }
  .cuenta-x:hover { background: var(--surface); border-color: var(--ink); color: var(--ink); }
  .cuenta-fila { display: grid; grid-template-columns: 150px minmax(0, 1fr) auto; align-items: center; gap: 14px; padding: 14px 0; min-height: 52px; border-bottom: 1px dashed var(--line); }
  .cuenta-fila:last-child { border-bottom: 0; }
  .cuenta-k { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .12em; text-transform: uppercase; color: var(--muted); }
  .cuenta-v { font-size: 14px; color: var(--ink2); min-width: 0; overflow-wrap: anywhere; line-height: 1.45; }
  .cuenta-v.perfil-v { display: flex; flex-direction: row; align-items: center; gap: 12px; }
  .perfil-v img { width: 46px; height: 46px; border-radius: 50%; object-fit: cover; background: var(--paper3); border: 1.5px solid var(--ink); flex-shrink: 0; display: block; }
  .perfil-v b { font-size: 14.5px; font-weight: 700; color: var(--ink); }
  .cuenta-accion { justify-self: end; font-size: 13.5px; font-weight: 700; color: var(--magenta); text-decoration: none; white-space: nowrap; }
  .cuenta-accion:hover { text-decoration: underline; }
  .cuenta-nota { justify-self: end; font-size: 11.5px; color: var(--muted); text-align: right; max-width: 190px; }
  .cuenta-vacio { font-style: normal; color: var(--muted); }
  .cuenta-v .disc-ico { width: 18px; height: 18px; display: inline-block; vertical-align: -3px; margin-right: 6px; color: #5865f2; }
  .dev-linea { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--muted); }
  .dev-linea + .dev-linea { margin-top: 3px; }
  .dev-punto { width: 22px; height: 15px; border-radius: 3px; background: var(--surface); border: 1.5px solid var(--ink); display: inline-block; flex-shrink: 0; }
  .dev-so { font-size: 14px; font-weight: 700; color: var(--ink); }
  .dev-badge { font-style: normal; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 600; letter-spacing: .1em; text-transform: uppercase; padding: 3px 8px; border-radius: 5px; background: var(--magenta-fill); color: #fff; }
  .cuenta-peligro { color: var(--danger); font-weight: 600; text-decoration: none; }
  .cuenta-peligro:hover { text-decoration: underline; }
  .cuenta-pop[hidden], .cuenta-fondo[hidden], .cuenta-vista[hidden] { display: none; }
  @media (max-width: 680px) {
    .cuenta-modal { flex-direction: column; min-height: 0; }
    .cuenta-lado { width: 100%; padding: 18px 20px 12px; border-right: 0; border-bottom: 1.5px solid var(--ink); }
    .cuenta-lado p { margin-bottom: 12px; }
    .cuenta-panel { padding: 22px 20px 26px; }
    .cuenta-fila { grid-template-columns: 108px minmax(0, 1fr); }
    .cuenta-accion, .cuenta-nota { grid-column: 2; justify-self: start; text-align: left; }
  }
  .tema-btn { display: grid; place-items: center; width: 40px; height: 40px; padding: 0; border-radius: 10px; border: 1.5px solid var(--ink); background: var(--paper2); color: var(--ink); cursor: pointer; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s, background .15s, color .15s; flex-shrink: 0; }
  .tema-btn:hover { background: var(--surface); color: var(--magenta); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .tema-btn svg { width: 20px; height: 20px; display: block; }
  .tema-btn .ico-luna { display: none; }
  html[data-theme="dark"] .tema-btn .ico-sol { display: none; }
  html[data-theme="dark"] .tema-btn .ico-luna { display: block; }
  .yo-barra { margin-top: 12px; padding: 12px 14px; border: 1.5px dashed var(--line); border-radius: 12px; background: var(--surface); }
  .yo-fila { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .yo-quien { font-size: 12.5px; color: var(--ink2); margin-right: auto; }
  .yo-quien b { color: var(--ink); font-weight: 700; }
  .yo-estado { margin: 8px 0 0; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11.5px; color: var(--muted); }
  .yo-estado.ok { color: var(--sky); }
  .hero { max-width: 1560px; margin: 0 auto; padding: 38px 32px 8px; }
  .eyebrow { display: inline-flex; align-items: center; gap: 8px; padding: 5px 11px; border-radius: 6px; border: 1.5px solid var(--magenta); background: var(--magenta-soft); color: var(--magenta); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; }
  .hero h1 { margin: 18px 0 12px; font-size: clamp(34px, 4.6vw, 60px); line-height: 1.02; font-weight: 800; letter-spacing: -.035em; color: var(--ink); }
  .hero h1 em { font-style: normal; color: var(--magenta); }
  .hero p { margin: 0; color: var(--ink2); font-size: 15.5px; line-height: 1.55; max-width: 600px; }
  main { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 22px; padding: 26px 32px 30px; max-width: 1560px; margin: 0 auto; align-items: start; }
  .col { display: flex; flex-direction: column; gap: 22px; min-width: 0; }
  .tarjeta { background: var(--paper2); border: 1.5px solid var(--ink); border-radius: 14px; padding: 24px; box-shadow: 5px 5px 0 var(--shadow-card); }
  h2 { margin: 0 0 16px; font-size: 12px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; color: var(--ink2); }
  .suave { color: var(--muted); font-size: 11px; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; display: block; }
  .form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px 16px; }
  .fl-aviso { display: flex; align-items: flex-start; gap: 10px; margin-top: 14px; padding: 11px 13px; border: 1.5px solid var(--amber); border-radius: 10px; background: rgba(246, 190, 0, .15); color: var(--ink); font-size: 13px; font-weight: 600; line-height: 1.5; }
  .fl-aviso[hidden] { display: none; }
  .fl-aviso b { flex: 0 0 auto; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; padding: 3px 7px; margin-top: 1px; border-radius: 6px; border: 1.5px solid var(--ink); background: var(--amber); color: #15213b; white-space: nowrap; }
  input.fl-mal { border-color: #d97706; box-shadow: 0 0 0 3px rgba(246, 190, 0, .22); }
  label { display: block; min-width: 0; font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: var(--ink2); }
  label.span2 { grid-column: 1 / -1; }
  input, select { width: 100%; min-width: 0; margin-top: 7px; padding: 11px 13px; background: var(--surface); color: var(--ink); border: 1.5px solid var(--line); border-radius: 9px; font: inherit; font-size: 15px; font-weight: 600; letter-spacing: .01em; text-transform: uppercase; transition: border-color .15s, box-shadow .15s; }
  input::placeholder { color: var(--placeholder); font-weight: 500; }
  input:focus, select:focus { outline: none; border-color: var(--magenta); box-shadow: 0 0 0 3px var(--magenta-ring); }
  button.primary { margin-top: 18px; width: 100%; padding: 14px 22px; border: 2px solid var(--ink); border-radius: 10px; background: var(--magenta-fill); color: #fff; font: inherit; font-size: 14px; font-weight: 800; letter-spacing: .12em; text-transform: uppercase; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 10px; box-shadow: 4px 4px 0 var(--ink); transition: background .15s, transform .12s, box-shadow .12s; }
  button.primary:hover { background: var(--magenta-fill-h); transform: translate(-1px, -1px); box-shadow: 5px 5px 0 var(--ink); }
  button.primary:active { transform: translate(2px, 2px); box-shadow: 1px 1px 0 var(--ink); }
  button.primary:disabled, button.primary:disabled:hover, button.primary:disabled:active { opacity: .5; cursor: not-allowed; transform: none; box-shadow: 3px 3px 0 var(--ink); background: var(--magenta-fill); }
  .pill { display: inline-flex; align-items: center; gap: 8px; padding: 7px 13px; border-radius: 9px; border: 1.5px solid var(--ink); background: var(--paper2); color: var(--ink); font: inherit; font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; cursor: pointer; text-decoration: none; transition: background .15s, color .15s, box-shadow .12s; white-space: nowrap; }
  .pill:hover { background: var(--ink); color: var(--paper); }
  .pill.amber { background: var(--magenta-fill); color: #fff; border-color: var(--ink); }
  .pill.amber:hover { background: var(--magenta-fill-h); color: #fff; }
  .support-pill svg { width: 16px; height: 16px; flex-shrink: 0; color: #5865f2; }
  .support-pill:hover { background: #5865f2; color: #fff; border-color: var(--ink); }
  .support-pill:hover svg { color: #fff; }
  .ruta { display: flex; align-items: center; gap: 14px; font-size: clamp(34px, 4.2vw, 56px); font-weight: 800; letter-spacing: -.03em; line-height: 1; color: var(--ink); }
  .linea { flex: 1; position: relative; border-top: 2px dashed var(--ink2); height: 0; }
  .linea .avion { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -52%); background: var(--paper2); padding: 0 12px; color: var(--magenta); font-size: .5em; line-height: 1; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 18px; }
  .chip { padding: 5px 12px; border-radius: 7px; font-size: 12px; font-weight: 700; letter-spacing: .04em; }
  .chip.sid { background: var(--magenta-soft); color: var(--magenta); border: 1.5px solid var(--magenta-line); }
  .chip.star { background: var(--paper3); color: var(--ink); border: 1.5px solid var(--ink); }
  .chip.via { background: transparent; color: var(--muted); border: 1.5px dashed var(--line); font-weight: 600; }
  a.chip { display: inline-flex; align-items: center; gap: 6px; text-decoration: none; cursor: pointer; transition: box-shadow .15s, border-color .15s; }
  a.chip:hover { border-color: var(--magenta); box-shadow: 0 0 0 3px var(--magenta-ring); }
  a.chip .ext { font-size: 10px; opacity: .85; }
  .datos { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px 16px; margin-top: 22px; padding-top: 20px; border-top: 1.5px dashed var(--line); }
  .datos b { display: block; margin-top: 5px; font-size: 18px; font-weight: 700; letter-spacing: -.01em; color: var(--ink); overflow-wrap: anywhere; }
  .dato-ruta { margin-top: 18px; padding-top: 16px; border-top: 1.5px dashed var(--line); }
  .dato-ruta code { display: block; margin-top: 7px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12.5px; line-height: 1.6; color: var(--ink); word-break: break-word; }
  .cab { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 14px; }
  .cab h2 { margin: 0; }
  .opciones { display: flex; flex-direction: column; gap: 8px; }
  .opcion { display: flex; flex-direction: column; border-radius: 10px; border: 1.5px solid var(--line); background: var(--surface); color: var(--ink); transition: border-color .15s, box-shadow .15s; }
  .opcion:hover { border-color: var(--ink); box-shadow: 3px 3px 0 var(--shadow-card); }
  .opcion.activa { border-color: var(--magenta); box-shadow: inset 4px 0 0 var(--magenta); background: var(--magenta-soft); }
  .o-link { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 12px 15px; text-decoration: none; color: var(--ink); }
  .o-cartas { display: flex; gap: 6px; flex-wrap: wrap; padding: 0 15px 12px; }
  .o-cartas a { display: inline-flex; align-items: center; gap: 5px; padding: 4px 10px; border-radius: 7px; border: 1.5px solid var(--magenta-line); background: var(--paper2); color: var(--magenta); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .03em; text-decoration: none; transition: background .15s, color .15s, border-color .15s; }
  .o-cartas a:hover { background: var(--magenta-fill); border-color: var(--magenta-fill); color: #fff; }
  .o-cartas a.star { border-color: var(--ink); color: var(--ink); }
  .o-cartas a.star:hover { background: var(--ink); border-color: var(--ink); color: var(--paper); }
  .o-tit { font-weight: 700; font-size: 14.5px; letter-spacing: -.01em; color: var(--ink); }
  .o-link > div:first-child { min-width: 0; }
  .o-sub { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; color: var(--muted); margin-top: 4px; line-height: 1.5; word-break: break-word; }
  .o-der { display: flex; align-items: center; gap: 14px; flex-shrink: 0; }
  .o-nm { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11.5px; color: var(--ink2); text-align: right; line-height: 1.6; }
  .o-tag { font-size: 10px; font-weight: 800; letter-spacing: .08em; text-transform: uppercase; padding: 3px 9px; border-radius: 6px; background: var(--paper3); color: var(--ink2); border: 1px solid var(--line); }
  .opcion.activa .o-tag { background: var(--magenta-fill); color: #fff; border-color: var(--magenta-fill); }
  .hoja pre, .bloque pre { margin: 0; padding: 18px; background: var(--surface); color: var(--ink); border: 1.5px solid var(--ink); border-radius: 10px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12.5px; line-height: 1.62; white-space: pre-wrap; word-break: break-word; overflow-x: auto; box-shadow: inset 4px 0 0 var(--magenta); }
  .ales { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 14px; }
  .aeropuertos { display: grid; gap: 22px; }
  .atis { margin: 6px 0 0; padding: 12px 14px; background: var(--surface); border: 1.5px solid var(--line); border-radius: 9px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12px; line-height: 1.55; white-space: pre-wrap; word-break: break-word; color: var(--ink); }
  .vacio { color: var(--muted); font-size: 13.5px; margin: 6px 0 0; }
  .bloque-aero { margin-top: 18px; }
  .bloque-aero > .suave { margin-bottom: 6px; }
  .cartas details { border-top: 1.5px dashed var(--line); padding: 4px 0; }
  .cartas summary { cursor: pointer; font-size: 11.5px; font-weight: 700; color: var(--ink2); letter-spacing: .1em; text-transform: uppercase; padding: 8px 0; list-style: none; display: flex; justify-content: space-between; }
  .cartas summary::after { content: "+"; color: var(--magenta); font-weight: 700; }
  .cartas details[open] summary::after { content: "\\2212"; }
  .cartas ul { list-style: none; margin: 2px 0 10px; padding: 0; }
  .cartas li { padding: 4px 0; font-size: 13.5px; }
  .cartas li a { text-decoration: none; color: var(--ink); }
  .cartas li a:hover { color: var(--magenta); }
  .cartas .cid { color: var(--muted); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; margin-right: 8px; }
  .cartas li.en-uso a { color: var(--magenta); font-weight: 700; }
  .en-uso-tag { margin-left: 8px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 9.5px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; padding: 2px 7px; border-radius: 5px; background: var(--magenta-fill); color: #fff; }
  .cartas a.mas { color: var(--magenta); text-decoration: none; font-size: 13px; font-weight: 700; }
  .carta-mini { margin: 0; border: 1.5px solid var(--line); border-radius: 10px; background: var(--surface); overflow: hidden; display: flex; flex-direction: column; transition: border-color .15s, box-shadow .15s; }
  .carta-mini:hover { border-color: var(--ink); box-shadow: 3px 3px 0 var(--shadow-card); }
  .carta-btn { display: block; width: 100%; padding: 6px; border: 0; background: #fff; cursor: zoom-in; line-height: 0; aspect-ratio: 600 / 1003; }
  .carta-btn img { display: block; width: 100%; height: 100%; object-fit: contain; }
  .carta-sin { display: grid; place-items: center; aspect-ratio: 600 / 1003; background: var(--paper3); color: var(--ink); font-weight: 700; text-decoration: none; cursor: pointer; }
  .carta-mini figcaption { padding: 10px 12px 12px; font-size: 12px; line-height: 1.35; color: var(--ink2); display: flex; flex-direction: column; gap: 4px; }
  .c-tipo { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 9.5px; font-weight: 600; letter-spacing: .1em; text-transform: uppercase; color: var(--magenta); }
  .c-id { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; color: var(--muted); }
  .c-tit { font-weight: 700; color: var(--ink); }
  .c-aero { margin-top: 2px; font-size: 11px; font-weight: 700; letter-spacing: .04em; color: var(--magenta); text-decoration: none; }
  .c-aero:hover { text-decoration: underline; }
  .route-charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-top: 14px; align-items: start; }
  .visor { position: fixed; inset: 0; z-index: 60; display: none; align-items: center; justify-content: center; padding: 20px 14px; background: rgba(6, 10, 20, .82); backdrop-filter: blur(3px); }
  .visor.abierto { display: flex; }
  .visor-caja { display: flex; flex-direction: column; width: min(920px, 100%); max-height: calc(100vh - 40px); background: var(--paper2); border: 2px solid var(--ink); border-radius: 14px; overflow: hidden; box-shadow: 6px 6px 0 rgba(0, 0, 0, .35); }
  .visor-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 10px 14px; border-bottom: 1.5px solid var(--line); flex-wrap: wrap; }
  .visor-top b { font-size: 12.5px; letter-spacing: .04em; color: var(--ink); }
  .visor-acc { display: flex; align-items: center; gap: 10px; }
  .visor-acc a { font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--magenta); text-decoration: none; }
  .visor-acc a:hover { text-decoration: underline; }
  .visor-img { overflow: auto; padding: 14px; display: flex; justify-content: center; background: var(--paper3); }
  .visor-img img { display: block; width: min(720px, 100%); height: auto; border: 1.5px solid var(--ink); background: #fff; }
  .mapa-card { position: static; }
  .mapa-barra { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
  .mapa-barra h2 { margin: 0; }
  .mapa-caja { position: relative; height: calc(100vh - 420px); min-height: 420px; overflow: hidden; background: #3b5a7e; margin-top: 12px; }
  .mapa-caja:fullscreen { width: 100vw; height: 100vh; }
  .mapa-caja:-webkit-full-screen { width: 100vw; height: 100vh; }
  .mapa-caja.pantalla-completa { position: fixed; inset: 0; z-index: 90; width: 100vw; height: 100vh; min-height: 0; margin: 0; }
  #mapa { display: block; width: 100%; height: 100%; cursor: grab; touch-action: none; }
  #mapa.arrastrando { cursor: grabbing; }
  .estado { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--sky); }
  .estado.off { color: var(--danger); }
  .mapa-ctrl { position: absolute; right: 12px; top: 12px; display: flex; flex-direction: column; gap: 6px; }
  .mapa-ctrl button { width: 36px; height: 36px; padding: 0; border-radius: 9px; font: inherit; font-size: 17px; font-weight: 700; background: rgba(13, 22, 40, .86); color: #f4f1e8; border: 1px solid rgba(255, 255, 255, .2); cursor: pointer; backdrop-filter: blur(6px); }
  .mapa-ctrl button:hover { background: #f6be00; color: #101a30; border-color: #f6be00; }
  #mapaFull svg { width: 18px; height: 18px; display: block; margin: 0 auto; }
  #mapaFull .ico-contraer { display: none; }
  #mapaFull.activo .ico-expandir { display: none; }
  #mapaFull.activo .ico-contraer { display: block; }
  .ficha { --amber: #ffc93c; --text: #f7f3e8; --muted: #a8adbd; position: absolute; left: 12px; bottom: 12px; display: none; background: rgba(12, 20, 36, .94); border: 1px solid rgba(255, 255, 255, .16); border-radius: 14px; padding: 12px 14px; font-size: 12.5px; line-height: 1.65; max-width: 320px; color: var(--text); backdrop-filter: blur(8px); }
  .ficha b { display: block; color: var(--amber); font-size: 14px; letter-spacing: .03em; margin-bottom: 3px; }
  .ficha-plan { margin-top: 5px; padding-top: 6px; border-top: 1px solid rgba(255, 255, 255, .12); color: #d4d4d8; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11.5px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; max-height: 110px; overflow-y: auto; }
  .fplan { margin-top: 9px; padding: 10px 11px; border-radius: 13px; background: linear-gradient(180deg, rgba(56, 189, 248, .13), rgba(56, 189, 248, .03)); border: 1px solid rgba(56, 189, 248, .34); line-height: 1.4; }
  .fplan-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 5px; }
  .fplan-tag { display: inline-flex; align-items: center; gap: 6px; font-size: 9px; font-weight: 800; letter-spacing: .18em; text-transform: uppercase; color: #38bdf8; white-space: nowrap; }
  .fplan-tag i { width: 6px; height: 6px; border-radius: 50%; background: #38bdf8; box-shadow: 0 0 0 3px rgba(56, 189, 248, .2); }
  .fplan-pilot { font-size: 10.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .fplan-cs { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 16px; font-weight: 600; letter-spacing: .02em; color: var(--text); line-height: 1.25; word-break: break-word; }
  .fplan-route { display: flex; align-items: stretch; gap: 6px; margin-top: 8px; }
  .fplan-ap { flex: 1; min-width: 0; padding: 5px 8px 6px; border-radius: 9px; background: rgba(10, 10, 10, .6); border: 1px solid rgba(255, 255, 255, .08); }
  .fplan-ap small { display: block; font-size: 8px; font-weight: 700; letter-spacing: .18em; text-transform: uppercase; color: var(--muted); line-height: 1.4; }
  .fplan-ap b { display: block; margin: 0; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 15px; font-weight: 600; letter-spacing: .05em; color: var(--amber); line-height: 1.25; }
  .fplan-line { flex: 0 0 40px; display: grid; place-items: center; color: #38bdf8; }
  .fplan-line svg { width: 40px; height: 14px; display: block; }
  .fplan-chips { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; }
  .fplan-chips span { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 600; letter-spacing: .05em; color: #0a0a0a; background: #38bdf8; }
  .fplan-chips span.soft { color: #bae6fd; background: rgba(56, 189, 248, .14); border: 1px solid rgba(56, 189, 248, .32); }
  .fplan-rmk { margin-top: 8px; padding-top: 7px; border-top: 1px dashed rgba(56, 189, 248, .28); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; letter-spacing: .04em; color: var(--muted); word-break: break-word; }
  .fplan-rmk b { display: inline; margin: 0; font: inherit; letter-spacing: inherit; color: #d4d4d8; font-weight: 600; }
  .leyenda { display: flex; gap: 14px; font-size: 11.5px; color: var(--ink2); flex-wrap: wrap; }
  .pt { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 5px; vertical-align: middle; box-shadow: 0 0 0 1px var(--ring); }
  .lin { display: inline-block; width: 16px; height: 0; border-top: 2px solid #0ea5e9; margin-right: 6px; vertical-align: middle; }
  .wp { display: inline-block; width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-bottom: 7px solid #cbd5e1; margin-right: 5px; vertical-align: middle; }
  .planes-estado { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; color: var(--muted); margin: 10px 0 0; }
  .planes-estado.on { color: var(--sky); }
  .nota-mapa { font-size: 12px; color: var(--muted); margin: 6px 0 0; }
  footer { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding: 22px 32px 34px; max-width: 1560px; margin: 0 auto; color: var(--muted); font-size: 12.5px; }
  footer a { color: var(--ink); text-decoration: none; border-bottom: 1.5px solid var(--line); font-weight: 600; }
  footer a:hover { color: var(--magenta); border-color: var(--magenta); }
  .footer-links { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .footer-links .pill { padding: 6px 12px; font-size: 10.5px; }
  .version-link { padding: 4px 2px; border: 0; background: none; font: inherit; font-size: 12.5px; font-weight: 700; color: var(--ink); cursor: pointer; border-bottom: 1.5px solid transparent; }
  .version-link:hover { color: var(--magenta); border-bottom-color: var(--magenta); }
  .cl-fondo { position: fixed; inset: 0; z-index: 95; display: flex; align-items: center; justify-content: center; padding: 20px; background: rgba(12, 19, 34, .55); backdrop-filter: blur(4px); }
  .cl-fondo[hidden] { display: none; }
  .cl-modal { position: relative; width: min(580px, 100%); max-height: 88vh; overflow-y: auto; background: var(--paper2); color: var(--ink); border: 2px solid var(--ink); border-radius: 16px; box-shadow: 7px 7px 0 var(--shadow-card); padding: 26px 28px 24px; }
  .cl-kicker { display: inline-block; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; color: var(--magenta); }
  .cl-modal h3 { margin: 6px 44px 4px 0; font-size: 26px; font-weight: 800; letter-spacing: -.03em; color: var(--ink); }
  .cl-fecha { margin: 0 0 14px; padding-bottom: 14px; border-bottom: 2px solid var(--ink); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }
  .cl-lista { list-style: none; margin: 0; padding: 0; }
  .cl-lista li { padding: 11px 0; border-bottom: 1px dashed var(--line); font-size: 13.5px; line-height: 1.55; color: var(--ink2); }
  .cl-lista li:last-child { border-bottom: 0; }
  .cl-lista b { display: block; margin-bottom: 2px; font-size: 14.5px; font-weight: 800; letter-spacing: -.01em; color: var(--ink); }
  .cl-pie { display: flex; justify-content: flex-end; margin-top: 12px; }
  @media (max-width: 980px) {
    header { padding: 12px 18px; }
    .marca-txt { font-size: 21px; }
    .logo-badge { width: 34px; height: 34px; }
    .aero-pill { padding: 5px 12px 5px 5px; font-size: 11.5px; gap: 8px; }
    .aero-pill img { width: 22px; height: 22px; }
    .tema-btn { width: 36px; height: 36px; }
    .hero { padding: 28px 18px 4px; }
    main { grid-template-columns: minmax(0, 1fr); padding: 20px 18px 24px; }
    .tarjeta { padding: 20px; }
    .mapa-card { position: static; }
    .mapa-caja { height: 55vh; }
    .datos { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    footer { padding: 18px; }
  }
</style>
<script>try { if (localStorage.getItem('24brief-tema') === 'dark') document.documentElement.setAttribute('data-theme', 'dark'); } catch (e) { }</script>
</head>
<body>
<header>
  <div class="header-izq">
    <a class="marca" href="/">
      <img class="logo-badge" src="/logo.png" alt="24Brief logo">
      <span class="marca-txt">24<i>Brief</i><small>Flight Dispatch</small></span>
    </a>
    <a class="aero-pill" href="https://aeronav.space" target="_blank" rel="noopener">
      <img src="https://aeronav.space/assets/logo-mark.webp" alt="AeroNav">
      <span>Powered by <b>AeroNav Charts</b></span>
    </a>
  </div>
  <div class="header-der">
    <a class="pill support-pill" href="https://discord.gg/Qdw33Avtvy" target="_blank" rel="noopener" title="Join the 24Brief Discord server">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
      Support
    </a>
    {% if discord %}
    <div class="cuenta-mn" id="cuentaMn">
      <button type="button" class="avatar-btn" id="avatarBtn" aria-haspopup="true" aria-expanded="false" aria-controls="cuentaPop" title="Account">
        <img src="{{ avatar }}" alt="{{ discord.nombre }}" referrerpolicy="no-referrer" onerror="this.style.display='none';this.nextElementSibling.style.display='grid'">
        <span class="avatar-fb" style="display:none">{{ discord.nombre[:1]|upper }}</span>
      </button>
      <div class="cuenta-pop" id="cuentaPop" role="menu" hidden>
        <button type="button" class="cuenta-op" role="menuitem" id="opGestionar">
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/></svg>
          Manage Account
        </button>
        <a class="cuenta-op salir" role="menuitem" href="/logout">
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg>
          Sign Out
        </a>
      </div>
    </div>
    {% else %}
    <a class="aero-pill dc-pill" href="/login" title="Sign in with Discord">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
      <span>Sign in with Discord</span>
    </a>
    {% endif %}
    <button type="button" class="tema-btn" id="temaBtn" aria-pressed="false" aria-label="Switch to dark mode" title="Switch to dark mode">
      <svg class="ico-sol" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.6M12 18.9v2.6M4.9 4.9l1.9 1.9M17.2 17.2l1.9 1.9M2.5 12h2.6M18.9 12h2.6M4.9 19.1l1.9-1.9M17.2 6.8l1.9-1.9"/></svg>
      <svg class="ico-luna" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.5 14.2A8.6 8.6 0 0 1 9.8 3.5a8.6 8.6 0 1 0 10.7 10.7z"/></svg>
    </button>
  </div>
</header>

<section class="hero">
  <span class="eyebrow">ATC24 &middot; PTFS Flight Planning</span>
  <h1>Your flight briefing,<br><em>ready in seconds.</em></h1>
  <p>Automatic routes with SID, STAR and waypoints from AeroNav Charts, a simplified flight plan and live traffic from 24data.</p>
</section>

<main>
  <div class="col">
    <form class="tarjeta" method="get" action="/app">
      <h2>New flight</h2>
      <input type="hidden" name="semilla" value="{{ datos.semilla or '' }}">
      <input type="hidden" name="opcion" value="{{ datos.opcion if datos.opcion is defined else '' }}">
      <div class="form-grid">
        <label>Callsign<input name="callsign" value="{{ datos.callsign }}" required></label>
        <label>Aircraft<input name="avion" value="{{ datos.avion }}" required></label>
        <label>Origin<input id="fOrigen" name="origen" value="{{ datos.origen }}" maxlength="4" required></label>
        <label>Destination<input id="fDestino" name="destino" value="{{ datos.destino }}" maxlength="4" required></label>
        <label>Flight level<input id="fNivel" name="nivel" value="{{ datos.nivel }}" required></label>
        <label>Rules<select id="fReglas" name="reglas">
          <option value="IFR" {% if datos.reglas != 'VFR' %}selected{% endif %}>IFR</option>
          <option value="VFR" {% if datos.reglas == 'VFR' %}selected{% endif %}>VFR</option>
        </select></label>
      </div>
      <div class="fl-aviso" id="flAviso" role="alert"{% if not aviso_fl %} hidden{% endif %}>
        <b>Warning</b>
        <span id="flAvisoTexto">{{ aviso_fl }}</span>
      </div>
      <button class="primary" type="submit" id="btnGenerar">Generate briefing &#8594;</button>
    </form>

    {% if plan %}
    <div class="tarjeta">
      <h2>Route summary</h2>
      <div class="ruta">{{ plan.origen }}<div class="linea"><span class="avion">&#9992;</span></div>{{ plan.destino }}</div>
      <div class="chips">
        {% if plan.sid %}{% if plan.sid_carta %}<a class="chip sid" href="{{ plan.sid_carta.url }}" target="_blank" rel="noopener" title="Open SID {{ plan.sid_carta.titulo }} chart in Google Drive">SID &middot; {{ plan.sid }} <span class="ext">&#8599;</span></a>{% else %}<span class="chip sid">SID &middot; {{ plan.sid }}</span>{% endif %}{% endif %}
        {% if plan.star %}{% if plan.star_carta %}<a class="chip star" href="{{ plan.star_carta.url }}" target="_blank" rel="noopener" title="Open STAR {{ plan.star_carta.titulo }} chart in Google Drive">STAR &middot; {{ plan.star }} <span class="ext">&#8599;</span></a>{% else %}<span class="chip star">STAR &middot; {{ plan.star }}</span>{% endif %}{% endif %}
        <span class="chip via">{{ plan.via }}</span>
      </div>
      <div class="datos">
        <div><span class="suave">Callsign</span><b>{{ plan.callsign }}</b></div>
        <div><span class="suave">Aircraft</span><b>{{ plan.avion }}</b></div>
        <div><span class="suave">Rules</span><b>{{ plan.reglas }}</b></div>
        <div><span class="suave">Level</span><b>{{ plan.nivel }}</b></div>
        <div><span class="suave">Speed</span><b>{{ plan.velocidad }} kt</b></div>
        <div><span class="suave">Distance</span><b>{{ plan.distancia }}</b></div>
        <div><span class="suave">ETE</span><b>{{ plan.ete }}</b></div>
        <div><span class="suave">Seed</span><b>#{{ plan.semilla }}</b></div>
      </div>
      <div class="dato-ruta"><span class="suave">Generated route</span><code>{{ plan.ruta }}</code></div>
    </div>

    {% if opciones %}
    <div class="tarjeta">
      <div class="cab">
        <h2>Suggested routes &middot; {{ opciones|length }}</h2>
        <a class="pill" href="{{ url_otras }}">More routes &#8635;</a>
      </div>
      <div class="opciones">
      {% for o in opciones %}
        <div class="opcion{% if o.activa %} activa{% endif %}">
          <a class="o-link" href="{{ o.url }}">
            <div>
              <div class="o-tit">{{ o.sid or plan.origen }} &rarr; {{ o.star or plan.destino }}</div>
              <div class="o-sub">{{ o.names }}</div>
            </div>
            <div class="o-der">
              <div class="o-nm">{{ o.distancia }}<br>{{ o.ete }}</div>
              <span class="o-tag">{% if o.activa %}Active{% else %}#{{ o.indice }}{% endif %}</span>
            </div>
          </a>
          {% if o.sid_carta or o.star_carta %}
          <div class="o-cartas">
            {% if o.sid_carta %}<a href="{{ o.sid_carta.url }}" target="_blank" rel="noopener" title="Open SID {{ o.sid_carta.titulo }} chart in Google Drive">SID &middot; {{ o.sid_carta.nombre }} &middot; {{ o.sid_carta.id }} <span>&#8599;</span></a>{% endif %}
            {% if o.star_carta %}<a class="star" href="{{ o.star_carta.url }}" target="_blank" rel="noopener" title="Open STAR {{ o.star_carta.titulo }} chart in Google Drive">STAR &middot; {{ o.star_carta.nombre }} &middot; {{ o.star_carta.id }} <span>&#8599;</span></a>{% endif %}
          </div>
          {% endif %}
        </div>
      {% endfor %}
      </div>
    </div>
    {% endif %}

    <div class="tarjeta">
      <div class="cab">
        <h2>Flight plan &middot; Simplified OFP</h2>
        <button type="button" class="pill amber" data-copiar="hoja">Copy OFP</button>
      </div>
      <div class="hoja"><pre id="hoja">{{ hoja }}</pre></div>
    </div>

    <div class="tarjeta bloque">
      <div class="cab">
        <h2>Discord command</h2>
        <button type="button" class="pill" data-copiar="comando">Copy</button>
      </div>
      <pre id="comando">{{ comando }}</pre>
    </div>

    <div class="aeropuertos">
    {% for a in aeropuertos %}
      <div class="tarjeta">
        <h2>{{ "Departure" if loop.first else "Arrival" }} &middot; {{ a.codigo }}{% if a.nombre %} &mdash; {{ a.nombre }}{% endif %}</h2>
        <span class="suave">Controllers</span>
        <p class="vacio">{{ a.atc }}</p>
        <div class="bloque-aero">
          <span class="suave">ATIS</span>
          {% if a.atis %}
          <pre class="atis">{{ a.atis }}</pre>
          {% else %}
          <p class="vacio">ATIS unavailable</p>
          {% endif %}
        </div>
        <div class="bloque-aero">
          <span class="suave">AeroNav charts &middot; Google Drive</span>
          {% if a.cartas %}
          <div class="cartas">
          {% for grupo in a.cartas %}
            <details {% if grupo.abierto %}open{% endif %}>
              <summary>{{ grupo.titulo }} &middot; {{ grupo.lista|length }}</summary>
              <ul>
              {% for carta in grupo.lista %}
                <li{% if carta.en_uso %} class="en-uso"{% endif %}><a href="{{ carta.url }}" target="_blank" rel="noopener"><span class="cid">{{ carta.id }}</span>{{ carta.titulo }}</a>{% if carta.en_uso %}<span class="en-uso-tag">{{ carta.en_uso }} in use</span>{% endif %}</li>
              {% endfor %}
              </ul>
            </details>
          {% endfor %}
            <a class="mas" href="{{ a.carpeta or drive_url }}" target="_blank" rel="noopener">Open {{ a.codigo }} folder in Drive &#8599;</a>
          </div>
          {% else %}
          <p class="vacio">No charts for this airport in the Drive. <a href="{{ drive_url }}" target="_blank" rel="noopener">Open the Drive folder &#8599;</a></p>
          {% endif %}
        </div>
      </div>
    {% endfor %}
    </div>
    {% else %}
    <div class="tarjeta">
      <h2>No plan yet</h2>
      <p class="vacio">Fill in the flight details and press Generate briefing. The route is built automatically from the AeroNav SIDs, STARs and waypoints. The map on the right shows live traffic.</p>
    </div>
    {% endif %}
  </div>

  <div class="col">
    <div class="tarjeta mapa-card">
      <div class="mapa-barra">
        <h2>Live traffic</h2>
        <span class="estado" id="estado">Connecting…</span>
      </div>
      <div class="yo-barra">
        {% if discord %}
        <div class="yo-fila">
          <span class="yo-quien">Signed in with Discord as <b>{{ discord.nombre }}</b>{% if discord.roblox %} &middot; Roblox account <b>{{ discord.roblox }}</b>{% endif %}</span>
        </div>
        <p class="yo-estado" id="yoEstado">Looking for your aircraft…</p>
        {% else %}
        <div class="yo-fila">
          <span class="yo-quien">Sign in with Discord to label and auto-locate your own aircraft on the map.</span>
          <a class="pill amber" href="/login">Sign in with Discord</a>
        </div>
        {% endif %}
      </div>
      <div class="mapa-caja">
        <canvas id="mapa"></canvas>
        <div class="mapa-ctrl">
          <button type="button" id="zoomIn" title="Zoom in">+</button>
          <button type="button" id="zoomOut" title="Zoom out">&minus;</button>
          <button type="button" id="zoomFit" title="Fit">&#8634;</button>
          <button type="button" id="mapaFull" title="Fullscreen" aria-label="Fullscreen"><svg class="ico-expandir" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/></svg><svg class="ico-contraer" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5"/></svg></button>
        </div>
        <div class="ficha" id="ficha"></div>
      </div>
      <div class="mapa-barra" style="margin-top:12px">
        <div class="leyenda">
          <span><i class="pt" style="background:#fafafa"></i>Airborne</span>
          <span><i class="pt" style="background:#8a8a93"></i>On ground</span>
          <span><i class="pt" style="background:#ef4444"></i>Emergency</span>
          <span><i class="pt" style="background:#38bdf8"></i>Flight plan filed</span>
          <span><i class="pt" style="background:#f6be00"></i>Your flight</span>
          <span><i class="lin"></i>Airspace boundary</span>
          <span><i class="wp"></i>Waypoint</span>
        </div>
        <span class="suave" style="letter-spacing:.04em">24data &middot; AeroNav map</span>
      </div>
      <p class="planes-estado" id="planesEstado">Flight plans: checking…</p>
      <p class="nota-mapa">Click an aircraft to view its data. Drag to pan, scroll to zoom.</p>
    </div>

    {% if route_charts %}
    <div class="tarjeta">
      <div class="cab">
        <h2>Route charts &middot; Google Drive</h2>
        <a class="pill" href="{{ drive_url }}" target="_blank" rel="noopener">Drive &#8599;</a>
      </div>
      <p class="vacio">{% if route_charts|length == 2 %}Departure and arrival charts for your selected route ({{ plan.sid }} &rarr; {{ plan.star }}), straight from the AeroNav Drive.{% elif plan.sid_carta %}Departure chart for your selected route ({{ plan.sid }}), straight from the AeroNav Drive.{% else %}Arrival chart for your selected route ({{ plan.star }}), straight from the AeroNav Drive.{% endif %} Click a chart to view it full size.</p>
      <div class="route-charts">
        {% for c in route_charts %}
        <figure class="carta-mini">
          {% if c.img %}
          <button type="button" class="carta-btn" data-grande="{{ c.grande }}" data-titulo="{{ c.id }} &middot; {{ c.titulo }}" data-aero="{{ c.url }}" aria-label="View chart {{ c.id }} {{ c.titulo }}">
            <img src="{{ c.img }}" alt="{{ c.titulo }} chart" loading="lazy" decoding="async" referrerpolicy="no-referrer">
          </button>
          {% else %}
          <a class="carta-btn carta-sin" href="{{ c.url }}" target="_blank" rel="noopener" aria-label="Open chart {{ c.id }} {{ c.titulo }} in Google Drive">{{ c.id }}</a>
          {% endif %}
          <figcaption>
            <span class="c-tipo">{{ c.etiqueta }} &middot; {{ c.codigo }}</span>
            <span class="c-id">{{ c.id }}</span>
            <span class="c-tit">{{ c.titulo }}</span>
            <a class="c-aero" href="{{ c.url }}" target="_blank" rel="noopener">Open in Drive &#8599;</a>
          </figcaption>
        </figure>
        {% endfor %}
      </div>
    </div>
    {% endif %}
  </div>
</main>

<footer>
  <span>24Brief &middot; Unofficial planner for ATC24 / PTFS. Not for real-world aviation.</span>
  <span class="footer-links">
    <button type="button" class="version-link" id="versionBtn" title="View changelog">pre-release V2</button>
    <a class="pill" href="/privacy">Privacy Policy</a>
    <a class="pill" href="/terms">Terms of Service</a>
    <a class="pill" href="https://status.awdevhardware.org/" target="_blank" rel="noopener">Server Status</a>
  </span>
</footer>

<div class="cl-fondo" id="clFondo" hidden>
  <div class="cl-modal" role="dialog" aria-modal="true" aria-labelledby="clTitulo">
    <button type="button" class="cuenta-x" id="clCerrar" aria-label="Close">&times;</button>
    <span class="cl-kicker">Changelog &middot; pre-release V2</span>
    <h3 id="clTitulo">What's new in 24Brief</h3>
    <p class="cl-fecha">December 26, 2026</p>
    <ul class="cl-lista">
      <li><b>Our Team</b>New &ldquo;Our Team&rdquo; section on the main page: Isaac (@Aviator9995), Owner and Developer of 24Brief; Awdev, Owner of awdevHardware, which provides 24Brief's hosting; and sweet_kid, Owner of AeroNav Charts, main partner of 24Brief.</li>
      <li><b>Borderless map + fullscreen</b>The live traffic map is now borderless, and a new button in the map controls puts it in fullscreen to fill your whole screen. Press it again or hit Esc to exit.</li>
      <li><b>VFR airspace rule</b>VFR flights must stay inside the origin airspace: Rockford, Cyprus, Izolirani, Orenji, Perth, Saint Barth, Grindavik or Sauthemptona. If the destination airport is outside it, the New flight box warns you and Generate briefing is disabled. Map airspace boundaries now use these ATC24 names too.</li>
      <li><b>IFR flight level rule</b>The New flight box now warns when an IFR flight level breaks the aeronautical rule: flying east requires an odd flight level (FL010, FL030, FL050) and flying west requires an even one (FL020, FL040, FL060). VFR flights are not affected.</li>
      <li><b>No briefing when a rule is broken</b>If an IFR flight level or a VFR destination breaks the rule, Generate briefing is disabled and the briefing cannot be generated until it is fixed.</li>
      <li><b>24Brief is live</b>24Brief is now available online at two4brief-1o1u.onrender.com, with an updated English landing page on GitHub Pages.</li>
    </ul>
    <div class="cl-pie"><button type="button" class="pill amber" id="clOk">Got it</button></div>
  </div>
</div>

<div class="visor" id="visor" role="dialog" aria-modal="true" aria-label="Chart viewer" aria-hidden="true">
  <div class="visor-caja">
    <div class="visor-top">
      <b id="visorTit"></b>
      <div class="visor-acc">
        <a id="visorAero" href="#" target="_blank" rel="noopener">Open in Drive &#8599;</a>
        <button type="button" class="pill" id="visorCerrar">Close</button>
      </div>
    </div>
    <div class="visor-img"><img id="visorImg" alt="" referrerpolicy="no-referrer"></div>
  </div>
</div>

<script>
const MAPA = {{ mapa|tojson }};
const MUNDO = {{ mundo|tojson }};
const WORLD = { scale: 0.15068216, ox: 7336.04, oy: 6886.34, width: 14453, height: 13800, size: 512, levels: 5, ocean: '#3b5a7e', root: 'https://aeronav.space/assets/world' };

(function () {
  const temaBtn = document.getElementById('temaBtn');
  function aplicarTema(tema) {
    if (tema === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
    else document.documentElement.removeAttribute('data-theme');
    if (temaBtn) {
      temaBtn.setAttribute('aria-pressed', tema === 'dark' ? 'true' : 'false');
      temaBtn.setAttribute('aria-label', tema === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
      temaBtn.title = tema === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
    }
  }
  function temaGuardado() {
    try { return localStorage.getItem('24brief-tema') === 'dark' ? 'dark' : 'light'; } catch (e) { return 'light'; }
  }
  aplicarTema(temaGuardado());
  if (temaBtn) temaBtn.addEventListener('click', function () {
    const nuevo = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('24brief-tema', nuevo); } catch (e) { }
    aplicarTema(nuevo);
  });

  const canvas = document.getElementById('mapa');
  const ctx = canvas.getContext('2d');
  const caja = canvas.parentElement;
  const estadoEl = document.getElementById('estado');
  const ficha = document.getElementById('ficha');
  const dpr = window.devicePixelRatio || 1;
  const vista = { x: 0, y: 0, k: 0.01 };
  const tiles = new Map();
  let ancho = 0, alto = 0, encuadrado = false, frame = 0, tocado = false;
  let flota = {};
  let seleccion = null;
  let yo = String((MAPA.yo || '')).trim();
  let miCall = null;
  let yoAuto = false;
  let planes = {};

  const aeropuertos = MAPA.aeropuertos || {};
  const aire = MAPA.aire || [];
  const sectores = MAPA.sectores || [];
  const fixos = MAPA.fixos || [];
  const plan = MAPA.plan;
  const planCall = plan && plan.callsign ? plan.callsign.toUpperCase() : '';
  const indice = {};
  Object.keys(MUNDO || {}).forEach(function (z) { indice[z] = new Set(MUNDO[z]); });

  function programar() {
    if (frame) return;
    frame = requestAnimationFrame(function () { frame = 0; dibujar(); });
  }

  function proy(p) { return [p[0] * vista.k + vista.x, p[1] * vista.k + vista.y]; }

  function encuadrar() {
    const pts = Object.values(aeropuertos).slice();
    if (plan && plan.ruta && plan.ruta.length) pts.push.apply(pts, plan.ruta);
    if (!pts.length) { vista.k = 0.01; vista.x = ancho / 2; vista.y = alto / 2; encuadrado = true; return; }
    const xs = pts.map(function (p) { return p[0]; });
    const ys = pts.map(function (p) { return p[1]; });
    const minX = Math.min.apply(null, xs), maxX = Math.max.apply(null, xs);
    const minY = Math.min.apply(null, ys), maxY = Math.max.apply(null, ys);
    const pad = 40;
    const spanX = Math.max(maxX - minX, 1000), spanY = Math.max(maxY - minY, 1000);
    const k = Math.min((ancho - pad * 2) / spanX, (alto - pad * 2) / spanY);
    vista.k = Math.max(k, 0.002);
    vista.x = ancho / 2 - ((minX + maxX) / 2) * vista.k;
    vista.y = alto / 2 - ((minY + maxY) / 2) * vista.k;
    encuadrado = true;
  }

  function redimensionar() {
    const r = caja.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const cx = ancho ? (ancho / 2 - vista.x) / vista.k : 0;
    const cy = alto ? (alto / 2 - vista.y) / vista.k : 0;
    ancho = r.width; alto = r.height;
    canvas.width = Math.round(ancho * dpr);
    canvas.height = Math.round(alto * dpr);
    if (!encuadrado || !tocado) encuadrar();
    else {
      vista.x = ancho / 2 - cx * vista.k;
      vista.y = alto / 2 - cy * vista.k;
    }
    programar();
  }

  function tile(z, tx, ty) {
    const nombres = indice[String(z)];
    if (!nombres || !nombres.has(tx + '_' + ty)) return null;
    const clave = z + '/' + tx + '_' + ty;
    let img = tiles.get(clave);
    if (img === undefined) {
      img = new Image();
      tiles.set(clave, null);
      img.onload = function () { tiles.set(clave, img); programar(); };
      img.onerror = function () { };
      img.src = WORLD.root + '/' + z + '/' + tx + '_' + ty + '.webp';
      return null;
    }
    return img && img.complete && img.naturalWidth ? img : null;
  }

  function capa(z) {
    const span = WORLD.size * Math.pow(2, z);
    const k = vista.k / WORLD.scale;
    const izq = (-vista.x / vista.k) * WORLD.scale + WORLD.ox;
    const arr = (-vista.y / vista.k) * WORLD.scale + WORLD.oy;
    const der = izq + ancho / k;
    const abj = arr + alto / k;
    const cols = Math.ceil(WORLD.width / span);
    const fils = Math.ceil(WORLD.height / span);
    for (let ty = Math.max(0, Math.floor(arr / span)); ty <= Math.min(fils - 1, Math.floor(abj / span)); ty++) {
      for (let tx = Math.max(0, Math.floor(izq / span)); tx <= Math.min(cols - 1, Math.floor(der / span)); tx++) {
        const img = tile(z, tx, ty);
        if (!img) continue;
        const sx = (tx * span - WORLD.ox) / WORLD.scale * vista.k + vista.x;
        const sy = (ty * span - WORLD.oy) / WORLD.scale * vista.k + vista.y;
        ctx.drawImage(img, sx, sy, img.naturalWidth * Math.pow(2, z) * k, img.naturalHeight * Math.pow(2, z) * k);
      }
    }
  }

  function nivelTile() {
    const z = Math.floor(Math.log2(WORLD.scale / (vista.k * dpr)));
    return Math.min(WORLD.levels, Math.max(0, z));
  }

  function dibujar() {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = WORLD.ocean;
    ctx.fillRect(0, 0, ancho, alto);
    const z = nivelTile();
    if (z < WORLD.levels) capa(WORLD.levels);
    capa(z);
    ctx.fillStyle = 'rgba(10, 10, 10, 0.32)';
    ctx.fillRect(0, 0, ancho, alto);

    if (aire.length) {
      ctx.save();
      ctx.strokeStyle = 'rgba(125, 211, 252, 0.85)';
      ctx.lineWidth = 1.3;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      aire.forEach(function (linea) {
        ctx.beginPath();
        linea.forEach(function (p, i) {
          const xy = proy(p);
          if (i) ctx.lineTo(xy[0], xy[1]); else ctx.moveTo(xy[0], xy[1]);
        });
        ctx.stroke();
      });
      ctx.restore();
    }
    if (sectores.length && vista.k >= 0.012) {
      ctx.save();
      ctx.font = '600 8.5px "JetBrains Mono", Consolas, monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = 'rgba(186, 230, 253, 0.72)';
      sectores.forEach(function (s) {
        const xy = proy([s[1], s[2]]);
        if (xy[0] < -90 || xy[1] < -20 || xy[0] > ancho + 90 || xy[1] > alto + 20) return;
        ctx.save();
        ctx.translate(xy[0], xy[1]);
        ctx.rotate(s[3] * Math.PI / 180);
        ctx.fillText(s[0], 0, 0);
        ctx.restore();
      });
      ctx.restore();
    }
    if (fixos.length) {
      const conNombre = vista.k >= 0.018;
      const t = 3.4;
      ctx.save();
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(203, 213, 225, 0.85)';
      ctx.fillStyle = 'rgba(10, 10, 10, 0.5)';
      ctx.font = '9px "JetBrains Mono", Consolas, monospace';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      fixos.forEach(function (f) {
        const xy = proy([f[1], f[2]]);
        if (xy[0] < -20 || xy[1] < -20 || xy[0] > ancho + 20 || xy[1] > alto + 20) return;
        ctx.beginPath();
        ctx.moveTo(xy[0], xy[1] - t);
        ctx.lineTo(xy[0] + t, xy[1] + t - 1);
        ctx.lineTo(xy[0] - t, xy[1] + t - 1);
        ctx.closePath();
        ctx.fillStyle = 'rgba(10, 10, 10, 0.5)';
        ctx.fill();
        ctx.stroke();
        if (conNombre) {
          ctx.fillStyle = 'rgba(203, 213, 225, 0.92)';
          ctx.fillText(f[0], xy[0] + t + 3, xy[1] - 5);
        }
      });
      ctx.restore();
    }

    if (plan && plan.ruta && plan.ruta.length > 1) {
      ctx.save();
      ctx.strokeStyle = '#f6be00';
      ctx.lineWidth = 2.5;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.beginPath();
      plan.ruta.forEach(function (p, i) {
        const xy = proy(p);
        if (i) ctx.lineTo(xy[0], xy[1]); else ctx.moveTo(xy[0], xy[1]);
      });
      ctx.stroke();
      plan.ruta.forEach(function (p) {
        const xy = proy(p);
        ctx.beginPath();
        ctx.arc(xy[0], xy[1], 3.2, 0, Math.PI * 2);
        ctx.fillStyle = '#0a0a0a';
        ctx.fill();
        ctx.lineWidth = 1.6;
        ctx.strokeStyle = '#f6be00';
        ctx.stroke();
      });
      ctx.restore();
    }

    ctx.font = '10px "JetBrains Mono", Consolas, monospace';
    ctx.textBaseline = 'middle';
    Object.keys(aeropuertos).forEach(function (icao) {
      const xy = proy(aeropuertos[icao]);
      if (xy[0] < -40 || xy[1] < -20 || xy[0] > ancho + 40 || xy[1] > alto + 20) return;
      const clave = plan && (icao === plan.origen || icao === plan.destino);
      ctx.beginPath();
      ctx.arc(xy[0], xy[1], clave ? 4.2 : 2.5, 0, Math.PI * 2);
      ctx.fillStyle = clave ? '#f6be00' : '#e5e7eb';
      ctx.fill();
      ctx.fillStyle = clave ? '#ffd21f' : '#d4d4d8';
      ctx.fillText(icao, xy[0] + 6, xy[1] - 6);
    });

    Object.keys(flota).forEach(function (call) {
      const a = flota[call];
      if (!a || !a.position) return;
      const xy = proy([a.position.x, a.position.y]);
      if (xy[0] < -30 || xy[1] < -30 || xy[0] > ancho + 30 || xy[1] > alto + 30) return;
      const esPlan = call.toUpperCase() === planCall;
      const esYo = miCall === call;
      const esSel = seleccion === call;
      const esFp = planes[call] != null;
      const tierra = a.isOnGround === true;
      const emerg = a.isEmergencyOccuring === true;
      const color = emerg ? '#ef4444' : (esYo || esSel || esPlan) ? '#f6be00' : esFp ? '#38bdf8' : tierra ? '#8a8a93' : '#fafafa';
      const r = 7;
      ctx.save();
      ctx.translate(xy[0], xy[1]);
      ctx.rotate(((Number(a.heading) || 0) * Math.PI) / 180);
      ctx.beginPath();
      ctx.moveTo(0, -r);
      ctx.lineTo(r * 0.62, r * 0.78);
      ctx.lineTo(0, r * 0.38);
      ctx.lineTo(-r * 0.62, r * 0.78);
      ctx.closePath();
      ctx.globalAlpha = tierra && !esSel && !esPlan && !esYo && !esFp ? 0.65 : 1;
      ctx.fillStyle = color;
      ctx.fill();
      ctx.restore();
      if (esYo) {
        ctx.beginPath();
        ctx.arc(xy[0], xy[1], r + 5, 0, Math.PI * 2);
        ctx.strokeStyle = '#f6be00';
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      if (emerg) {
        ctx.beginPath();
        ctx.arc(xy[0], xy[1], r + 4, 0, Math.PI * 2);
        ctx.strokeStyle = '#ef4444';
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
      if (esFp) {
        ctx.beginPath();
        ctx.arc(xy[0], xy[1], r + (esYo || emerg ? 9 : 5), 0, Math.PI * 2);
        ctx.strokeStyle = '#38bdf8';
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }
      if (!tierra || esSel || esPlan || esYo || esFp) {
        ctx.font = (esSel || esPlan || esYo || esFp ? 'bold ' : '') + '10px "JetBrains Mono", Consolas, monospace';
        ctx.fillStyle = color;
        const fp = esFp ? planes[call] : null;
        const etiqueta = fp && fp.callsign ? fp.callsign : call;
        ctx.fillText(etiqueta + (esYo ? ' · YOU' : '') + (esFp ? ' · FP' : ''), xy[0] + 9, xy[1]);
      }
    });
  }

  function tarjetaPlan(p, call) {
    const caja = document.createElement('div');
    caja.className = 'fplan';
    const top = document.createElement('div');
    top.className = 'fplan-top';
    const tag = document.createElement('span');
    tag.className = 'fplan-tag';
    tag.appendChild(document.createElement('i'));
    tag.appendChild(document.createTextNode('Flight plan'));
    top.appendChild(tag);
    const pil = document.createElement('span');
    pil.className = 'fplan-pilot';
    pil.textContent = (p.author || call || 'pilot') + (p.ts ? ' · ' + hace(p.ts) : '');
    top.appendChild(pil);
    caja.appendChild(top);
    if (!p.from && !p.to && !p.callsign) {
      const t = document.createElement('div');
      t.className = 'ficha-plan';
      t.textContent = p.text || '';
      caja.appendChild(t);
      return caja;
    }
    if (p.callsign) {
      const cs = document.createElement('div');
      cs.className = 'fplan-cs';
      cs.textContent = p.callsign;
      caja.appendChild(cs);
    }
    if (p.from || p.to) {
      const ruta = document.createElement('div');
      ruta.className = 'fplan-route';
      [['Dep', p.from || '????'], ['Arr', p.to || '????']].forEach(function (x, i) {
        if (i === 1) {
          const ln = document.createElement('div');
          ln.className = 'fplan-line';
          ln.innerHTML = '<svg viewBox="0 0 40 14" aria-hidden="true"><line x1="1" y1="7" x2="26" y2="7" stroke="currentColor" stroke-width="1.4" stroke-dasharray="3 3"/><path d="M26 3 L38 7 L26 11 L29 7 Z" fill="currentColor"/></svg>';
          ruta.appendChild(ln);
        }
        const ap = document.createElement('div');
        ap.className = 'fplan-ap';
        const s = document.createElement('small');
        s.textContent = x[0];
        const code = document.createElement('b');
        code.textContent = x[1];
        ap.appendChild(s);
        ap.appendChild(code);
        ruta.appendChild(ap);
      });
      caja.appendChild(ruta);
    }
    const chips = document.createElement('div');
    chips.className = 'fplan-chips';
    if (p.rules) {
      const c = document.createElement('span');
      c.textContent = p.rules;
      chips.appendChild(c);
    }
    if (p.aircraft) {
      const c = document.createElement('span');
      c.className = 'soft';
      c.textContent = p.aircraft;
      chips.appendChild(c);
    }
    if (p.level) {
      const c = document.createElement('span');
      c.className = 'soft';
      c.textContent = /^\\d+$/.test(p.level) ? 'FL' + p.level : p.level;
      chips.appendChild(c);
    }
    if (chips.children.length) caja.appendChild(chips);
    if (p.route) {
      const r = document.createElement('div');
      r.className = 'fplan-rmk';
      r.appendChild(document.createTextNode('ROUTE '));
      const val = document.createElement('b');
      val.textContent = p.route;
      r.appendChild(val);
      caja.appendChild(r);
    }
    return caja;
  }

  function mostrarFicha() {
    if (!seleccion || !flota[seleccion]) { ficha.style.display = 'none'; return; }
    const a = flota[seleccion];
    const p = planes[seleccion] || null;
    const filas = [
      ['Pilot', a.playerName || '—'],
      ['Aircraft', a.aircraftType || '—'],
      ['Altitude', a.altitude != null ? Math.round(a.altitude).toLocaleString('en-US') + ' ft' : '—'],
      ['Speed', a.speed != null ? Math.round(a.speed) + ' kt' : '—'],
      ['Heading', a.heading != null ? Math.round(a.heading) + '°' : '—'],
      ['Wind', a.wind || '—'],
      ['Status', a.isOnGround === true ? 'On ground' : 'Airborne']
    ];
    ficha.textContent = '';
    const b = document.createElement('b');
    b.textContent = (p && p.callsign ? p.callsign : seleccion) + (seleccion === miCall ? ' · YOU' : '');
    ficha.appendChild(b);
    filas.forEach(function (fila) {
      const d = document.createElement('div');
      d.textContent = fila[0] + ': ' + fila[1];
      ficha.appendChild(d);
    });
    if (a.isEmergencyOccuring === true) {
      const d = document.createElement('div');
      d.style.color = '#ef4444';
      d.textContent = '⚠ EMERGENCY';
      ficha.appendChild(d);
    }
    if (p) ficha.appendChild(tarjetaPlan(p, seleccion));
    ficha.style.display = 'block';
  }

  function hace(ts) {
    const s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 90) return 'just now';
    if (s < 3600) return Math.round(s / 60) + 'm ago';
    if (s < 86400) return Math.round(s / 3600) + 'h ago';
    return Math.round(s / 86400) + 'd ago';
  }

  function elegir(sx, sy) {
    let mejor = null, mejorD = 16;
    Object.keys(flota).forEach(function (call) {
      const a = flota[call];
      if (!a || !a.position) return;
      const xy = proy([a.position.x, a.position.y]);
      const d = Math.hypot(xy[0] - sx, xy[1] - sy);
      if (d < mejorD) { mejor = call; mejorD = d; }
    });
    seleccion = mejor;
    mostrarFicha();
    programar();
  }

  let arrastre = null, movido = false;

  canvas.addEventListener('pointerdown', function (e) {
    try { canvas.setPointerCapture(e.pointerId); } catch (err) { }
    arrastre = { x: e.clientX, y: e.clientY, vx: vista.x, vy: vista.y };
    movido = false;
    canvas.classList.add('arrastrando');
  });
  canvas.addEventListener('pointermove', function (e) {
    if (!arrastre) return;
    const dx = e.clientX - arrastre.x, dy = e.clientY - arrastre.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) { movido = true; tocado = true; }
    vista.x = arrastre.vx + dx;
    vista.y = arrastre.vy + dy;
    programar();
  });
  canvas.addEventListener('pointerup', function (e) {
    if (!arrastre) return;
    canvas.classList.remove('arrastrando');
    const r = canvas.getBoundingClientRect();
    const fueClic = !movido;
    arrastre = null;
    if (fueClic) elegir(e.clientX - r.left, e.clientY - r.top);
  });
  canvas.addEventListener('pointercancel', function () {
    arrastre = null;
    canvas.classList.remove('arrastrando');
  });
  canvas.addEventListener('wheel', function (e) {
    e.preventDefault();
    const r = canvas.getBoundingClientRect();
    const cx = e.clientX - r.left, cy = e.clientY - r.top;
    const k = Math.min(2, Math.max(0.002, vista.k * (e.deltaY < 0 ? 1.25 : 0.8)));
    const f = k / vista.k;
    vista.x = cx - (cx - vista.x) * f;
    vista.y = cy - (cy - vista.y) * f;
    vista.k = k;
    tocado = true;
    programar();
  }, { passive: false });

  function zoom(f) {
    tocado = true;
    const cx = ancho / 2, cy = alto / 2;
    const k = Math.min(2, Math.max(0.002, vista.k * f));
    const g = k / vista.k;
    vista.x = cx - (cx - vista.x) * g;
    vista.y = cy - (cy - vista.y) * g;
    vista.k = k;
    programar();
  }
  document.getElementById('zoomIn').addEventListener('click', function () { zoom(1.5); });
  document.getElementById('zoomOut').addEventListener('click', function () { zoom(1 / 1.5); });
  document.getElementById('zoomFit').addEventListener('click', function () { encuadrado = false; tocado = false; encuadrar(); programar(); });
  const mapaFull = document.getElementById('mapaFull');
  function mapaCompleto() { return document.fullscreenElement === caja || caja.classList.contains('pantalla-completa'); }
  function pintarBotonFull() {
    const activo = mapaCompleto();
    mapaFull.classList.toggle('activo', activo);
    const texto = activo ? 'Exit fullscreen' : 'Fullscreen';
    mapaFull.title = texto;
    mapaFull.setAttribute('aria-label', texto);
  }
  function alternarFull() {
    if (caja.classList.contains('pantalla-completa')) {
      caja.classList.remove('pantalla-completa');
      pintarBotonFull();
      return;
    }
    if (document.fullscreenElement) { document.exitFullscreen(); return; }
    if (caja.requestFullscreen) {
      caja.requestFullscreen().catch(function () {
        caja.classList.add('pantalla-completa');
        pintarBotonFull();
      });
    } else {
      caja.classList.add('pantalla-completa');
      pintarBotonFull();
    }
  }
  mapaFull.addEventListener('click', alternarFull);
  document.addEventListener('fullscreenchange', pintarBotonFull);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && caja.classList.contains('pantalla-completa')) {
      caja.classList.remove('pantalla-completa');
      pintarBotonFull();
    }
  });

  function pintarEstado(error) {
    if (error) {
      estadoEl.textContent = 'No connection to 24data';
      estadoEl.classList.add('off');
      return;
    }
    const total = Object.keys(flota).length;
    const emerg = Object.keys(flota).filter(function (c) { return flota[c] && flota[c].isEmergencyOccuring === true; }).length;
    estadoEl.textContent = 'Live · ' + total + ' aircraft' + (emerg ? ' · ' + emerg + (emerg > 1 ? ' emergencies' : ' emergency') : '');
    estadoEl.classList.remove('off');
  }

  function recalcYo() {
    miCall = null;
    if (yo) {
      const buscado = yo.toLowerCase();
      Object.keys(flota).forEach(function (call) {
        const a = flota[call];
        if (!miCall && a && a.playerName && String(a.playerName).trim().toLowerCase() === buscado) miCall = call;
      });
    }
    if (yo && miCall && flota[miCall] && flota[miCall].position) {
      if (!yoAuto && ancho > 0 && alto > 0) {
        const a = flota[miCall];
        yoAuto = true;
        vista.k = Math.max(vista.k, 0.06);
        vista.x = ancho / 2 - a.position.x * vista.k;
        vista.y = alto / 2 - a.position.y * vista.k;
        seleccion = miCall;
      }
    } else {
      yoAuto = false;
    }
    const estadoYo = document.getElementById('yoEstado');
    if (estadoYo) {
      if (!yo) {
        estadoYo.textContent = 'Set your nickname in the ATC24 Discord server to your Roblox username to highlight your aircraft.';
        estadoYo.classList.remove('ok');
      } else if (miCall && flota[miCall]) {
        const a = flota[miCall];
        estadoYo.textContent = 'Your aircraft: ' + miCall + ' · ' + (a.aircraftType || '—') + ' · ' + (a.position ? Math.round(a.position.x) + ', ' + Math.round(a.position.y) : '');
        estadoYo.classList.add('ok');
      } else {
        estadoYo.textContent = 'No aircraft found for Roblox account "' + yo + '" right now.';
        estadoYo.classList.remove('ok');
      }
    }
    programar();
  }

  function pintarPlanes(info) {
    const el = document.getElementById('planesEstado');
    if (!el) return;
    if (!info) return;
    if (info.status === 'ok') {
      const n = Object.keys(planes).length;
      const fuente = info.source === 'ws' ? 'the 24data WebSocket feed' : (info.channel ? '#' + info.channel : 'the flight plan channel');
      if (n) {
        el.textContent = 'Flight plans: ' + n + (n === 1 ? ' callsign' : ' callsigns') + ' on the map from ' + fuente;
        el.classList.add('on');
      } else {
        el.textContent = 'Flight plans: live via ' + fuente + ' · no matching callsigns right now';
        el.classList.remove('on');
      }
    } else if (info.status === 'off') {
      el.textContent = 'Flight plans: ' + (info.detail || 'connecting…');
      el.classList.remove('on');
    } else {
      el.textContent = 'Flight plans: ' + (info.source === 'discord' ? 'Discord error — ' : '24data WebSocket — ') + (info.detail || 'unavailable');
      el.classList.remove('on');
    }
  }

  function cargarFlota() {
    const pAcft = fetch('/api/acft', { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    });
    const pPlanes = fetch('/api/planes', { cache: 'no-store' }).then(function (r) {
      return r.ok ? r.json() : null;
    }).catch(function () { return null; });
    Promise.all([pAcft, pPlanes]).then(function (res) {
      const datos = res[0], info = res[1];
      flota = datos && typeof datos === 'object' ? datos : {};
      if (info) {
        planes = info.planes && typeof info.planes === 'object' ? info.planes : {};
        pintarPlanes(info);
      }
      if (seleccion && !flota[seleccion]) seleccion = null;
      recalcYo();
      mostrarFicha();
      pintarEstado(false);
      programar();
    }).catch(function () {
      pintarEstado(true);
    });
  }

  const visor = document.getElementById('visor');
  const visorImg = document.getElementById('visorImg');
  const visorTit = document.getElementById('visorTit');
  const visorAero = document.getElementById('visorAero');
  function cerrarVisor() {
    if (!visor || !visor.classList.contains('abierto')) return;
    visor.classList.remove('abierto');
    visor.setAttribute('aria-hidden', 'true');
    visorImg.removeAttribute('src');
    document.body.style.overflow = '';
  }
  document.querySelectorAll('.carta-btn[data-grande]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (!visor) return;
      visorImg.src = btn.getAttribute('data-grande');
      visorImg.alt = btn.getAttribute('data-titulo');
      visorTit.textContent = btn.getAttribute('data-titulo');
      visorAero.href = btn.getAttribute('data-aero');
      visor.classList.add('abierto');
      visor.setAttribute('aria-hidden', 'false');
      document.body.style.overflow = 'hidden';
    });
  });
  if (visor) {
    visor.addEventListener('click', function (e) { if (e.target === visor) cerrarVisor(); });
    const visorCerrar = document.getElementById('visorCerrar');
    if (visorCerrar) visorCerrar.addEventListener('click', cerrarVisor);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') cerrarVisor(); });
  }

  document.querySelectorAll('[data-copiar]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      const el = document.getElementById(btn.getAttribute('data-copiar'));
      if (!el || !navigator.clipboard) return;
      const texto = btn.textContent;
      navigator.clipboard.writeText(el.textContent).then(function () {
        btn.textContent = 'Copied';
        setTimeout(function () { btn.textContent = texto; }, 1400);
      });
    });
  });

  const fOrigen = document.getElementById('fOrigen');
  const fDestino = document.getElementById('fDestino');
  const fNivel = document.getElementById('fNivel');
  const fReglas = document.getElementById('fReglas');
  const flAviso = document.getElementById('flAviso');
  const flAvisoTexto = document.getElementById('flAvisoTexto');
  const btnGenerar = document.getElementById('btnGenerar');
  function cruzarAire(a, b, c, d) {
    function lado(p, q, r) { return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); }
    const o1 = lado(a, b, c), o2 = lado(a, b, d), o3 = lado(c, d, a), o4 = lado(c, d, b);
    return ((o1 > 0 && o2 < 0) || (o1 < 0 && o2 > 0)) && ((o3 > 0 && o4 < 0) || (o3 < 0 && o4 > 0));
  }
  function espacioDe(codigo) {
    const espacios = MAPA.espacios || {};
    for (const nombre in espacios) {
      if (espacios[nombre].indexOf(codigo) !== -1) return nombre;
    }
    return '';
  }
  function mismoAire(a, b) {
    const lineas = MAPA.aire || [];
    for (let i = 0; i < lineas.length; i++) {
      for (let j = 1; j < lineas[i].length; j++) {
        if (cruzarAire(a, b, lineas[i][j - 1], lineas[i][j])) return false;
      }
    }
    return true;
  }
  function revisarFL() {
    let texto = '';
    if (fReglas) {
      const o = aeropuertos[String(fOrigen.value || '').trim().toUpperCase()];
      const d = aeropuertos[String(fDestino.value || '').trim().toUpperCase()];
      if (fReglas.value === 'IFR') {
        const dig = String(fNivel.value || '').replace(/[^0-9]/g, '');
        if (o && d && dig) {
          const dx = d[0] - o[0];
          const miles = Math.floor(parseInt(dig.slice(0, 3).padStart(3, '0'), 10) / 10);
          const impar = miles % 2 === 1;
          if (dx > 0 && !impar) texto = 'Flying east IFR requires an odd flight level \u2014 for example FL010, FL030 or FL050.';
          else if (dx < 0 && impar) texto = 'Flying west IFR requires an even flight level \u2014 for example FL020, FL040 or FL060.';
        }
      } else if (fReglas.value === 'VFR' && o && d) {
        const eo = espacioDe(String(fOrigen.value || '').trim().toUpperCase());
        const ed = espacioDe(String(fDestino.value || '').trim().toUpperCase());
        const fuera = eo && ed ? eo !== ed : !mismoAire(o, d);
        if (fuera) {
          texto = eo
            ? 'VFR flights must stay inside the ' + eo + ' airspace \u2014 choose a destination airport in the same airspace.'
            : 'VFR flights must stay inside the origin airspace \u2014 choose a destination airport in the same airspace.';
        }
      }
    }
    if (flAviso && flAvisoTexto) {
      flAvisoTexto.textContent = texto;
      flAviso.hidden = !texto;
    }
    if (fNivel) fNivel.classList.toggle('fl-mal', !!texto);
    if (btnGenerar) {
      btnGenerar.disabled = !!texto;
      btnGenerar.title = texto ? 'Fix the highlighted problem to generate the briefing' : '';
    }
  }
  if (fOrigen && fDestino && fNivel && fReglas) {
    [fOrigen, fDestino, fNivel].forEach(function (el) { el.addEventListener('input', revisarFL); });
    fReglas.addEventListener('change', revisarFL);
    if (btnGenerar && btnGenerar.form) {
      btnGenerar.form.addEventListener('submit', function (e) {
        revisarFL();
        if (btnGenerar.disabled) e.preventDefault();
      });
    }
    revisarFL();
  }

  new ResizeObserver(redimensionar).observe(caja);
  redimensionar();
  cargarFlota();
  setInterval(cargarFlota, 3000);
})();
</script>
{% if discord %}
<div class="cuenta-fondo" id="cuentaFondo" hidden>
  <div class="cuenta-modal" role="dialog" aria-modal="true" aria-labelledby="cuentaTitulo">
    <aside class="cuenta-lado">
      <h3 id="cuentaTitulo">Account</h3>
      <p>Manage your account info.</p>
      <button type="button" class="cuenta-tab activo" data-tab="perfil">
        <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/></svg>
        Profile
      </button>
      <button type="button" class="cuenta-tab" data-tab="seguridad">
        <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/></svg>
        Security
      </button>
    </aside>
    <section class="cuenta-panel">
      <button type="button" class="cuenta-x" id="cuentaCerrar" aria-label="Close">&times;</button>
      <div class="cuenta-vista" id="vistaPerfil">
        <h4>Profile details</h4>
        <div class="cuenta-fila">
          <span class="cuenta-k">Profile</span>
          <span class="cuenta-v perfil-v">
            <img src="{{ avatar }}" alt="" referrerpolicy="no-referrer">
            <b>{{ discord.nombre }}</b>
          </span>
          <a class="cuenta-accion" href="https://discord.com/users/{{ discord.id }}" target="_blank" rel="noopener">Open in Discord &#8599;</a>
        </div>
        <div class="cuenta-fila">
          <span class="cuenta-k">Username</span>
          <span class="cuenta-v">{{ discord.username }}</span>
        </div>
        <div class="cuenta-fila">
          <span class="cuenta-k">Roblox username</span>
          <span class="cuenta-v">{% if discord.roblox %}{{ discord.roblox }}{% else %}<i class="cuenta-vacio">Not set</i>{% endif %}</span>
          <span class="cuenta-nota">Read from your ATC24 server nickname</span>
        </div>
        <div class="cuenta-fila">
          <span class="cuenta-k">Connected accounts</span>
          <span class="cuenta-v"><svg class="disc-ico" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>Discord &bull; {{ discord.username }}</span>
        </div>
      </div>
      <div class="cuenta-vista" id="vistaSeguridad" hidden>
        <h4>Security</h4>
        <div class="cuenta-fila">
          <span class="cuenta-k">Sign-in</span>
          <span class="cuenta-v">Discord OAuth &middot; ATC24 server members only</span>
        </div>
        <div class="cuenta-fila">
          <span class="cuenta-k">Active devices</span>
          <span class="cuenta-v">
            <span class="dev-linea"><span class="dev-punto"></span><span class="dev-so" id="devSo">This device</span><em class="dev-badge">This device</em></span>
            <span class="dev-linea" id="devNav">&mdash;</span>
            <span class="dev-linea" id="devHora">&mdash;</span>
          </span>
        </div>
        <div class="cuenta-fila">
          <span class="cuenta-k">Session</span>
          <span class="cuenta-v">Signed session cookie, cleared when you sign out</span>
        </div>
        <div class="cuenta-fila">
          <span class="cuenta-k">Sign out</span>
          <span class="cuenta-v"><a class="cuenta-peligro" href="/logout">Sign out of this browser</a></span>
        </div>
      </div>
    </section>
  </div>
</div>
<script>
(function () {
  var mn = document.getElementById('cuentaMn');
  if (!mn) return;
  var btn = document.getElementById('avatarBtn');
  var pop = document.getElementById('cuentaPop');
  var fondo = document.getElementById('cuentaFondo');
  var tabs = document.querySelectorAll('.cuenta-tab');
  var vistas = { perfil: document.getElementById('vistaPerfil'), seguridad: document.getElementById('vistaSeguridad') };
  function cerrarPop() { pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
  function abrirPop() { pop.hidden = false; btn.setAttribute('aria-expanded', 'true'); }
  function mostrarTab(nombre) {
    tabs.forEach(function (t) { t.classList.toggle('activo', t.getAttribute('data-tab') === nombre); });
    Object.keys(vistas).forEach(function (k) { if (vistas[k]) vistas[k].hidden = k !== nombre; });
  }
  function cerrarModal() { if (fondo) fondo.hidden = true; }
  function llenarDispositivo() {
    var nav = navigator.userAgent || '';
    var so = 'This device';
    if (/Windows/i.test(nav)) so = 'Windows';
    else if (/Mac OS X|Macintosh/i.test(nav)) so = 'macOS';
    else if (/Android/i.test(nav)) so = 'Android';
    else if (/iPhone|iPad|iPod/i.test(nav)) so = 'iOS';
    else if (/Linux/i.test(nav)) so = 'Linux';
    var m;
    var navegador = 'Browser';
    if ((m = nav.match(/Edg[/]([0-9.]+)/))) navegador = 'Edge ' + m[1];
    else if ((m = nav.match(/OPR[/]([0-9.]+)/))) navegador = 'Opera ' + m[1];
    else if ((m = nav.match(/Firefox[/]([0-9.]+)/))) navegador = 'Firefox ' + m[1];
    else if ((m = nav.match(/Chrome[/]([0-9.]+)/))) navegador = 'Chrome ' + m[1];
    else if ((m = nav.match(/Version[/]([0-9.]+).*Safari/))) navegador = 'Safari ' + m[1];
    var elSo = document.getElementById('devSo');
    var elNav = document.getElementById('devNav');
    var elHora = document.getElementById('devHora');
    if (elSo) elSo.textContent = so;
    if (elNav) elNav.textContent = navegador;
    if (elHora) elHora.textContent = 'Today at ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  }
  btn.addEventListener('click', function (e) { e.stopPropagation(); if (pop.hidden) abrirPop(); else cerrarPop(); });
  document.addEventListener('click', function (e) { if (!mn.contains(e.target)) cerrarPop(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { cerrarPop(); cerrarModal(); } });
  tabs.forEach(function (t) { t.addEventListener('click', function () { mostrarTab(t.getAttribute('data-tab')); }); });
  var op = document.getElementById('opGestionar');
  if (op) op.addEventListener('click', function () { cerrarPop(); if (fondo) { mostrarTab('perfil'); llenarDispositivo(); fondo.hidden = false; } });
  var x = document.getElementById('cuentaCerrar');
  if (x) x.addEventListener('click', cerrarModal);
  if (fondo) fondo.addEventListener('click', function (e) { if (e.target === fondo) cerrarModal(); });
  if (fondo && /[?&]cuenta=1(?:&|$)/.test(location.search)) {
    mostrarTab('perfil');
    llenarDispositivo();
    fondo.hidden = false;
    try { history.replaceState(null, '', location.pathname + location.hash); } catch (e) { }
  }
})();
</script>
{% endif %}
<script>
(function () {
  var CL_VERSION = 'v2';
  var CLAVE = '24brief-changelog';
  var fondo = document.getElementById('clFondo');
  if (!fondo) return;
  var btn = document.getElementById('versionBtn');
  function abrir() { fondo.hidden = false; document.body.style.overflow = 'hidden'; }
  function cerrar() {
    fondo.hidden = true;
    document.body.style.overflow = '';
    try { localStorage.setItem(CLAVE, CL_VERSION); } catch (e) { }
  }
  if (btn) btn.addEventListener('click', abrir);
  var x = document.getElementById('clCerrar');
  if (x) x.addEventListener('click', cerrar);
  var ok = document.getElementById('clOk');
  if (ok) ok.addEventListener('click', cerrar);
  fondo.addEventListener('click', function (e) { if (e.target === fondo) cerrar(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !fondo.hidden) cerrar(); });
  var visto = null;
  try { visto = localStorage.getItem(CLAVE); } catch (e) { }
  if (visto !== CL_VERSION) abrir();
})();
</script>
</body>
</html>
"""


LOGIN = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>24Brief · Sign in with Discord</title>
<link rel="icon" type="image/png" href="/logo.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300..900&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
  :root {
    --paper: #f4eddc;
    --paper2: #fbf7ec;
    --paper3: #e9dfc6;
    --ink: #15213b;
    --ink2: #3c4a68;
    --muted: #6d6654;
    --line: #cdbf9f;
    --magenta: #c2185b;
    --magenta-h: #e11d6c;
    --magenta-fill: #c2185b;
    --magenta-fill-h: #e11d6c;
    --magenta-soft: rgba(194, 24, 91, .07);
    --magenta-line: rgba(194, 24, 91, .55);
    --surface: #fffdf6;
    --grid: rgba(21, 33, 59, .05);
    --shadow-card: rgba(21, 33, 59, .12);
    --shadow-soft: rgba(21, 33, 59, .16);
    --danger: #b91c1c;
  }
  html[data-theme="dark"] {
    --paper: #0c1322;
    --paper2: #121b30;
    --paper3: #1d2a45;
    --ink: #efe8d5;
    --ink2: #c2c9dc;
    --muted: #8e97ae;
    --line: #2d3b58;
    --magenta: #f0468a;
    --magenta-h: #ff5c9c;
    --magenta-fill: #d92678;
    --magenta-fill-h: #ec4a90;
    --magenta-soft: rgba(240, 70, 138, .14);
    --magenta-line: rgba(240, 70, 138, .6);
    --surface: #0f1729;
    --grid: rgba(239, 232, 214, .045);
    --shadow-card: rgba(0, 0, 0, .45);
    --shadow-soft: rgba(0, 0, 0, .5);
    --danger: #f87171;
  }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; display: flex; flex-direction: column; background-color: var(--paper); background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px); background-size: 30px 30px; color: var(--ink); font-family: "Outfit", "Segoe UI", system-ui, sans-serif; -webkit-font-smoothing: antialiased; transition: background-color .2s, color .2s; }
  .barra { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 16px 26px; }
  .volver { display: inline-flex; align-items: center; gap: 8px; color: var(--muted); text-decoration: none; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; transition: color .15s; }
  .volver:hover { color: var(--magenta); }
  .tema-btn { display: grid; place-items: center; width: 38px; height: 38px; padding: 0; border-radius: 10px; border: 1.5px solid var(--ink); background: var(--paper2); color: var(--ink); cursor: pointer; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s, background .15s, color .15s; flex-shrink: 0; }
  .tema-btn:hover { background: var(--surface); color: var(--magenta); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .tema-btn svg { width: 19px; height: 19px; display: block; }
  .tema-btn .ico-luna { display: none; }
  html[data-theme="dark"] .tema-btn .ico-sol { display: none; }
  html[data-theme="dark"] .tema-btn .ico-luna { display: block; }
  .escena { flex: 1; display: flex; align-items: center; justify-content: center; padding: 8px 24px 46px; }
  .boleto { display: grid; grid-template-columns: minmax(0, 1.08fr) minmax(0, 1fr); width: min(1000px, 100%); border: 2px solid var(--ink); border-radius: 20px; background: var(--paper2); box-shadow: 8px 8px 0 var(--shadow-card); }
  .talon { position: relative; display: flex; flex-direction: column; justify-content: space-between; gap: 34px; min-height: 540px; padding: 32px 34px 28px; border-radius: 18px 0 0 18px; color: #f7f3e8; background: linear-gradient(180deg, rgba(8, 12, 22, .5) 0%, rgba(8, 12, 22, .72) 55%, rgba(8, 12, 22, .92) 100%), #15213b url("/login-bg.webp") center 62% / cover no-repeat; }
  .talon-top { display: flex; align-items: center; gap: 11px; }
  .talon-top img { width: 44px; height: 44px; border-radius: 11px; display: block; background: #fbf7ec; box-shadow: 3px 3px 0 #e11d6c; flex-shrink: 0; }
  .talon-marca { font-size: 25px; font-weight: 800; letter-spacing: -.03em; line-height: 1; color: #fff; }
  .talon-marca i { font-style: normal; color: #ff5c9c; }
  .talon-marca small { display: block; font-size: 9.5px; font-weight: 700; letter-spacing: .22em; text-transform: uppercase; color: rgba(255, 255, 255, .62); margin-top: 4px; }
  .talon-medio { display: flex; flex-direction: column; align-items: flex-start; }
  .tk-eyebrow { display: inline-flex; align-items: center; gap: 8px; padding: 5px 11px; border-radius: 6px; border: 1.5px solid #ffc93c; background: rgba(255, 201, 60, .12); color: #ffc93c; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; }
  .talon h1 { margin: 16px 0 12px; font-size: clamp(34px, 4.2vw, 52px); font-weight: 800; letter-spacing: -.04em; line-height: 1.0; color: #fff; text-shadow: 0 4px 26px rgba(0, 0, 0, .45); }
  .talon h1 em { font-style: normal; color: #ff5c9c; }
  .talon p { margin: 0; max-width: 420px; font-size: 14.5px; line-height: 1.6; color: rgba(247, 243, 232, .84); }
  .tk-pie { display: flex; align-items: center; gap: 10px; padding-top: 18px; border-top: 1.5px dashed rgba(255, 255, 255, .28); }
  .tk-aerop { flex: 1; padding: 8px 12px; border-radius: 10px; background: rgba(8, 12, 22, .62); border: 1px solid rgba(255, 255, 255, .12); }
  .tk-aerop small { display: block; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 8.5px; font-weight: 600; letter-spacing: .18em; text-transform: uppercase; color: rgba(247, 243, 232, .55); margin-bottom: 2px; }
  .tk-aerop b { display: block; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 21px; font-weight: 600; letter-spacing: .04em; color: #ffc93c; line-height: 1.15; }
  .tk-flecha { color: #38bdf8; font-size: 17px; flex-shrink: 0; }
  .puerta { position: relative; display: flex; flex-direction: column; justify-content: center; padding: 40px 42px 34px; border-left: 2px dashed var(--line); border-radius: 0 18px 18px 0; background: var(--paper2); }
  .puerta::before, .puerta::after { content: ""; position: absolute; left: -15px; width: 26px; height: 26px; border-radius: 50%; background: var(--paper); border: 2px solid var(--ink); }
  .puerta::before { top: -15px; }
  .puerta::after { bottom: -15px; }
  .kicker { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .2em; text-transform: uppercase; color: var(--magenta); }
  .puerta h2 { margin: 10px 0; font-size: clamp(26px, 3vw, 34px); font-weight: 800; letter-spacing: -.03em; line-height: 1.05; color: var(--ink); }
  .puerta h2 em { font-style: normal; color: var(--magenta); }
  .puerta-sub { margin: 0 0 22px; font-size: 14px; line-height: 1.6; color: var(--ink2); }
  .terms { display: flex; align-items: flex-start; gap: 12px; margin: 0 0 16px; padding: 14px 16px; border: 1.5px dashed var(--line); border-radius: 12px; background: var(--surface); color: var(--ink2); font-size: 13.5px; font-weight: 500; line-height: 1.55; cursor: pointer; user-select: none; transition: border-color .15s; }
  .terms:hover { border-color: var(--magenta-line); }
  .terms input { -webkit-appearance: none; appearance: none; width: 20px; height: 20px; margin: 1px 0 0; flex-shrink: 0; border: 1.5px solid var(--ink); border-radius: 5px; background: var(--paper2); cursor: pointer; display: grid; place-items: center; transition: background .15s, border-color .15s; }
  .terms input::after { content: ""; width: 10px; height: 5px; border-left: 2.5px solid #fff; border-bottom: 2.5px solid #fff; transform: rotate(-45deg) translate(1px, -1px) scale(0); transition: transform .12s; }
  .terms input:checked { background: var(--magenta-fill); border-color: var(--magenta); }
  .terms input:checked::after { transform: rotate(-45deg) translate(1px, -1px) scale(1); }
  .terms input:focus-visible { outline: 2px solid var(--magenta); outline-offset: 2px; }
  .terms a { color: var(--magenta); font-weight: 700; text-decoration: underline; text-underline-offset: 2px; }
  .terms a:hover { color: var(--magenta-h); }
  .dc-btn { width: 100%; display: inline-flex; align-items: center; justify-content: center; gap: 12px; padding: 15px 22px; border: 2px solid var(--ink); border-radius: 12px; background: #5865f2; color: #fff; font: inherit; font-size: 16.5px; font-weight: 700; letter-spacing: .01em; cursor: pointer; text-decoration: none; box-shadow: 4px 4px 0 var(--ink); transition: background .15s, transform .12s, box-shadow .12s, opacity .15s; }
  .dc-btn:hover:not(:disabled) { background: #4752c4; transform: translate(-1px, -1px); box-shadow: 5px 5px 0 var(--ink); }
  .dc-btn:active:not(:disabled) { transform: translate(0, 0); box-shadow: 4px 4px 0 var(--ink); }
  .dc-btn:disabled { opacity: .42; cursor: not-allowed; box-shadow: 2px 2px 0 var(--shadow-soft); }
  .dc-btn svg { width: 22px; height: 22px; flex-shrink: 0; }
  .puerta-pie { display: flex; justify-content: space-between; align-items: center; gap: 10px 18px; flex-wrap: wrap; margin-top: 20px; padding-top: 16px; border-top: 1.5px dashed var(--line); }
  .puerta-pie a { color: var(--ink); text-decoration: none; font-size: 12.5px; font-weight: 600; border-bottom: 1.5px solid var(--line); transition: color .15s, border-color .15s; }
  .puerta-pie a:hover { color: var(--magenta); border-color: var(--magenta); }
  .caja { width: 100%; max-width: 680px; padding: 30px 32px; border: 2px solid var(--ink); border-radius: 18px; background: var(--paper2); box-shadow: 7px 7px 0 var(--shadow-card); }
  .marca-login { display: flex; width: fit-content; align-items: center; gap: 10px; text-decoration: none; margin-bottom: 16px; }
  .marca-login img { width: 42px; height: 42px; border-radius: 10px; display: block; background: #fbf7ec; box-shadow: 3px 3px 0 var(--magenta); }
  .marca-login span { font-size: 23px; font-weight: 800; letter-spacing: -.03em; color: var(--ink); line-height: 1; }
  .marca-login em { font-style: normal; color: var(--magenta); }
  .caja h1 { margin: 0 0 10px; font-size: clamp(28px, 4vw, 38px); font-weight: 800; letter-spacing: -.03em; line-height: 1.08; color: var(--ink); }
  .caja h1 em { font-style: normal; color: var(--magenta); }
  .caja p { color: var(--ink2); line-height: 1.6; font-size: 14.5px; margin: 0 0 16px; }
  .caja ol, .caja ul { color: var(--ink2); line-height: 1.65; font-size: 14px; padding-left: 20px; margin: 0 0 20px; }
  .caja li { margin-bottom: 10px; }
  .caja b { color: var(--ink); }
  .caja a:not(.btn) { color: var(--magenta); font-weight: 600; }
  .caja code { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12.5px; background: var(--paper3); border: 1px solid var(--line); border-radius: 5px; padding: 1px 6px; color: var(--ink); }
  .caja pre { margin: 10px 0 0; padding: 14px 16px; background: var(--surface); border: 1.5px solid var(--ink); border-radius: 10px; box-shadow: inset 4px 0 0 var(--magenta); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12.5px; line-height: 1.55; color: var(--ink); white-space: pre-wrap; word-break: break-word; }
  .btn { display: inline-flex; align-items: center; gap: 10px; margin-top: 6px; padding: 13px 22px; border: 2px solid var(--ink); border-radius: 11px; background: #5865f2; color: #fff; text-decoration: none; font-size: 13.5px; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; box-shadow: 4px 4px 0 var(--ink); transition: background .15s, transform .12s, box-shadow .12s; }
  .btn:hover { background: #4752c4; transform: translate(-1px, -1px); box-shadow: 5px 5px 0 var(--ink); color: #fff; }
  .btn svg { width: 18px; height: 18px; }
  .error { margin: 0 0 18px; padding: 12px 14px; border: 1.5px solid var(--danger); background: rgba(185, 28, 28, .08); color: var(--danger); font-size: 13.5px; font-weight: 600; line-height: 1.5; border-radius: 10px; }
  @media (max-width: 860px) {
    .boleto { grid-template-columns: minmax(0, 1fr); }
    .talon { min-height: 0; padding: 26px 24px 24px; gap: 22px; border-radius: 18px 18px 0 0; }
    .talon h1 { font-size: clamp(30px, 7vw, 40px); }
    .puerta { border-left: 0; border-top: 2px dashed var(--line); border-radius: 0 0 18px 18px; padding: 28px 24px 26px; }
    .puerta::before, .puerta::after { display: none; }
  }
  @media (max-width: 480px) {
    .barra { padding: 12px 16px; }
    .escena { padding: 6px 14px 32px; }
    .talon { padding: 22px 18px 20px; }
    .puerta { padding: 24px 18px 22px; }
    .caja { padding: 22px 18px; }
  }
</style>
<script>try { if (localStorage.getItem('24brief-tema') === 'dark') document.documentElement.setAttribute('data-theme', 'dark'); } catch (e) { }</script>
</head>
<body>
<div class="barra">
  <a class="volver" href="/">&larr; Back to 24Brief</a>
  <button type="button" class="tema-btn" id="temaBtn" aria-pressed="false" aria-label="Switch to dark mode" title="Switch to dark mode">
    <svg class="ico-sol" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.6M12 18.9v2.6M4.9 4.9l1.9 1.9M17.2 17.2l1.9 1.9M2.5 12h2.6M18.9 12h2.6M4.9 19.1l1.9-1.9M17.2 6.8l1.9-1.9"/></svg>
    <svg class="ico-luna" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.5 14.2A8.6 8.6 0 0 1 9.8 3.5a8.6 8.6 0 1 0 10.7 10.7z"/></svg>
  </button>
</div>
{% if error or listo or falta_guild %}
<main class="escena">
  <div class="caja">
    <a class="marca-login" href="/">
      <img src="/logo.png" alt="24Brief logo">
      <span>24<em>Brief</em></span>
    </a>
    {% if error %}
    <h1>Sign-in <em>problem</em></h1>
    <div class="error">{{ error }}</div>
    <a class="btn" href="/login/discord">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
      Try again
    </a>
    {% elif listo %}
    <h1>Discord sign-in <em>setup</em></h1>
    <p>To sign in with Discord, 24Brief needs a Discord application's Client ID, Client Secret and the ATC24 server ID. You only have to do this once.</p>
    <ol>
      <li>Open the <a href="https://discord.com/developers/applications" target="_blank" rel="noopener">Discord Developer Portal</a>, press <b>New Application</b> and give it any name (for example <b>24Brief</b>).</li>
      <li>Go to <b>OAuth2</b>, copy the <b>Client ID</b>, press <b>Reset Secret</b> and copy the <b>Client Secret</b>.</li>
      <li>In the same <b>OAuth2</b> page, under <b>Redirects</b>, add this exact URL:
        <pre>{{ redirect }}</pre>
      </li>
      <li>In Discord, open <b>User Settings &rarr; Advanced</b> and turn on <b>Developer Mode</b>. Then right-click the <b>ATC24</b> server icon and press <b>Copy Server ID</b>.</li>
      <li>In the folder that contains <code>app.py</code> (Downloads), create a file named <code>discord.json</code> with:
        <pre>{
  "client_id": "YOUR_CLIENT_ID",
  "client_secret": "YOUR_CLIENT_SECRET",
  "guild_id": "ATC24_SERVER_ID"
}</pre>
        Or set the environment variables <code>DISCORD_CLIENT_ID</code>, <code>DISCORD_CLIENT_SECRET</code> and <code>DISCORD_GUILD_ID</code> instead.
      </li>
      <li>Come back here and press <b>Sign in with Discord</b>. No bot, no privileged intents: 24Brief asks for the <code>identify</code>, <code>guilds</code> and <code>guilds.members.read</code> scopes (your username, the servers you are in, and your nickname in the ATC24 server) and refuses to sign in anyone who is not a member of the ATC24 server.</li>
    </ol>
    <a class="btn" href="/login/discord">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
      Sign in with Discord
    </a>
    {% elif falta_guild %}
    <h1>One last <em>step</em></h1>
    <p>24Brief only lets members of the ATC24 Discord server sign in, so it needs the server's ID to check that. Your Client ID and Client Secret are already set.</p>
    <ol>
      <li>In Discord, open <b>User Settings &rarr; Advanced</b> and turn on <b>Developer Mode</b>.</li>
      <li>Right-click the <b>ATC24</b> server icon in the server list and press <b>Copy Server ID</b>.</li>
      <li>Open <code>discord.json</code> (in the folder with <code>app.py</code>) and put that number in the <code>guild_id</code> field:
        <pre>{
  "client_id": "YOUR_CLIENT_ID",
  "client_secret": "YOUR_CLIENT_SECRET",
  "guild_id": "PASTE_SERVER_ID_HERE"
}</pre>
        Or set the environment variable <code>DISCORD_GUILD_ID</code> instead.
      </li>
      <li>Come back here and press <b>Sign in with Discord</b>. Discord will list the <code>guilds</code> ("Check in what servers you are") and <code>guilds.members.read</code> ("See your nickname in a server") permissions — allow them so 24Brief can verify that you are in ATC24 and read your nickname there.</li>
    </ol>
    <a class="btn" href="/login/discord">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
      Sign in with Discord
    </a>
    {% endif %}
  </div>
</main>
{% else %}
<main class="escena">
  <div class="boleto">
    <section class="talon">
      <div class="talon-top">
        <img src="/logo.png" alt="24Brief logo">
        <span class="talon-marca">24<i>Brief</i><small>Flight Dispatch</small></span>
      </div>
      <div class="talon-medio">
        <span class="tk-eyebrow">Pilot client &middot; Discord sign-in</span>
        <h1>Cleared for <em>departure.</em></h1>
        <p>Sign in with Discord to open the briefing desk: automatic routes, AeroNav charts, a SimBrief-style OFP and live traffic.</p>
      </div>
      <div class="tk-pie" aria-hidden="true">
        <div class="tk-aerop"><small>Departure</small><b>IPPH</b></div>
        <span class="tk-flecha">&#9992;</span>
        <div class="tk-aerop"><small>Arrival</small><b>IKFL</b></div>
      </div>
    </section>
    <section class="puerta">
      <span class="kicker">Pilot client access</span>
      <h2>Sign in to <em>continue</em></h2>
      <p class="puerta-sub">Use your Discord account. 24Brief reads your Discord name and takes your Roblox username from your ATC24 server nickname so your aircraft is highlighted on the map.</p>
      <form class="gate-form" method="get" action="/login/discord">
        <label class="terms" for="acepto">
          <input type="checkbox" id="acepto" name="acepto" value="1" required>
          <span>I agree to the <a href="/terms" target="_blank" rel="noopener">Terms of Service</a> and <a href="/privacy" target="_blank" rel="noopener">Privacy Policy</a>.</span>
        </label>
        <button class="dc-btn" id="dcBtn" type="submit" disabled>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
          Login with Discord
        </button>
      </form>
      <div class="puerta-pie">
        <a href="/terms" target="_blank" rel="noopener">Terms of Service</a>
        <a href="/privacy" target="_blank" rel="noopener">Privacy Policy</a>
        <a href="https://status.awdevhardware.org/" target="_blank" rel="noopener">Server Status</a>
      </div>
    </section>
  </div>
</main>
{% endif %}
<script>
(function () {
  var temaBtn = document.getElementById('temaBtn');
  function aplicarTema(tema) {
    if (tema === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
    else document.documentElement.removeAttribute('data-theme');
    if (temaBtn) {
      temaBtn.setAttribute('aria-pressed', tema === 'dark' ? 'true' : 'false');
      temaBtn.setAttribute('aria-label', tema === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
      temaBtn.title = tema === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
    }
  }
  function temaGuardado() {
    try { return localStorage.getItem('24brief-tema') === 'dark' ? 'dark' : 'light'; } catch (e) { return 'light'; }
  }
  aplicarTema(temaGuardado());
  if (temaBtn) temaBtn.addEventListener('click', function () {
    var nuevo = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('24brief-tema', nuevo); } catch (e) { }
    aplicarTema(nuevo);
  });
  var cb = document.getElementById('acepto');
  var bt = document.getElementById('dcBtn');
  if (!cb || !bt) return;
  function sync() { bt.disabled = !cb.checked; }
  cb.addEventListener('change', sync);
  sync();
})();
</script>
</body>
</html>
"""


LEGAL = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>24Brief &middot; {{ titulo }}</title>
<link rel="icon" type="image/png" href="/logo.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300..900&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
  :root { --paper: #f4eddc; --paper2: #fbf7ec; --ink: #15213b; --ink2: #3c4a68; --muted: #6d6654; --line: #cdbf9f; --magenta: #c2185b; --surface: #fffdf6; --grid: rgba(21, 33, 59, .05); --shadow: rgba(21, 33, 59, .12); --magenta-soft: rgba(194, 24, 91, .07); --shadow-soft: rgba(21, 33, 59, .16); }
  html[data-theme="dark"] { --paper: #0c1322; --paper2: #121b30; --ink: #efe8d5; --ink2: #c2c9dc; --muted: #8e97ae; --line: #2d3b58; --magenta: #f0468a; --surface: #0f1729; --grid: rgba(239, 232, 214, .045); --shadow: rgba(0, 0, 0, .45); --magenta-soft: rgba(240, 70, 138, .14); --shadow-soft: rgba(0, 0, 0, .5); }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; background-color: var(--paper); background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px); background-size: 30px 30px; color: var(--ink); font-family: "Outfit", "Segoe UI", system-ui, sans-serif; -webkit-font-smoothing: antialiased; transition: background-color .2s, color .2s; }
  a { color: var(--magenta); font-weight: 600; }
  header { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding: 14px 24px; border-bottom: 2px solid var(--ink); }
  .marca { display: flex; align-items: center; gap: 11px; text-decoration: none; }
  .marca img { width: 40px; height: 40px; border-radius: 10px; display: block; background: #fbf7ec; box-shadow: 3px 3px 0 var(--magenta); }
  .marca span { font-size: 24px; font-weight: 800; letter-spacing: -.03em; color: var(--ink); line-height: 1; }
  .marca em { font-style: normal; color: var(--magenta); }
  .pill { display: inline-flex; align-items: center; gap: 8px; padding: 8px 14px; border-radius: 9px; border: 1.5px solid var(--ink); background: var(--paper2); color: var(--ink); font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; cursor: pointer; text-decoration: none; box-shadow: 2px 2px 0 var(--shadow-soft); transition: background .15s, color .15s, transform .15s, box-shadow .12s; white-space: nowrap; }
  .pill:hover { background: var(--ink); color: var(--paper); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  main { max-width: 860px; margin: 0 auto; padding: 40px 24px 28px; }
  .eyebrow { display: inline-flex; padding: 5px 11px; border-radius: 6px; border: 1.5px solid var(--magenta); background: var(--magenta-soft); color: var(--magenta); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; }
  h1 { margin: 14px 0 8px; font-size: clamp(30px, 4.5vw, 46px); line-height: 1.05; font-weight: 800; letter-spacing: -.03em; color: var(--ink); }
  h1 em { font-style: normal; color: var(--magenta); }
  .fecha { margin: 0 0 24px; color: var(--muted); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11.5px; }
  .caja { background: var(--paper2); border: 1.5px solid var(--ink); border-radius: 14px; padding: 28px 30px; box-shadow: 5px 5px 0 var(--shadow); }
  h2 { margin: 26px 0 8px; font-size: 19px; font-weight: 800; letter-spacing: -.02em; color: var(--ink); }
  .caja h2:first-child { margin-top: 0; }
  p, li { color: var(--ink2); font-size: 14.5px; line-height: 1.65; }
  p { margin: 0 0 12px; }
  ul { margin: 0 0 12px; padding-left: 20px; }
  li { margin-bottom: 7px; }
  b { color: var(--ink); }
  code { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12px; background: var(--surface); border: 1px solid var(--line); border-radius: 5px; padding: 1px 6px; color: var(--ink); }
  footer { max-width: 860px; margin: 0 auto; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; padding: 0 24px 34px; color: var(--muted); font-size: 12.5px; }
  .pills { display: flex; gap: 8px; flex-wrap: wrap; }
  .pills .pill { padding: 6px 12px; font-size: 10.5px; }
</style>
<script>try { if (localStorage.getItem('24brief-tema') === 'dark') document.documentElement.setAttribute('data-theme', 'dark'); } catch (e) { }</script>
</head>
<body>
<header>
  <a class="marca" href="/"><img src="/logo.png" alt="24Brief logo"><span>24<em>Brief</em></span></a>
  <a class="pill" href="/">&larr; Back to 24Brief</a>
</header>
<main>
  <span class="eyebrow">Legal</span>
  {% if tipo == 'privacy' %}
  <h1>Privacy <em>Policy</em></h1>
  <p class="fecha">Last updated: December 23, 2026</p>
  <div class="caja">
    <p>24Brief is a free, unofficial flight-dispatch and briefing web app for the ATC24 community (PTFS on Roblox). This page explains what information 24Brief handles when you use it. In short: there are no 24Brief accounts, no analytics and no advertising, and nothing is sold or shared for marketing.</p>

    <h2>1. Information you enter</h2>
    <p>The flight form asks for callsign, aircraft, origin, destination, flight level and rules. These values are used to build your briefing and are passed to the data sources that need them (24data for airport information, AeroNav for routes and charts). The form is submitted in the page address, so these values appear in the URL &mdash; please don't type personal information into the form fields.</p>

    <h2>2. Signing in with Discord (required for the pilot client)</h2>
    <p>The pilot client requires signing in with Discord. When you press <b>Sign in with Discord</b>, 24Brief asks Discord for the <code>identify</code>, <code>guilds</code> and <code>guilds.members.read</code> scopes. They are used only to:</p>
    <ul>
      <li>read your Discord username;</li>
      <li>check that you are a member of the ATC24 Discord server (sign-in is refused otherwise);</li>
      <li>read your nickname in that server, where the part before a <code>|</code> is taken as your Roblox username so your aircraft can be highlighted on the map.</li>
    </ul>
    <p>24Brief never sees your Discord password. Only your Discord username and the Roblox username read from the nickname are kept, inside a signed session cookie in your browser. They are not stored in a database, sold or shared. Discord processes the sign-in itself under Discord's own Privacy Policy.</p>

    <h2>3. Live traffic and public data</h2>
    <p>Aircraft positions, callsigns, player names, filed flight plans, online controllers and ATIS come from the public 24data feed and are shown as they arrive. Charts, routes and map tiles come from AeroNav Charts. 24Brief does not control this data and shows it as-is.</p>

    <h2>4. Cookies and local storage</h2>
    <ul>
      <li><b>Session cookie:</b> set only after a successful Discord sign-in. It holds your Discord username and linked Roblox username and is needed to keep you signed in. It is removed when you sign out (<code>/logout</code>) or clear cookies.</li>
      <li><b>Local storage:</b> the <code>24brief-tema</code> key remembers whether you chose light or dark mode. It stays in your browser and is not sent to the server.</li>
    </ul>
    <p>There are no tracking, analytics or advertising cookies.</p>

    <h2>5. Third-party services</h2>
    <p>To work, 24Brief contacts the following services, each governed by its own privacy policy:</p>
    <ul>
      <li><b>24data</b> (24data.ptfs.app) &mdash; live traffic, flight plans, controllers and ATIS.</li>
      <li><b>AeroNav Charts</b> (aeronav.space) &mdash; routes, navdata and map tiles; the chart catalog and images are read from the public AeroNav Charts Google Drive folder (drive.google.com / googleusercontent.com), and fonts through Google Fonts.</li>
      <li><b>Discord</b> (discord.com) &mdash; sign-in required to use the pilot client.</li>
      <li><b>GitHub</b> (github.com) &mdash; source code and project page, and the hosting provider that runs the app.</li>
    </ul>

    <h2>6. Retention</h2>
    <p>Your session cookie lasts until you sign out or clear it. On the server, live data and recently seen flight plans are kept in memory (plans for about six hours, so they can be matched to live aircraft) and are lost on restart. When 24Brief is run locally by its owner, the flight-plan cache is also saved to a local file on that computer. The hosting provider may keep standard server logs.</p>

    <h2>7. Your choices</h2>
    <p>You can use 24Brief without signing in, sign out at any time, clear cookies and clear local storage. Because there is no account database, there is nothing stored about you on the server to request or download.</p>

    <h2>8. Your rights</h2>
    <p>Depending on where you live, you may have additional rights over your personal data. In Colombia, for example, your personal data is protected by the Habeas Data law (Law 1581 of 2012) and Decree 1377 of 2013, and you have the following rights over your personal data:</p>
    <ul>
      <li><b>Access</b> to the personal data we hold about you, and a copy of it.</li>
      <li><b>Rectification</b> of inaccurate or incomplete data.</li>
      <li><b>Erasure</b> of your data, subject to the limits below.</li>
      <li><b>Restriction</b> of processing in certain cases.</li>
      <li><b>Portability</b> of data you provided to us, in a commonly used format.</li>
      <li><b>Objection</b> to processing based on our legitimate interests.</li>
      <li><b>Withdrawal of consent</b> at any time, for processing based on consent. Withdrawing does not affect processing done before.</li>
      <li><b>Complaint to a supervisory authority.</b> In Colombia this is the Superintendencia de Industria y Comercio (<a href="https://www.sic.gov.co" target="_blank" rel="noopener">sic.gov.co</a>).</li>
    </ul>
    <p>To exercise any of these rights you can email <a href="mailto:isaacaviador1@gmail.com">isaacaviador1@gmail.com</a> or contact us through the GitHub page linked below. Because 24Brief does not keep an account database, in practice the data we hold is limited to the session cookie in your browser and, in the local version, the flight-plan cache on the owner's computer; signing out and clearing cookies and local storage removes your data from your browser.</p>

    <h2>9. Children</h2>
    <p>24Brief is not directed at children under 13 (or the minimum age required to use Discord or Roblox in your country).</p>

    <h2>10. Changes to this policy</h2>
    <p>This policy may be updated from time to time; the date at the top shows the latest version.</p>

    <h2>11. Contact</h2>
    <p>Questions about privacy can be sent by email to <a href="mailto:isaacaviador1@gmail.com">isaacaviador1@gmail.com</a> or raised on the project's GitHub page: <a href="https://github.com/isaac-9995/24brief/issues" target="_blank" rel="noopener">github.com/isaac-9995/24brief</a>.</p>
  </div>
  {% else %}
  <h1>Terms of <em>Service</em></h1>
  <p class="fecha">Last updated: December 23, 2026</p>
  <div class="caja">
    <p>By using 24Brief you agree to these terms. If you do not agree, please do not use the app.</p>

    <h2>1. What 24Brief is</h2>
    <p>24Brief is a free, open-source, unofficial flight-dispatch and briefing tool for the ATC24 community on PTFS (Roblox). It is not affiliated with, endorsed by or sponsored by ATC24, PTFS, Roblox, 24data, AeroNav Charts or Discord. All names and marks belong to their owners.</p>
    <p><b>Not for real-world aviation.</b> Routes, charts, flight levels, distances, times and all other information are provided for a Roblox game. Never use them for real flight planning or navigation.</p>

    <h2>2. Acceptable use</h2>
    <ul>
      <li>Do not break the law or these terms.</li>
      <li>Do not overload, scrape, disrupt or try to bypass the limits or security of 24Brief or of the services behind it (24data, AeroNav, Discord).</li>
      <li>Do not use 24Brief to harass others or to misuse other players' information or Discord identity.</li>
      <li>Do not present 24Brief as an official ATC24, PTFS, AeroNav or 24data service.</li>
    </ul>

    <h2>3. Discord sign-in</h2>
    <p>Signing in is required to use the pilot client and is only available to members of the ATC24 Discord server. You are responsible for your own Discord account. Access may be refused or removed, for example if you leave the server or breach these terms.</p>

    <h2>4. Third-party data</h2>
    <p>Traffic, ATIS, flight plans, charts and routes come from public 24data and AeroNav data and from what you type into the form. They may be inaccurate, incomplete or out of date, and they may change at any time. Always check against the official in-game information.</p>

    <h2>5. Availability and changes</h2>
    <p>24Brief is provided free of charge, &ldquo;as is&rdquo; and &ldquo;as available&rdquo;, without warranties of any kind. Features may change, break or be removed, and the app may be unavailable at any time, without notice. Cached data may be reset.</p>

    <h2>6. Limitation of liability</h2>
    <p>To the maximum extent permitted by law, 24Brief and its contributors are not liable for any indirect, incidental or consequential damages, loss of data, or losses arising from the use of or inability to use the app. Nothing in these terms limits liability that cannot be limited by law.</p>

    <h2>7. Intellectual property</h2>
    <p>The 24Brief source code is published on GitHub. Data, chart images and marks from 24data, AeroNav, PTFS, Roblox and Discord belong to their respective owners and may not be copied except as their own terms allow.</p>

    <h2>8. Termination</h2>
    <p>Access may be suspended or refused if these terms are breached.</p>

    <h2>9. Changes to these terms</h2>
    <p>These terms may be updated from time to time; the date at the top shows the latest version. Continuing to use 24Brief after a change means you accept the updated terms.</p>

    <h2>10. Contact</h2>
    <p>Questions about these terms can be sent by email to <a href="mailto:isaacaviador1@gmail.com">isaacaviador1@gmail.com</a> or raised on the project's GitHub page: <a href="https://github.com/isaac-9995/24brief/issues" target="_blank" rel="noopener">github.com/isaac-9995/24brief</a>.</p>
  </div>
  {% endif %}
</main>
<footer>
  <span>24Brief &middot; Unofficial planner for ATC24 / PTFS. Not for real-world aviation.</span>
  <div class="pills">
    <a class="pill" href="/privacy">Privacy Policy</a>
    <a class="pill" href="/terms">Terms of Service</a>
    <a class="pill" href="https://status.awdevhardware.org/" target="_blank" rel="noopener">Server Status</a>
  </div>
</footer>
</body>
</html>
"""


INICIO = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>24Brief &middot; Flight dispatch for ATC24</title>
<meta name="description" content="24Brief is the flight dispatch hub for the ATC24 community on PTFS: live traffic, filed flight plans, AeroNav charts and automatic route generation in one pilot client.">
<link rel="icon" type="image/png" href="/logo.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300..900&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
  :root {
    --paper: #f4eddc;
    --paper2: #fbf7ec;
    --paper3: #e9dfc6;
    --ink: #15213b;
    --ink2: #3c4a68;
    --muted: #6d6654;
    --line: #cdbf9f;
    --magenta: #c2185b;
    --magenta-h: #e11d6c;
    --magenta-fill: #c2185b;
    --magenta-fill-h: #e11d6c;
    --surface: #fffdf6;
    --header-bg: rgba(244, 237, 220, .9);
    --grid: rgba(21, 33, 59, .05);
    --shadow-card: rgba(21, 33, 59, .12);
    --shadow-soft: rgba(21, 33, 59, .16);
    --magenta-soft: rgba(194, 24, 91, .07);
    --amber: #ffc93c;
    --cyan: #38bdf8;
  }
  html[data-theme="dark"] {
    --paper: #0c1322;
    --paper2: #121b30;
    --paper3: #1d2a45;
    --ink: #efe8d5;
    --ink2: #c2c9dc;
    --muted: #8e97ae;
    --line: #2d3b58;
    --magenta: #f0468a;
    --magenta-h: #ff5c9c;
    --magenta-fill: #d92678;
    --magenta-fill-h: #ec4a90;
    --surface: #0f1729;
    --header-bg: rgba(12, 19, 34, .88);
    --grid: rgba(239, 232, 214, .045);
    --shadow-card: rgba(0, 0, 0, .45);
    --shadow-soft: rgba(0, 0, 0, .5);
    --magenta-soft: rgba(240, 70, 138, .14);
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body { margin: 0; background-color: var(--paper); background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px); background-size: 30px 30px; color: var(--ink); font-family: "Outfit", "Segoe UI", system-ui, sans-serif; -webkit-font-smoothing: antialiased; transition: background-color .2s, color .2s; }
  a { color: var(--ink); }
  header { position: sticky; top: 0; z-index: 10; display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; padding: 13px 32px; background: var(--header-bg); backdrop-filter: blur(12px); border-bottom: 2px solid var(--ink); }
  .marca { display: flex; align-items: center; gap: 11px; text-decoration: none; }
  .logo-badge { width: 42px; height: 42px; border-radius: 10px; display: block; background: #fbf7ec; box-shadow: 3px 3px 0 var(--magenta); flex-shrink: 0; }
  .marca-txt { font-size: 24px; font-weight: 800; letter-spacing: -.03em; line-height: 1; color: var(--ink); }
  .marca-txt i { font-style: normal; color: var(--magenta); }
  .marca-txt small { display: block; font-size: 9.5px; font-weight: 700; letter-spacing: .22em; text-transform: uppercase; color: var(--muted); margin-top: 4px; }
  .header-izq { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
  .header-der { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .pill { display: inline-flex; align-items: center; gap: 8px; padding: 8px 14px; border-radius: 9px; border: 1.5px solid var(--ink); background: var(--paper2); color: var(--ink); font: inherit; font-size: 11px; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; cursor: pointer; text-decoration: none; transition: background .15s, color .15s, transform .15s, box-shadow .12s; white-space: nowrap; box-shadow: 2px 2px 0 var(--shadow-soft); }
  .pill:hover { background: var(--ink); color: var(--paper); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .pill.amber { background: var(--magenta-fill); color: #fff; }
  .pill.amber:hover { background: var(--magenta-fill-h); color: #fff; }
  .support-pill svg { width: 16px; height: 16px; flex-shrink: 0; color: #5865f2; }
  .support-pill:hover { background: #5865f2; color: #fff; border-color: var(--ink); }
  .support-pill:hover svg { color: #fff; }
  .aero-pill { display: flex; align-items: center; gap: 10px; padding: 6px 14px 6px 7px; border-radius: 10px; background: var(--paper2); border: 1.5px solid var(--ink); color: var(--ink2); text-decoration: none; font-size: 12.5px; font-weight: 600; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s, background .15s, color .15s; }
  .aero-pill b { color: var(--ink); font-weight: 700; }
  .aero-pill img { width: 26px; height: 26px; object-fit: contain; border-radius: 6px; background: #fff; display: block; border: 1px solid var(--line); }
  .aero-pill:hover { background: var(--surface); color: var(--ink); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .tema-btn { display: grid; place-items: center; width: 40px; height: 40px; padding: 0; border-radius: 10px; border: 1.5px solid var(--ink); background: var(--paper2); color: var(--ink); cursor: pointer; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s, background .15s, color .15s; flex-shrink: 0; }
  .tema-btn:hover { background: var(--surface); color: var(--magenta); transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .tema-btn svg { width: 20px; height: 20px; display: block; }
  .tema-btn .ico-luna { display: none; }
  html[data-theme="dark"] .tema-btn .ico-sol { display: none; }
  html[data-theme="dark"] .tema-btn .ico-luna { display: block; }
  .cuenta-mn { position: relative; }
  .avatar-btn { width: 40px; height: 40px; padding: 0; border-radius: 50%; border: 1.5px solid var(--ink); background: var(--paper3); overflow: hidden; cursor: pointer; display: grid; place-items: center; box-shadow: 2px 2px 0 var(--shadow-soft); transition: transform .15s, box-shadow .15s; flex-shrink: 0; }
  .avatar-btn:hover { transform: translate(-1px, -1px); box-shadow: 3px 3px 0 var(--shadow-soft); }
  .avatar-btn img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .avatar-fb { font-size: 16px; font-weight: 800; color: var(--ink); }
  .cuenta-pop { position: absolute; top: calc(100% + 8px); right: 0; z-index: 40; min-width: 216px; padding: 6px; border-radius: 12px; background: var(--paper2); border: 1.5px solid var(--ink); box-shadow: 4px 4px 0 var(--shadow-card); }
  .cuenta-pop[hidden] { display: none; }
  .cuenta-op { display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px 12px; border: 0; border-radius: 8px; background: transparent; color: var(--ink2); font: inherit; font-size: 13.5px; font-weight: 600; text-decoration: none; cursor: pointer; text-align: left; white-space: nowrap; }
  .cuenta-op svg { width: 18px; height: 18px; flex-shrink: 0; }
  .cuenta-op:hover { background: var(--paper3); color: var(--ink); }
  .cuenta-op.salir { position: relative; margin-top: 6px; color: var(--magenta); }
  .cuenta-op.salir::before { content: ""; position: absolute; left: 8px; right: 8px; top: -4px; border-top: 1px dashed var(--line); }
  .cuenta-op.salir:hover { background: var(--paper3); color: var(--magenta); }
  .hero { max-width: 1160px; margin: 0 auto; padding: 64px 32px 28px; display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 40px; align-items: center; }
  .eyebrow { display: inline-flex; align-items: center; gap: 8px; padding: 5px 11px; border-radius: 6px; border: 1.5px solid var(--magenta); background: var(--magenta-soft); color: var(--magenta); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase; }
  .hero h1 { margin: 18px 0 14px; font-size: clamp(38px, 5vw, 68px); line-height: 1.0; font-weight: 800; letter-spacing: -.04em; color: var(--ink); }
  .hero h1 em { font-style: normal; color: var(--magenta); }
  .hero p { margin: 0; color: var(--ink2); font-size: 16.5px; line-height: 1.6; max-width: 560px; }
  .acciones { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 26px; }
  .acciones .pill { padding: 12px 18px; font-size: 12px; box-shadow: 4px 4px 0 var(--ink); border-width: 2px; }
  .acciones .pill:hover { transform: translate(-1px, -1px); box-shadow: 5px 5px 0 var(--ink); }
  .nota { margin-top: 14px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 11px; color: var(--muted); }
  .panel { border: 2px solid var(--ink); border-radius: 14px; overflow: hidden; box-shadow: 6px 6px 0 var(--shadow-card); background: #3b5a7e; color: #f7f3e8; }
  .panel-top { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; background: #101c33; border-bottom: 1px solid rgba(255, 255, 255, .12); font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; letter-spacing: .12em; text-transform: uppercase; color: #9fb0c8; }
  .panel-top b { color: var(--amber); font-weight: 600; }
  .mapa { position: relative; height: 210px; background: radial-gradient(circle at 30% 35%, #4a6f97 0, #3b5a7e 55%, #2f4a69 100%); overflow: hidden; }
  .mapa::before { content: ""; position: absolute; inset: 0; background-image: linear-gradient(rgba(255, 255, 255, .05) 1px, transparent 1px), linear-gradient(90deg, rgba(255, 255, 255, .05) 1px, transparent 1px); background-size: 26px 26px; }
  .avion { position: absolute; display: flex; align-items: center; gap: 6px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 600; white-space: nowrap; }
  .avion i { width: 9px; height: 9px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
  .avion.a1 { left: 18%; top: 26%; color: #fff; }
  .avion.a1 i { background: #fff; box-shadow: 0 0 0 3px rgba(255, 255, 255, .25); }
  .avion.a2 { left: 52%; top: 48%; color: var(--amber); }
  .avion.a2 i { background: var(--amber); box-shadow: 0 0 0 3px rgba(255, 201, 60, .25); }
  .avion.a3 { left: 30%; top: 72%; color: var(--cyan); }
  .avion.a3 i { background: var(--cyan); box-shadow: 0 0 0 3px rgba(56, 189, 248, .25); }
  .fplan { margin: 12px; padding: 11px 12px; border-radius: 13px; background: linear-gradient(180deg, rgba(56, 189, 248, .13), rgba(56, 189, 248, .03)); border: 1px solid rgba(56, 189, 248, .34); }
  .fplan-top { display: flex; justify-content: space-between; gap: 8px; margin-bottom: 5px; font-size: 9px; font-weight: 800; letter-spacing: .18em; text-transform: uppercase; }
  .fplan-tag { color: var(--cyan); }
  .fplan-pilot { color: #a8adbd; font-weight: 600; letter-spacing: .04em; }
  .fplan-cs { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 17px; font-weight: 600; color: #f7f3e8; }
  .fplan-ruta { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
  .fplan-ap { flex: 1; padding: 5px 9px; border-radius: 9px; background: rgba(10, 10, 10, .6); border: 1px solid rgba(255, 255, 255, .08); }
  .fplan-ap small { display: block; font-size: 8px; font-weight: 700; letter-spacing: .18em; text-transform: uppercase; color: #a8adbd; }
  .fplan-ap b { display: block; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 15px; font-weight: 600; color: var(--amber); }
  .fplan-flecha { color: var(--cyan); font-size: 14px; }
  .chips { display: flex; gap: 5px; margin-top: 8px; flex-wrap: wrap; }
  .chips span { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: var(--cyan); color: #0a0a0a; }
  .chips span.soft { background: rgba(56, 189, 248, .14); color: #bae6fd; border: 1px solid rgba(56, 189, 248, .32); }
  section { max-width: 1160px; margin: 0 auto; padding: 44px 32px 8px; }
  .kicker { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .2em; text-transform: uppercase; color: var(--magenta); }
  h2 { margin: 8px 0 22px; font-size: clamp(24px, 3vw, 34px); font-weight: 800; letter-spacing: -.03em; color: var(--ink); }
  .grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; }
  .tarjeta { background: var(--paper2); border: 1.5px solid var(--ink); border-radius: 14px; padding: 20px 22px; box-shadow: 5px 5px 0 var(--shadow-card); }
  .tarjeta .num { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: .14em; color: var(--magenta); }
  .tarjeta h3 { margin: 8px 0 6px; font-size: 18px; font-weight: 800; letter-spacing: -.02em; color: var(--ink); }
  .tarjeta p { margin: 0; font-size: 14.5px; line-height: 1.55; color: var(--ink2); }
  .tarjeta p em { font-style: normal; color: var(--magenta); font-weight: 700; }
  .tarjeta code { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12px; background: var(--paper3); border: 1px solid var(--line); border-radius: 5px; padding: 1px 6px; color: var(--ink); }
  .equipo { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; max-width: 1040px; }
  .miembro { display: flex; flex-direction: column; align-items: center; text-align: center; background: var(--paper2); border: 1.5px solid var(--ink); border-radius: 14px; padding: 26px 22px 22px; box-shadow: 5px 5px 0 var(--shadow-card); }
  .miembro-pfp { width: 132px; height: 132px; border-radius: 50%; object-fit: cover; display: block; border: 2px solid var(--ink); box-shadow: 4px 4px 0 var(--magenta); background: var(--paper3); }
  .miembro h3 { margin: 18px 0 3px; font-size: 20px; font-weight: 800; letter-spacing: -.02em; color: var(--ink); }
  .miembro .handle { display: block; margin-top: 2px; font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 12px; font-weight: 600; color: var(--magenta); }
  .miembro .rol { width: 100%; margin: 12px 0 0; padding-top: 12px; border-top: 1px dashed var(--line); font-size: 14.5px; line-height: 1.5; color: var(--ink2); }
  footer { max-width: 1160px; margin: 40px auto 0; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding: 22px 32px 34px; border-top: 2px solid var(--ink); color: var(--muted); font-size: 12.5px; }
  footer a { color: var(--ink); text-decoration: none; border-bottom: 1.5px solid var(--line); font-weight: 600; }
  footer a:hover { color: var(--magenta); border-color: var(--magenta); }
  .footer-links { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .footer-links .pill { padding: 6px 12px; font-size: 10.5px; }
  @media (max-width: 900px) {
    .hero { grid-template-columns: minmax(0, 1fr); padding: 44px 20px 20px; }
    .grid { grid-template-columns: minmax(0, 1fr); }
    .equipo { grid-template-columns: minmax(0, 1fr); }
    section { padding: 36px 20px 8px; }
    header { padding: 13px 20px; }
    .logo-badge { width: 36px; height: 36px; }
    .marca-txt { font-size: 21px; }
    .tema-btn { width: 36px; height: 36px; }
    .avatar-btn { width: 36px; height: 36px; }
    footer { padding: 20px; }
  }
</style>
<script>try { if (localStorage.getItem('24brief-tema') === 'dark') document.documentElement.setAttribute('data-theme', 'dark'); } catch (e) { }</script>
</head>
<body>
<header>
  <div class="header-izq">
    <a class="marca" href="/">
      <img class="logo-badge" src="/logo.png" alt="24Brief logo">
      <span class="marca-txt">24<i>Brief</i><small>Flight Dispatch</small></span>
    </a>
    <a class="aero-pill" href="https://aeronav.space" target="_blank" rel="noopener">
      <img src="https://aeronav.space/assets/logo-mark.webp" alt="AeroNav">
      <span>Powered by <b>AeroNav Charts</b></span>
    </a>
  </div>
  <div class="header-der">
    <a class="pill amber" href="{{ '/app' if discord else '/login' }}">Launch</a>
    <a class="pill support-pill" href="https://discord.gg/Qdw33Avtvy" target="_blank" rel="noopener" title="Join the 24Brief Discord server">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028 14.09 14.09 0 0 0 1.226-1.994.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.291.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.061 0a.074.074 0 0 1 .079.01c.12.098.246.198.373.292a.077.077 0 0 1-.007.128 12.299 12.299 0 0 1-1.873.891.077.077 0 0 0-.04.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.055c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.029zM8.02 15.331c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.211 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>
      Support
    </a>
    {% if discord %}
    <div class="cuenta-mn" id="cuentaMn">
      <button type="button" class="avatar-btn" id="avatarBtn" aria-haspopup="true" aria-expanded="false" aria-controls="cuentaPop" title="Account">
        <img src="{{ avatar }}" alt="{{ discord.nombre }}" referrerpolicy="no-referrer" onerror="this.style.display='none';this.nextElementSibling.style.display='grid'">
        <span class="avatar-fb" style="display:none">{{ discord.nombre[:1]|upper }}</span>
      </button>
      <div class="cuenta-pop" id="cuentaPop" role="menu" hidden>
        <a class="cuenta-op" role="menuitem" href="/app?cuenta=1">
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/></svg>
          Manage Account
        </a>
        <a class="cuenta-op salir" role="menuitem" href="/logout">
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg>
          Sign Out
        </a>
      </div>
    </div>
    {% endif %}
    <button type="button" class="tema-btn" id="temaBtn" aria-pressed="false" aria-label="Switch to dark mode" title="Switch to dark mode">
      <svg class="ico-sol" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.6M12 18.9v2.6M4.9 4.9l1.9 1.9M17.2 17.2l1.9 1.9M2.5 12h2.6M18.9 12h2.6M4.9 19.1l1.9-1.9M17.2 6.8l1.9-1.9"/></svg>
      <svg class="ico-luna" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.5 14.2A8.6 8.6 0 0 1 9.8 3.5a8.6 8.6 0 1 0 10.7 10.7z"/></svg>
    </button>
  </div>
</header>

<div class="hero">
  <div>
    <span class="eyebrow">ATC24 &middot; PTFS &middot; Flight Dispatch</span>
    <h1>Flight dispatch,<br><em>briefed in seconds.</em></h1>
    <p>24Brief is the briefing and dispatch hub for the ATC24 community on PTFS: automatic routes, AeroNav charts, a SimBrief-style OFP and live traffic from 24data, all inside the pilot client.</p>
    <div class="acciones">
      <a class="pill amber" href="{{ '/app' if discord else '/login' }}">Launch</a>
      <a class="pill" href="https://github.com/isaac-9995/24brief" target="_blank" rel="noopener">GitHub</a>
    </div>
    <p class="nota">Powered by AeroNav Charts</p>
  </div>
  <div class="panel" aria-hidden="true">
    <div class="panel-top"><span>Live traffic</span><b>39 aircraft</b></div>
    <div class="mapa">
      <span class="avion a1"><i></i>QFA11 &middot; FP</span>
      <span class="avion a2"><i></i>Singapore 7477 &middot; FP</span>
      <span class="avion a3"><i></i>Striker-7132 &middot; YOU</span>
    </div>
    <div class="fplan">
      <div class="fplan-top"><span class="fplan-tag">&#9679; Flight plan</span><span class="fplan-pilot">maazinplayz1234 &middot; 2 min ago</span></div>
      <div class="fplan-cs">UAE769W</div>
      <div class="fplan-ruta">
        <div class="fplan-ap"><small>Departure</small><b>IPPH</b></div>
        <span class="fplan-flecha">&#9992;</span>
        <div class="fplan-ap"><small>Arrival</small><b>IKFL</b></div>
      </div>
      <div class="chips"><span>IFR</span><span class="soft">A320</span><span class="soft">FL110</span></div>
    </div>
  </div>
</div>

<section id="features">
  <span class="kicker">Inside the pilot client</span>
  <h2>Everything for a quick, clean brief.</h2>
  <div class="grid">
    <div class="tarjeta">
      <span class="num">01 / LIVE MAP</span>
      <h3>Live traffic</h3>
      <p>Every aircraft on the AeroNav world tiles, fed by the 24data WebSocket with REST fallback. Click any plane to inspect it, drag to pan, scroll to zoom.</p>
    </div>
    <div class="tarjeta">
      <span class="num">02 / FLIGHT PLANS</span>
      <h3>Filed flight plans</h3>
      <p>Plans filed in-game are matched to live aircraft and shown as a boarding-pass card with the filed callsign, route, aircraft and level.</p>
    </div>
    <div class="tarjeta">
      <span class="num">03 / BRIEFING</span>
      <h3>SimBrief-style OFP</h3>
      <p>An OFP with remarks, a Discord <code>/createflightplan</code> command and one-click copy buttons for both.</p>
    </div>
    <div class="tarjeta">
      <span class="num">04 / ROUTING</span>
      <h3>Automatic routes</h3>
      <p>Randomized Dijkstra over the AeroNav fixes network, with up to five SID/STAR-labelled route options and a reshuffle button.</p>
    </div>
    <div class="tarjeta">
      <span class="num">05 / CHARTS</span>
      <h3>Charts, ATIS &amp; controllers</h3>
      <p>Charts from the AeroNav Charts Google Drive grouped by category for each airport, plus online controllers and live ATIS from 24data.</p>
    </div>
    <div class="tarjeta">
      <span class="num">06 / IDENTITY</span>
      <h3>Discord login for ATC24</h3>
      <p>Sign in with Discord, restricted to ATC24 server members. Your Roblox username is read from your nickname and your aircraft gets a <em>YOU</em> ring on the map.</p>
    </div>
  </div>
</section>

<section id="team">
  <span class="kicker">Our Team</span>
  <h2>The people behind 24Brief.</h2>
  <div class="equipo">
    <div class="miembro">
      <img class="miembro-pfp" src="/team-isaac.webp" alt="Isaac profile picture">
      <h3>Isaac<span class="handle">@Aviator9995</span></h3>
      <p class="rol">Owner and Developer of 24Brief</p>
    </div>
    <div class="miembro">
      <img class="miembro-pfp" src="/team-awdev.webp" alt="Awdev profile picture">
      <h3>Awdev</h3>
      <p class="rol">Owner of awdevHardware, provides 24Brief's hosting</p>
    </div>
    <div class="miembro">
      <img class="miembro-pfp" src="/team-sweetkid.webp" alt="sweet_kid profile picture">
      <h3>sweet_kid</h3>
      <p class="rol">Owner of AeroNav Charts, main partner of 24Brief</p>
    </div>
  </div>
</section>

<footer>
  <span>24Brief &middot; Unofficial planner for ATC24 / PTFS. Not for real-world aviation.</span>
  <span class="footer-links">
    <a class="pill" href="/privacy">Privacy Policy</a>
    <a class="pill" href="/terms">Terms of Service</a>
    <a class="pill" href="https://status.awdevhardware.org/" target="_blank" rel="noopener">Server Status</a>
  </span>
</footer>

<script>
(function () {
  var temaBtn = document.getElementById('temaBtn');
  function aplicarTema(tema) {
    if (tema === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
    else document.documentElement.removeAttribute('data-theme');
    if (temaBtn) {
      temaBtn.setAttribute('aria-pressed', tema === 'dark' ? 'true' : 'false');
      temaBtn.setAttribute('aria-label', tema === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
      temaBtn.title = tema === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
    }
  }
  function temaGuardado() {
    try { return localStorage.getItem('24brief-tema') === 'dark' ? 'dark' : 'light'; } catch (e) { return 'light'; }
  }
  aplicarTema(temaGuardado());
  if (temaBtn) temaBtn.addEventListener('click', function () {
    var nuevo = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('24brief-tema', nuevo); } catch (e) { }
    aplicarTema(nuevo);
  });
})();
(function () {
  var mn = document.getElementById('cuentaMn');
  if (!mn) return;
  var btn = document.getElementById('avatarBtn');
  var pop = document.getElementById('cuentaPop');
  function cerrar() { pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
  function abrir() { pop.hidden = false; btn.setAttribute('aria-expanded', 'true'); }
  btn.addEventListener('click', function (e) { e.stopPropagation(); if (pop.hidden) abrir(); else cerrar(); });
  document.addEventListener('click', function (e) { if (!mn.contains(e.target)) cerrar(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') cerrar(); });
})();
</script>
</body>
</html>
"""


def _roblox_de_nick(nick):
    nombre = str(nick or "").split("|", 1)[0].strip()
    return nombre[:32]


def _avatar_discord(discord):
    did = str((discord or {}).get("id") or "")
    avatar = str((discord or {}).get("avatar") or "")
    if did and avatar:
        return f"https://cdn.discordapp.com/avatars/{did}/{avatar}.png?size=128"
    try:
        indice = (int(did) >> 22) % 6
    except ValueError:
        indice = 0
    return f"https://cdn.discordapp.com/embed/avatars/{indice}.png"


def _sesion_discord():
    datos = session.get("discord")
    return datos if isinstance(datos, dict) else None


def _destino_seguro(destino):
    destino = str(destino or "")
    if not destino.startswith("/") or destino.startswith("//"):
        return "/app"
    if destino.startswith(("/login", "/logout", "/callback")):
        return "/app"
    return destino


def _raiz_publica():
    raiz = request.url_root.rstrip("/")
    if raiz.startswith("http://"):
        host = raiz[7:].split("/")[0].split(":")[0].lower()
        if host not in ("localhost", "127.0.0.1") and not host.startswith(("192.168.", "10.")):
            raiz = "https://" + raiz[7:]
    return raiz


@app.route("/login")
def login():
    pedido = _destino_seguro(request.args.get("next") or session.get("dc_next") or "/app")
    if _sesion_discord():
        return redirect(pedido)
    session["dc_next"] = pedido
    cfg = discord_cfg()
    redirect_uri = _raiz_publica() + "/callback"
    if not (cfg["client_id"] and cfg["client_secret"]):
        return render_template_string(LOGIN, listo=True, falta_guild=False, error=None, redirect=redirect_uri, discord=None)
    if not cfg["guild_id"]:
        return render_template_string(LOGIN, listo=False, falta_guild=True, error=None, redirect=redirect_uri, discord=None)
    return render_template_string(LOGIN, listo=False, falta_guild=False, error=None, redirect=redirect_uri, discord=None)


@app.route("/login/discord")
def login_discord():
    pedido = _destino_seguro(session.get("dc_next") or "/app")
    if _sesion_discord():
        return redirect(pedido)
    cfg = discord_cfg()
    if not (cfg["client_id"] and cfg["client_secret"] and cfg["guild_id"]):
        return redirect("/login")
    estado = secrets.token_urlsafe(16)
    session["dc_estado"] = estado
    destino = cfg["redirect_uri"] or _raiz_publica() + "/callback"
    session["dc_redir"] = destino
    url = DC_AUTORIZAR + "?" + urlencode({
        "client_id": cfg["client_id"],
        "response_type": "code",
        "redirect_uri": destino,
        "scope": "identify guilds guilds.members.read",
        "state": estado,
    })
    return redirect(url)


@app.route("/callback")
def callback():
    cfg = discord_cfg()
    if request.args.get("error"):
        return render_template_string(LOGIN, listo=False, error="Discord returned: " + request.args.get("error", ""), redirect="", discord=None)
    estado = request.args.get("state", "")
    esperado = session.pop("dc_estado", "")
    codigo = request.args.get("code", "")
    if not codigo or not esperado or not secrets.compare_digest(estado, esperado):
        return render_template_string(LOGIN, listo=False, error="Invalid or expired sign-in attempt. Please try again.", redirect="", discord=None), 400
    destino = session.pop("dc_redir", "") or cfg["redirect_uri"] or _raiz_publica() + "/callback"
    try:
        r = requests.post(DC_TOKEN, data={
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "grant_type": "authorization_code",
            "code": codigo,
            "redirect_uri": destino,
        }, headers={"Accept": "application/json"}, timeout=15)
        tokens = r.json()
        if r.status_code != 200 or "access_token" not in tokens:
            raise ValueError(tokens.get("error_description") or tokens.get("error") or f"HTTP {r.status_code}")
        u = requests.get(DC_USUARIO, headers={"Authorization": "Bearer " + tokens["access_token"]}, timeout=15)
        u.raise_for_status()
        usuario = u.json()
        gremios = None
        miembro = None
        if cfg["guild_id"]:
            g = requests.get(DC_GREMIOS, headers={"Authorization": "Bearer " + tokens["access_token"]}, timeout=15)
            g.raise_for_status()
            gremios = g.json()
            m = requests.get(DC_MIEMBRO.format(cfg["guild_id"]), headers={"Authorization": "Bearer " + tokens["access_token"]}, timeout=15)
            if m.status_code == 200:
                miembro = m.json()
    except (requests.RequestException, ValueError) as exc:
        return render_template_string(LOGIN, listo=False, error="Discord sign-in failed: " + str(exc), redirect="", discord=None), 502
    if cfg["guild_id"]:
        ids = [str(x.get("id", "")) for x in gremios if isinstance(x, dict)] if isinstance(gremios, list) else []
        if cfg["guild_id"] not in ids:
            return render_template_string(LOGIN, listo=False, error="This Discord account is not a member of the ATC24 server, so it cannot sign in. Join the ATC24 Discord server, then press Try again.", redirect="", discord=None), 403
    did = str(usuario.get("id", ""))
    nombre = str(usuario.get("global_name") or usuario.get("username") or "Pilot").strip()[:32]
    session["discord"] = {
        "id": did,
        "username": str(usuario.get("username") or ""),
        "nombre": nombre,
        "avatar": str(usuario.get("avatar") or ""),
        "roblox": _roblox_de_nick(miembro.get("nick") if isinstance(miembro, dict) else ""),
    }
    return redirect(_destino_seguro(session.pop("dc_next", "/app")))


@app.route("/logout")
def logout():
    session.pop("discord", None)
    return redirect("/")


@app.route("/")
def portada():
    discord = _sesion_discord()
    return render_template_string(INICIO, discord=discord, avatar=_avatar_discord(discord), drive_url=DRIVE_URL)


@app.route("/app")
def inicio():
    discord = _sesion_discord()
    if not discord:
        session["dc_next"] = _destino_seguro(request.full_path.rstrip("?"))
        return redirect("/login")
    _ws24_asegurar()
    plan = {}
    for clave, valor in request.args.items():
        plan[clave] = valor.strip().upper()

    aero = aeronav()
    yo = str(discord.get("roblox") or "")
    fixos = sorted([n, p[0], p[1]] for n, p in aero["fixes"].items() if n.isalnum())
    mapa = {"aeropuertos": aero["nav"], "plan": None, "yo": yo, "aire": SECTORES_AIRE, "sectores": ETIQUETAS_AIRE, "espacios": AIRSPACE_AIRPORTS, "fixos": fixos}
    campos = ("callsign", "avion", "origen", "destino", "nivel")
    if not all(plan.get(c) for c in campos):
        return render_template_string(PAGINA, plan=None, datos=plan, mapa=mapa, mundo=aero["world"], route_charts=[], discord=discord, avatar=_avatar_discord(discord), yo=yo, drive_url=DRIVE_URL, aviso_fl="")

    plan["reglas"] = "VFR" if plan.get("reglas") == "VFR" else "IFR"
    digitos = re.sub(r"\D", "", plan["nivel"])
    plan["fl"] = digitos[:3].zfill(3) if digitos else ""
    if plan["fl"]:
        plan["nivel"] = "FL" + plan["fl"]
    aviso_fl = ""
    if plan["reglas"] == "IFR" and plan["fl"]:
        o = aero["nav"].get(plan["origen"])
        d = aero["nav"].get(plan["destino"])
        if o and d and d[0] != o[0]:
            impar = (int(plan["fl"]) // 10) % 2 == 1
            if d[0] > o[0] and not impar:
                aviso_fl = "Flying east IFR requires an odd flight level \u2014 for example FL010, FL030 or FL050."
            elif d[0] < o[0] and impar:
                aviso_fl = "Flying west IFR requires an even flight level \u2014 for example FL020, FL040 or FL060."
    if plan["reglas"] == "VFR":
        o = aero["nav"].get(plan["origen"])
        d = aero["nav"].get(plan["destino"])
        if o and d and not mismo_espacio_aire(plan["origen"], plan["destino"], o, d):
            espacio = espacio_de(plan["origen"])
            aviso_fl = (
                f"VFR flights must stay inside the {espacio} airspace \u2014 choose a destination airport in the same airspace."
                if espacio
                else "VFR flights must stay inside the origin airspace \u2014 choose a destination airport in the same airspace."
            )
    if aviso_fl:
        return render_template_string(PAGINA, plan=None, datos=plan, mapa=mapa, mundo=aero["world"], route_charts=[], discord=discord, avatar=_avatar_discord(discord), yo=yo, drive_url=DRIVE_URL, aviso_fl=aviso_fl)
    velocidad = re.sub(r"\D", "", plan.get("velocidad", ""))
    plan["velocidad"] = min(max(int(velocidad), 40), 2000) if velocidad else 250
    try:
        plan["semilla"] = min(max(int(plan.get("semilla", "1") or 1), 1), 99)
    except ValueError:
        plan["semilla"] = 1
    try:
        plan["opcion"] = max(0, int(plan.get("opcion", "0") or 0))
    except ValueError:
        plan["opcion"] = 0

    controladores = consultar("/controllers")
    atis = consultar("/atis")
    graficos = {a.get("icao"): a for a in aero["airports"]}

    def carta_de(codigo, tipo, nombre):
        ficha = graficos.get(codigo)
        carta = _carta_proc(ficha.get("charts", []) if ficha else [], tipo, nombre)
        if not carta:
            return None
        img = _img_carta(carta.get("link", ""))
        grande = 1000 if carta.get("ext") == "pdf" else 1400
        return {
            "id": carta.get("id", ""),
            "titulo": carta.get("title", ""),
            "nombre": nombre,
            "url": carta.get("link", ""),
            "img": f"{img}=w700" if img else "",
            "grande": f"{img}=w{grande}" if img else "",
        }

    aeropuertos = []
    for codigo in (plan["origen"], plan["destino"]):
        if controladores is None:
            atc = "Unavailable"
        else:
            atc = ", ".join(
                f"{c.get('position')}: {c['holder']}"
                for c in controladores
                if c.get("airport") == codigo and c.get("holder")
            ) or "None"
        info = next((x for x in atis or [] if x.get("airport") == codigo), None)
        ficha = graficos.get(codigo)
        cartas = []
        if ficha:
            por_categoria = {}
            for carta in ficha.get("charts", []):
                por_categoria.setdefault(carta.get("category", "OTHER"), []).append({
                    "id": carta.get("id", ""),
                    "titulo": carta.get("title", ""),
                    "url": carta.get("link", ""),
                })
            for clave, etiqueta in CATEGORIAS:
                if clave in por_categoria:
                    cartas.append({
                        "titulo": etiqueta,
                        "abierto": clave in ("SID", "STAR", "APP"),
                        "lista": por_categoria.pop(clave),
                    })
            for clave, lista in por_categoria.items():
                cartas.append({"titulo": clave, "abierto": False, "lista": lista})
        aeropuertos.append({
            "codigo": codigo,
            "nombre": ficha.get("name", "") if ficha else "",
            "carpeta": f"https://drive.google.com/drive/folders/{ficha['folder']}" if ficha and ficha.get("folder") else "",
            "atc": atc,
            "atis": info.get("content") if info else None,
            "atis_letra": info.get("letter") if info else None,
            "cartas": cartas,
        })

    rutas = generar_rutas(
        plan["origen"], plan["destino"], plan["semilla"], aero["nav"], aero["fixes"], aero["proc"]
    )
    elegida = None
    if rutas:
        plan["opcion"] = min(plan["opcion"], len(rutas) - 1)
        elegida = rutas[plan["opcion"]]
    else:
        plan["opcion"] = 0
        if plan["origen"] in aero["nav"] and plan["destino"] in aero["nav"] and plan["origen"] != plan["destino"]:
            puntos = [aero["nav"][plan["origen"]], aero["nav"][plan["destino"]]]
            elegida = {
                "names": [],
                "points": puntos,
                "distance": distancia_nm(puntos[0], puntos[1]),
                "sid": "",
                "star": "",
                "via": "Direct",
                "text": f"{plan['origen']} DCT {plan['destino']}",
            }

    if elegida:
        plan["ruta"] = elegida["text"]
        plan["sid"] = elegida["sid"]
        plan["star"] = elegida["star"]
        plan["sid_carta"] = carta_de(plan["origen"], "SID", plan["sid"])
        plan["star_carta"] = carta_de(plan["destino"], "STAR", plan["star"])
        plan["via"] = elegida["via"]
        coords = dict(aero["nav"])
        coords.update(aero["fixes"])
        nombres = [plan["origen"]] + elegida["names"] + [plan["destino"]]
        legs = []
        total_nm = 0.0
        for a, b in zip(nombres, nombres[1:]):
            if a not in coords or b not in coords:
                legs = []
                total_nm = None
                break
            nm = distancia_nm(coords[a], coords[b])
            total_nm += nm
            legs.append((b, nm))
        if total_nm is None:
            total_nm = elegida["distance"]
            legs = []
        puntos = elegida["points"]
    else:
        plan["ruta"] = f"{plan['origen']} DCT {plan['destino']}"
        plan["sid"] = plan["star"] = ""
        plan["sid_carta"] = plan["star_carta"] = None
        plan["via"] = "Direct"
        legs, total_nm, puntos = [], None, []

    en_uso = {}
    if plan.get("sid_carta"):
        en_uso[(plan["origen"], plan["sid_carta"]["id"])] = "SID"
    if plan.get("star_carta"):
        en_uso[(plan["destino"], plan["star_carta"]["id"])] = "STAR"
    for a in aeropuertos:
        for grupo in a["cartas"]:
            for carta in grupo["lista"]:
                carta["en_uso"] = en_uso.get((a["codigo"], carta["id"]))

    ete = formato_ete(total_nm / plan["velocidad"] * 60) if total_nm is not None else None
    plan["distancia"] = f"{total_nm:.0f} NM" if total_nm is not None else "—"
    plan["ete"] = ete or "—"

    opciones = []
    for i, r in enumerate(rutas):
        opciones.append({
            "indice": i + 1,
            "text": r["text"],
            "names": " ".join(r["names"]) or "DCT",
            "sid": r["sid"],
            "star": r["star"],
            "via": r["via"],
            "distancia": f"{r['distance']:.0f} NM",
            "ete": formato_ete(r["distance"] / plan["velocidad"] * 60),
            "activa": i == plan["opcion"],
            "url": url_vuelo(plan, opcion=i),
            "sid_carta": carta_de(plan["origen"], "SID", r["sid"]),
            "star_carta": carta_de(plan["destino"], "STAR", r["star"]),
        })
    url_otras = url_vuelo(plan, semilla=plan["semilla"] + 1 if plan["semilla"] < 99 else 1, opcion=0)

    route_charts = []
    if plan.get("sid_carta"):
        route_charts.append({**plan["sid_carta"], "etiqueta": "Departure SID", "codigo": plan["origen"]})
    if plan.get("star_carta"):
        route_charts.append({**plan["star_carta"], "etiqueta": "Arrival STAR", "codigo": plan["destino"]})

    remarks = [
        f"RMK/FLIGHT RULES {plan['reglas']}",
        f"RMK/FLIGHT LEVEL {plan['nivel']}",
        f"RMK/CRUISE SPEED {plan['velocidad']} KT",
    ]
    if plan["sid"]:
        remarks.append(f"RMK/SID {_codigo(plan['sid'])}")
    if plan["star"]:
        remarks.append(f"RMK/STAR {_codigo(plan['star'])}")
    remarks.append(f"RMK/ROUTE {plan['ruta']}")
    if total_nm is not None:
        remarks.append(f"RMK/DISTANCE {total_nm:.0f} NM")
    if ete:
        remarks.append(f"RMK/ETE {ete}")
    for a in aeropuertos:
        if a["atis_letra"]:
            remarks.append(f"RMK/ATIS {a['codigo']} INFO {a['atis_letra']}")

    cabecera = [
        f"CALLSIGN : {plan['callsign']}",
        f"AVION    : {plan['avion']}",
        f"REGLAS   : {plan['reglas']}",
        f"ORIGEN   : {plan['origen']}",
        f"DESTINO  : {plan['destino']}",
        f"NIVEL    : {plan['nivel']}",
        f"VELOCIDAD: {plan['velocidad']} KT",
    ]
    if plan["sid"]:
        cabecera.append(f"SID      : {plan['sid']}")
    if plan["star"]:
        cabecera.append(f"STAR     : {plan['star']}")
    cabecera += [
        f"RUTA     : {plan['ruta']}",
        f"DISTANCIA: {plan['distancia']}",
        f"ETE      : {plan['ete']}",
    ]
    partes = ["\n".join(cabecera)]
    if legs:
        filas = [f"{'PUNTO':<8}{'TRAMO NM':>10}{'ACUM NM':>10}", f"{plan['origen']:<8}"]
        acum = 0.0
        for nombre, nm in legs:
            acum += nm
            filas.append(f"{nombre:<8}{nm:>10.1f}{acum:>10.1f}")
        partes.append("NAVLOG\n" + "\n".join(filas))
    partes.append("REMARKS\n" + "\n".join("  " + r for r in remarks))
    hoja = "\n\n".join(partes)

    comando = comando_discord(plan)
    mapa["plan"] = {
        "callsign": plan["callsign"],
        "origen": plan["origen"],
        "destino": plan["destino"],
        "ruta": puntos,
    }

    return render_template_string(
        PAGINA,
        plan=plan,
        datos=plan,
        mapa=mapa,
        mundo=aero["world"],
        aeropuertos=aeropuertos,
        hoja=hoja,
        comando=comando,
        opciones=opciones,
        url_otras=url_otras,
        route_charts=route_charts,
        discord=discord,
        avatar=_avatar_discord(discord),
        yo=yo,
        drive_url=DRIVE_URL,
        aviso_fl="",
    )


@app.route("/api/acft")
def api_acft():
    if not _sesion_discord():
        return jsonify({"error": "login required"}), 401
    _ws24_asegurar()
    datos = _ws24_acft()
    if datos is None:
        datos = consultar("/acft-data")
    if datos is None:
        return jsonify({"error": "24data unavailable"}), 503
    return jsonify(datos)


@app.route("/api/planes")
def api_planes():
    if not _sesion_discord():
        return jsonify({"error": "login required"}), 401
    _ws24_asegurar()
    if _ws24_activo():
        acft = _ws24_acft() or consultar("/acft-data") or {}
        with _ws24_lock:
            planes = [dict(p) for p in _ws24["planes"].values()]
        return jsonify({"planes": _planes_ws(acft, planes), "status": "ok", "source": "ws", "channel": "", "detail": ""})
    cfg = discord_cfg()
    msgs, canal, status, detalle = mensajes_planes(cfg)
    if status == "off":
        with _ws24_lock:
            error = _ws24["error"]
        if error:
            return jsonify({"planes": {}, "status": "error", "source": "ws", "channel": "", "detail": error})
        return jsonify({"planes": {}, "status": "off", "source": "ws", "channel": "", "detail": "connecting to the 24data WebSocket…"})
    if status == "error":
        return jsonify({"planes": {}, "status": "error", "source": "discord", "channel": canal, "detail": detalle})
    acft = consultar("/acft-data") or {}
    return jsonify({"planes": _planes_activos(acft, msgs), "status": "ok", "source": "discord", "channel": canal, "detail": ""})


@app.route("/logo.png")
def logo_png():
    return send_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png"),
        mimetype="image/png",
        max_age=86400,
    )


@app.route("/login-bg.webp")
def login_bg():
    return send_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "login-bg.webp"),
        mimetype="image/webp",
        max_age=86400,
    )


@app.route("/team-isaac.webp")
def team_isaac():
    return send_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "team-isaac.webp"),
        mimetype="image/webp",
        max_age=86400,
    )


@app.route("/team-awdev.webp")
def team_awdev():
    return send_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "team-awdev.webp"),
        mimetype="image/webp",
        max_age=86400,
    )


@app.route("/team-sweetkid.webp")
def team_sweetkid():
    return send_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "team-sweetkid.webp"),
        mimetype="image/webp",
        max_age=86400,
    )


@app.route("/privacy")
def privacidad():
    return render_template_string(LEGAL, tipo="privacy", titulo="Privacy Policy")


@app.route("/terms")
def terminos():
    return render_template_string(LEGAL, tipo="terms", titulo="Terms of Service")


@app.route("/healthz")
def healthz():
    info = {"ok": True}
    import sys
    mod = sys.modules.get("bot")
    if mod is not None:
        info["bot"] = dict(getattr(mod, "STATUS", {}) or {})
    return jsonify(info)


def iniciar_bot_discord():
    try:
        import bot as discord_bot
    except Exception as exc:
        print("Discord bot not started:", exc, flush=True)
        return
    if not discord_bot.resolve_token():
        print("Discord bot not started: missing DISCORD_BOT_TOKEN", flush=True)
        return
    threading.Thread(target=discord_bot.main, name="discord-bot", daemon=True).start()


if __name__ == "__main__":
    _ws24_asegurar()
    threading.Thread(target=aeronav, daemon=True).start()
    if os.environ.get("RUN_DISCORD_BOT", "").strip().lower() in ("1", "true", "yes"):
        iniciar_bot_discord()
    puerto = int(os.environ.get("PORT", "5000"))
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=puerto, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=puerto)
