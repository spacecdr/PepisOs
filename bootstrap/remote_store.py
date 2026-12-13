"""Connection profiles shared by the console and Telegrafo, owned by dietpi."""
from contextlib import contextmanager
import base64
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import uuid
from language import tr

STORE = Path("/var/lib/pepisos-remote")

def host_value(text):
    """Allow DNS, IPv4, IPv6 and optional ports. Bracket IPv6 with a port."""
    value = text.strip()
    if not value or len(value) > 260:
        raise ValueError(tr("Inserisci un hostname o un indirizzo IP valido."))
    try:
        addr = ipaddress.ip_address(value)
        if "%" in value:
            raise ValueError()
        return f"[{addr}]" if addr.version == 6 else str(addr)
    except ValueError:
        pass
    match = re.fullmatch(r"(\[[0-9A-Fa-f:]+\]|[\w.-]+)(?::([0-9]{1,5}))?", value)
    if match:
        host, port = match.groups()
        if host.startswith("["):
            try:
                host = "[" + str(ipaddress.IPv6Address(host[1:-1])) + "]"
            except ValueError:
                host = ""
        else:
            try:
                host = host.encode("idna").decode("ascii").rstrip(".")
            except UnicodeError:
                host = ""
            if (
                re.fullmatch(r"[0-9.]+", host)
                or len(host) > 253
                or not all(
                    re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                    for label in host.split(".")
                )
            ):
                host = ""
            # Numeric IPv4 with an explicit port.
            if not host and port:
                try:
                    host = str(ipaddress.IPv4Address(match[1]))
                except ValueError:
                    pass
        if host and (port is None or 1 <= int(port) <= 65535):
            return host + (":" + port if port else "")
    raise ValueError(tr("Inserisci un hostname o un indirizzo IP valido."))


def read():
    try:
        return json.loads((STORE / "connections.json").read_text())
    except FileNotFoundError:
        return {}


def canonical(key):
    try:
        return str(uuid.UUID(str(key)))
    except ValueError:
        raise ValueError("Identificativo non valido") from None


def proxy_options(data, previous=None):
    if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
        raise ValueError(tr("Impostazioni proxy non valide."))
    host = data.get("host", "")
    user = data.get("user", "")
    if not isinstance(host, str) or not isinstance(user, str) or ":" in user or len(user) > 255:
        raise ValueError(tr("Impostazioni proxy non valide."))
    host = host_value(host) if host.strip() else ""
    if (":" in host and not host.endswith("]")) or (data["enabled"] and not host):
        raise ValueError(tr("Inserisci hostname o IP del proxy e porta separatamente."))
    port = data.get("port", 3128)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(tr("Porta proxy non valida."))
    previous = previous or {}
    same = (host.lower(), port, user) == (previous.get("host", "").lower(), previous.get("port"), previous.get("user"))
    password = data.get("password", previous.get("password", "") if same else "")
    if not isinstance(password, str) or len(password) > 1024 or (password and not user):
        raise ValueError(tr("Controlla utente e password del proxy."))
    return dict(enabled=data["enabled"], host=host, port=port, user=user, password=password)


def public_row(row):
    public = dict(row)
    if "proxy" in row:
        proxy = dict(row["proxy"])
        proxy["has_password"] = bool(proxy.pop("password", ""))
        public["proxy"] = proxy
    return public


def validated(row, previous=None):
    if not isinstance(row, dict):
        raise ValueError("Connessione non valida")
    for field, options in (("protocol", ("VNC", "RDP")), ("scale", ("local", "remote")),
                           ("quality", ("0", "1", "2", "9"))):
        if row.get(field) not in options:
            raise ValueError("Opzione non valida")
    name = row.get("name", "")
    if not isinstance(name, str) or len(name) > 80 or not isinstance(row.get("host"), str):
        raise ValueError("Nome o indirizzo non valido")
    if type(row.get("share")) is not bool:
        raise ValueError("Condivisione non valida")
    result = dict(name=name.strip(), host=host_value(row["host"]), protocol=row["protocol"],
                scale=row["scale"], quality=row["quality"], share=row["protocol"]=="RDP" and row["share"])

    if "proxy" in row:
        prior_proxy = (previous or {}).get("proxy")
        try:
            result["proxy"] = proxy_options(row["proxy"], prior_proxy)
        except ValueError:
            if not isinstance(row["proxy"], dict) or row["proxy"].get("enabled") is not False:
                raise
            result["proxy"] = dict(prior_proxy or proxy_options({"enabled": False}), enabled=False)
    elif previous and "proxy" in previous:
        result["proxy"] = previous["proxy"]
    return result


@contextmanager
def profile_directory(key, host, protocol):
    """Keep Remmina's profile and key private and bound to this saved endpoint."""
    ident = canonical(key)
    with (STORE / "connections.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        row = read().get(ident)
        if not row or protocol not in ("VNC", "RDP") or row["protocol"] != protocol or row["host"] != host:
            raise ValueError(tr("La connessione è cambiata. Riapri la modifica."))
        parent = STORE / (ident + "." + protocol.lower())
        parent.mkdir(mode=0o700, exist_ok=True)
        # A previous running client must never write to a replacement endpoint.
        current = next(parent.glob("session-*"), None)
        if current is None:
            current = Path(tempfile.mkdtemp(prefix="session-", dir=parent))
        yield current


def change(action, key=None, row=None, expected=None, from_web=False):
    if action not in ("create", "update", "delete"):
        raise ValueError("Operazione non valida")
    ident = str(uuid.uuid4()) if action == "create" else canonical(key)
    with (STORE / "connections.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = read()
        old = rows.get(ident)
        if action != "create" and (old is None or (public_row(old) if from_web else old) != expected):
            raise ValueError("La connessione è cambiata. Riapri la modifica.")
        if action == "delete":
            del rows[ident]
        else:
            rows[ident] = validated(row, old)
            if "proxy" in rows[ident]:
                rows[ident]["revision"] = uuid.uuid4().hex
        with tempfile.NamedTemporaryFile(mode="w",dir=STORE,delete=False) as f:
            tmp = Path(f.name)
            try:
                json.dump(rows, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
                os.replace(tmp, STORE / "connections.json")
            finally:
                tmp.unlink(missing_ok=True)
        if old and (action == "delete" or any(rows[ident][k]!=old[k] for k in ("host","protocol"))):
            (STORE / (ident + ".png")).unlink(missing_ok=True)
            private = STORE / (ident + "." + old["protocol"].lower())
            if private.exists():
                shutil.rmtree(private)
    return ident


def web(data):
    action = data.get("action")
    if action == "preview":
        key = canonical(data.get("id"))
        if key not in read():return {}
        try:
            with (STORE / (key + ".png")).open("rb") as f: png=f.read(512*1024+1)
        except FileNotFoundError:return {}
        if len(png)>512*1024 or not png.startswith(b"\x89PNG\r\n\x1a\n"):return {}
        return {"image":base64.b64encode(png).decode("ascii")}
    if action != "list":
        change(action, data.get("id"), data.get("row"), data.get("expected"), from_web=True)
    entries = []
    for key, row in read().items():
        key = str(uuid.UUID(key))
        entries.append(dict(id=key,row=public_row(row),preview=(STORE/(key+".png")).is_file()))
    return {"entries":entries}


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(json.dumps(web(json.load(sys.stdin))))
    except (ValueError,TypeError,KeyError) as exc:
        print(json.dumps({"error":str(exc)}))
