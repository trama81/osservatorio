#!/usr/bin/env python3
"""Server statico locale: python3 scripts/serve.py [porta]"""
import functools, http.server, os, sys
port = int(sys.argv[1]) if len(sys.argv) > 1 else 4173
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=root)
print(f"http://localhost:{port}")
http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()
