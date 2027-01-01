import datetime
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "backup_pull.json")
DEFAULT_URL = "https://24brief.awdevhardware.app/backup/24brief.zip"
DEFAULT_DEST = os.path.join(os.path.expanduser("~"), "Documents", "24Brief Backups")
MAX_ZIP = 64 * 1024 * 1024


def _config():
    cfg = {}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            cfg = data
    except (OSError, ValueError):
        pass
    try:
        keep = max(1, int(cfg.get("keep") or 10))
    except (TypeError, ValueError):
        keep = 10
    return {
        "url": str(os.environ.get("BACKUP_URL") or cfg.get("url") or DEFAULT_URL),
        "token": str(os.environ.get("BACKUP_TOKEN") or cfg.get("token") or ""),
        "dest": str(os.environ.get("BACKUP_DEST") or cfg.get("dest") or DEFAULT_DEST),
        "keep": keep,
    }


def _ahora():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _log(dest, mensaje):
    linea = _ahora() + " " + mensaje
    print(linea)
    try:
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, "pull.log"), "a", encoding="utf-8") as fh:
            fh.write(linea + "\n")
    except OSError:
        pass


def _descargar(cfg):
    req = urllib.request.Request(
        cfg["url"],
        headers={"X-Backup-Token": cfg["token"], "User-Agent": "24BriefBackupPuller/1.0"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.read(MAX_ZIP + 1)


def main():
    cfg = _config()
    dest = cfg["dest"]
    if not cfg["token"]:
        _log(dest, "ERROR missing backup token in backup_pull.json")
        return 1
    try:
        data = _descargar(cfg)
    except urllib.error.HTTPError as exc:
        _log(dest, "ERROR server returned HTTP " + str(exc.code))
        return 1
    except Exception as exc:
        _log(dest, "ERROR " + str(exc)[:200])
        return 1
    if len(data) > MAX_ZIP or not data.startswith(b"PK"):
        _log(dest, "ERROR server did not return a zip backup")
        return 1
    digest = hashlib.sha256(data).hexdigest()
    try:
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, ".last_hash"), encoding="utf-8") as fh:
            previo = fh.read().strip()
    except OSError:
        previo = ""
    if digest == previo:
        print(_ahora() + " up to date")
        return 0
    nombre = "24brief-backup-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S") + ".zip"
    final = os.path.join(dest, nombre)
    tmp = final + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, final)
        with open(os.path.join(dest, ".last_hash"), "w", encoding="utf-8") as fh:
            fh.write(digest)
        zips = sorted(n for n in os.listdir(dest) if n.startswith("24brief-backup-") and n.endswith(".zip"))
        for viejo in zips[:-cfg["keep"]]:
            try:
                os.remove(os.path.join(dest, viejo))
            except OSError:
                pass
        _log(dest, "saved " + nombre + " (" + str(len(data)) + " bytes)")
        return 0
    except OSError as exc:
        _log(dest, "ERROR saving backup: " + str(exc)[:200])
        return 1


if __name__ == "__main__":
    sys.exit(main())
