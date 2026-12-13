"""One HTTP CONNECT tunnel per Remmina session; credentials arrive on stdin."""
import asyncio
import base64
import ipaddress
import json
import os
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit


def authority(server, protocol):
    host = urlsplit("//" + server)
    port = host.port or (5900 if protocol == "VNC" else 3389)
    if protocol == "VNC" and port < 100:
        port += 5900
    name = host.hostname
    return f"[{name}]:{port}" if ":" in name else f"{name}:{port}"


def own_client(writer):
    # A loopback RDP proxy may use stored credentials. Only accept our user's sockets.
    def address(pair):
        host, port = pair[:2]
        return f"{ipaddress.IPv4Address(host).packed[::-1].hex().upper()}:{port:04X}"
    peer = address(writer.get_extra_info("peername"))
    local = address(writer.get_extra_info("sockname"))
    with open("/proc/net/tcp") as table:
        for line in table:
            fields = line.split()
            if fields[1:3] == [peer, local]:
                return int(fields[7]) == os.getuid()
    return False


async def accept_rdp_client(reader, writer, target):
    """FreeRDP keeps the target hostname for TLS and NLA through its SOCKS transport."""
    if not own_client(writer):
        return False
    version, count = await reader.readexactly(2)
    if version != 5 or 0 not in await reader.readexactly(count):
        return False
    writer.write(bytes((5, 0)))
    await writer.drain()
    if await reader.readexactly(4) != bytes((5, 1, 0, 3)):
        return False
    length = (await reader.readexactly(1))[0]
    name = (await reader.readexactly(length)).decode("ascii").strip("[]").lower()
    port = int.from_bytes(await reader.readexactly(2), "big")
    endpoint = urlsplit("//" + target)
    return (name, port) == (endpoint.hostname, endpoint.port)


async def pump(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()


async def serve(listener, options, report):
    target = authority(options["host"], options["protocol"])
    proxy = options["proxy"]
    rdp = options["protocol"] == "RDP"

    async def client(reader, writer):
        upstream = None
        try:
            async with asyncio.timeout(15):
                if rdp and not await accept_rdp_client(reader, writer, target):
                    return
                try:
                    remote, upstream = await asyncio.wait_for(
                        asyncio.open_connection(proxy["host"].strip("[]"), proxy["port"]), timeout=10)
                except OSError:
                    report.write_text("unreachable")
                    return
                headers = [f"CONNECT {target} HTTP/1.1", f"Host: {target}"]
                if proxy["user"]:
                    token = base64.b64encode((proxy["user"] + ":" + proxy["password"]).encode()).decode("ascii")
                    headers.append("Proxy-Authorization: Basic " + token)
                upstream.write(("\r\n".join(headers) + "\r\n\r\n").encode("ascii"))
                await upstream.drain()
                reply = await remote.readuntil(b"\r\n\r\n")
                status = reply.split(b"\r\n", 1)[0].split()
                if len(status) < 2 or not status[0].startswith(b"HTTP/") or not status[1].isdigit():
                    raise ValueError()
                code = int(status[1])
                if not 200 <= code < 300:
                    report.write_text(str(code))
                    return
                report.unlink(missing_ok=True)
                if rdp:
                    writer.write(bytes((5, 0, 0, 1, 0, 0, 0, 0, 0, 0)))
                    await writer.drain()
            async with asyncio.TaskGroup() as transfers:
                transfers.create_task(pump(reader, upstream))
                transfers.create_task(pump(remote, writer))
        except (OSError, ValueError, EOFError, asyncio.LimitOverrunError):
            if upstream is None or not report.exists():
                report.write_text("network")
        except ExceptionGroup:
            pass  # A desktop or proxy closing its end also terminates both pumps.
        finally:
            writer.close()
            if upstream:
                upstream.close()

    start = asyncio.start_server if rdp else asyncio.start_unix_server
    async with await start(client, sock=listener) as server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(serve(socket.socket(fileno=int(sys.argv[1])), json.load(sys.stdin), Path(sys.argv[2])))
