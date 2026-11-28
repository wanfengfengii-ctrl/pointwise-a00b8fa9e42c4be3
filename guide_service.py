import argparse

from calls.http import GuideHandler, make_server


class ServiceHandler(GuideHandler):
    def do_GET(self):
        if self.path == "/healthz":
            self._send_json(200, {"status": "ready"})
            return
        super().do_GET()


def main():
    parser = argparse.ArgumentParser(description="Run the local telephone guide API")
    parser.add_argument("--database", required=True)
    parser.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    with make_server(args.database, args.port, handler_class=ServiceHandler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
