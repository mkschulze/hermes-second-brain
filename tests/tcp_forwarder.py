"""A loopback TCP forwarder that can be stopped, restarted on the same port, or made to hang.

Stands in for a TypeDB outage without touching the server: stop() drops every connection and
refuses new ones, hang() keeps accepting but never answers (a hung server).
"""

import socket
import threading


class Forwarder:
    def __init__(self, target_host: str, target_port: int) -> None:
        self._target = (target_host, target_port)
        self._lock = threading.Lock()
        self._listener: socket.socket | None = None
        self._conns: set[socket.socket] = set()
        self._hang = False
        self.port = 0

    def start(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(
            ("127.0.0.1", self.port)
        )  # port 0 the first time, the same port after
        listener.listen(64)
        self.port = listener.getsockname()[1]
        with self._lock:
            self._listener = listener
            self._hang = False
        threading.Thread(target=self._accept, args=(listener,), daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            listener, self._listener = self._listener, None
            conns, self._conns = self._conns, set()
            self._hang = False
        if listener is not None:
            listener.close()
        for c in conns:
            _close(c)

    def hang(self) -> None:
        with self._lock:
            self._hang = True

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            with self._lock:
                self._conns.add(client)
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _is_hung(self) -> bool:
        with self._lock:
            return self._hang

    def _serve(self, client: socket.socket) -> None:
        upstream = None
        try:
            while self._is_hung():  # held open, never connected upstream
                if not client.recv(65536):
                    return
            upstream = socket.create_connection(self._target, timeout=5)
            upstream.settimeout(None)
            with self._lock:
                self._conns.add(upstream)
            threading.Thread(
                target=self._pipe, args=(upstream, client), daemon=True
            ).start()
            self._pipe(client, upstream)
        except OSError:
            pass
        finally:
            _close(client)
            if upstream is not None:
                _close(upstream)

    def _pipe(self, src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    return
                if self._is_hung():
                    continue  # existing connections stop answering
                dst.sendall(data)
        except OSError:
            pass
        finally:
            _close(dst)
            _close(src)


def _close(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()
