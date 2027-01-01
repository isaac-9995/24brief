import hashlib
import hmac
import io
import json
import os
import sys
import zipfile

_B24_DIR = os.path.dirname(os.path.abspath(__file__))
_B24_PAQUETE = os.path.join(_B24_DIR, "nucleo24.bin")
_B24_SAL = b"24brief-nucleo-v1"
_B24_MAGIA = b"24BN1"
_B24_ITERS = 120000


def _b24_secreto():
    valor = os.environ.get("DISCORD_CLIENT_SECRET", "").strip()
    if valor:
        return valor
    try:
        with open(os.path.join(_B24_DIR, "discord.json"), encoding="utf-8") as fh:
            datos = json.load(fh)
        if isinstance(datos, dict):
            valor = str(datos.get("client_secret") or "").strip()
            if valor:
                return valor
    except (OSError, ValueError):
        pass
    try:
        with open(os.path.join(_B24_DIR, ".env"), encoding="utf-8") as fh:
            for linea in fh:
                texto = linea.strip()
                if texto.startswith("DISCORD_CLIENT_SECRET="):
                    return texto.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def _b24_claves(secreto):
    material = hashlib.pbkdf2_hmac("sha256", secreto.encode("utf-8"), _B24_SAL, _B24_ITERS, dklen=64)
    return material[:32], material[32:]


def _b24_abrir(secreto):
    with open(_B24_PAQUETE, "rb") as fh:
        blob = fh.read()
    if len(blob) < 64 or blob[:5] != _B24_MAGIA:
        raise ValueError("invalid bundle")
    cifrado = blob[21:-32]
    enc, mac = _b24_claves(secreto)
    if not hmac.compare_digest(hmac.new(mac, blob[:-32], hashlib.sha256).digest(), blob[-32:]):
        raise ValueError("wrong credentials")
    flujo = b"".join(
        hmac.new(enc, blob[5:21] + n.to_bytes(8, "big"), hashlib.sha256).digest()
        for n in range((len(cifrado) + 31) // 32)
    )
    claro = (int.from_bytes(cifrado, "big") ^ int.from_bytes(flujo[:len(cifrado)], "big")).to_bytes(len(cifrado), "big")
    return claro


def _b24_cargar():
    secreto = _b24_secreto()
    if not secreto:
        raise RuntimeError("missing Discord client secret (DISCORD_CLIENT_SECRET, discord.json or .env)")
    datos = _b24_abrir(secreto)
    activos = {}
    with zipfile.ZipFile(io.BytesIO(datos)) as zf:
        fuente = zf.read("nucleo24.py").decode("utf-8")
        for nombre in zf.namelist():
            if nombre.startswith("activos/"):
                activos[nombre.split("/", 1)[1]] = zf.read(nombre)
    return fuente, activos


try:
    NUCLEO_FUENTE, ACTIVOS24 = _b24_cargar()
except Exception as exc:
    sys.stderr.write("24Brief: could not unlock the application core: %s\n" % exc)
    raise SystemExit(1)

exec(compile(NUCLEO_FUENTE, os.path.join(_B24_DIR, "nucleo24.py"), "exec"), globals())
