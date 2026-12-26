"""A throwaway real Postgres for the tests. Set LODA_PG_BIN to a folder with initdb, pg_ctl and postgres.
One way, no install needed: npm i @embedded-postgres/darwin-arm64 (or windows-x64), then its native/bin.
Without it the database tests are skipped."""
import os, shutil, socket, subprocess, tempfile, unittest
from pathlib import Path

BIN = os.environ.get("LODA_PG_BIN", "")
needs_pg = unittest.skipUnless(BIN, "set LODA_PG_BIN to run the database tests")
PASSWORD = "MARKER-owner-pw"


class Server:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp())
        pw = self.dir / "pw"
        pw.write_text(PASSWORD)
        subprocess.run([self._exe("initdb"), "-D", str(self.dir / "db"), "-U", "owner", "--pwfile", str(pw), "-A",
                        "scram-sha-256", "-E", "UTF8", "--locale=C", "--no-sync"], check=True, stdout=subprocess.DEVNULL)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        with open(self.dir / "db" / "postgresql.conf", "a") as f:
            f.write("listen_addresses = '127.0.0.1'\nunix_socket_directories = ''\nfsync = off\n"
                    f"port = {self.port}\n" + (self._tls() if shutil.which("openssl") else ""))
        self.start()

    def _exe(self, name):
        return shutil.which(name, path=BIN) or str(Path(BIN) / name)

    def _tls(self):
        crt, key = self.dir / "db" / "server.crt", self.dir / "db" / "server.key"
        cnf = self.dir / "cnf"
        cnf.write_text("[req]\ndistinguished_name=d\n[d]\n[e]\nsubjectAltName=DNS:localhost\nbasicConstraints=CA:TRUE\n")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", str(key),
                        "-out", str(crt), "-subj", "/CN=localhost", "-config", str(cnf), "-extensions", "e"],
                       check=True, stderr=subprocess.DEVNULL)
        key.chmod(0o600)
        self.cert = str(crt)
        return "ssl = on\n"

    def _ctl(self, *args):
        subprocess.run([self._exe("pg_ctl"), "-D", str(self.dir / "db"), "-l", str(self.dir / "log"), "-w", *args],
                       check=True, stdout=subprocess.DEVNULL)

    def start(self):
        self._ctl("start")

    def stop(self):
        self._ctl("stop", "-m", "immediate")

    def close(self):
        self.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
