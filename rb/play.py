"""Loopback-only Rootbit playground. Compile text in memory, without project imports."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import base64
import json
import pkgutil
from .client import UnsupportedClient, interface, sdk
from .compiler import Compiler
from .ir import encode
from .language import Program
from .profile import analyze

def compile_text(source):
    if len(source.encode())>16384:raise ValueError('16 KiB playground input limit')
    compiler=Compiler(Program(encode(source)))
    binary,asm=compiler.build()
    result=dict(assembly=asm,profile=analyze(compiler),program=compiler.p.name,
                elf=base64.b64encode(binary).decode())
    try:
        abi=interface(compiler.p)
    except UnsupportedClient as exc:
        result.update(interface=None, sdk=None, clientError=str(exc))
    else:
        result.update(interface=abi, sdk=sdk(abi))
    return result

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,body,kind='application/json'):
        self.send_response(status)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(body)
    def allowed(self):
        return self.headers.get('Host')=='127.0.0.1:'+str(self.server.server_port)
    def do_GET(self):
        if not self.allowed() or self.path!='/':return self.reply(404,b'{}')
        self.reply(200,pkgutil.get_data('rb','play.html'),'text/html')
    def do_POST(self):
        if (not self.allowed() or self.path!='/compile' or
            self.headers.get('Origin')!='http://'+self.headers['Host'] or
            self.headers.get_content_type()!='text/plain'):
            return self.reply(403,b'{}')
        try:
            size=int(self.headers.get('Content-Length','-1'))
            if not 0<size<=16384:raise ValueError('Enter 1 to 16384 bytes of source')
            result=compile_text(self.rfile.read(size).decode())
        except Exception as e:
            return self.reply(400,json.dumps(dict(error=str(e))).encode())
        self.reply(200,json.dumps(result).encode())

def serve():
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        print('Open http://127.0.0.1:'+str(server.server_port),flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
