"""The stand-in Cloudinary of the server rehearsal (tools/ci/install_walk.sh, part recover): the one of the tests, behind HTTPS and under the
real names, on a throwaway machine. It checks every signature and keeps what it gets in memory. Prints one line for each request, and
REFUSED for one that the real service would not take. No account, no key: every value is "throwaway"."""
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

sys.path.insert(0, "/stand-in")
import cloudinary_fake as fake  # noqa: E402 - the file of the tests, laid beside this one

fake.CLOUD = fake.KEY = fake.SECRET = "throwaway"
cloud, one_at_a_time = fake.FakeCloudinary(now=time.time), threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def answer(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        try:
            with one_at_a_time:
                r = cloud.handle(httpx.Request(self.command, f"https://{self.headers['host']}{self.path}", headers=dict(self.headers), content=body))
        except Exception as e:  # noqa: BLE001 - said in the log, which the rehearsal reads
            print("REFUSED", self.command, self.path.split("?")[0], type(e).__name__, e, flush=True)
            r = httpx.Response(400, json={"error": {"message": "refused"}})
        print(self.command, self.path.split("?")[0], r.status_code, "files:", len(cloud.resources), flush=True)
        self.send_response(r.status_code)
        self.send_header("content-type", r.headers.get("content-type", "application/octet-stream"))
        self.send_header("content-length", str(len(r.content)))
        self.end_headers()
        self.wfile.write(r.content)

    do_GET = do_POST = do_DELETE = answer

    def log_message(self, *_):
        pass


server = ThreadingHTTPServer(("0.0.0.0", 443), Handler)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain("/stand-in/server.crt", "/stand-in/server.key")
server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
print("ready", flush=True)
server.serve_forever()
