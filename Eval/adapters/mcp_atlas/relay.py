
"""Expose the user's SSH loopback proxy only to the allocated compute node."""
import json
import os
import select
import socket
import socketserver
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib.paths import P, beneath
root = beneath(P.runtime / "atlas", P.runtime)
root.mkdir(exist_ok=True, parents=True)
bind_host = socket.gethostbyname(socket.gethostname())
allowed = socket.gethostbyname(sys.argv[1])
bind_port, upstream = map(int,sys.argv[2:])

class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        if self.client_address[0] != allowed:
            return
        try:
            with socket.create_connection(("127.0.0.1",upstream), timeout=8) as forward:
                forward.settimeout(None)
                pair = [self.request,forward]
                while True:
                    readable,_,_ = select.select(pair,[],[],300)
                    if not readable:
                        return
                    for source in readable:
                        data=source.recv(65536)
                        if not data:
                            return
                        (forward if source is self.request else self.request).sendall(data)
        except OSError:
            return

class Relay(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

with Relay((bind_host,bind_port),Handler) as server:
    from lib.run_meta import write_json
    write_json(root / "proxy-route.json", {
        "proxy_url":f"http://{bind_host}:{bind_port}",
        "host":socket.gethostname(),"pid":os.getpid(),"allowed_peer":allowed,
    })
    server.serve_forever()
