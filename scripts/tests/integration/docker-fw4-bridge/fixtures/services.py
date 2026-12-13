"""Small real protocol endpoints, run as the ordinary user in a lab peer netns."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import ssl
import struct
import threading

p=argparse.ArgumentParser()
p.add_argument('mode',choices=['http','tls','udp','dns','stream'])
p.add_argument('--address',default='1.1.1.1')
p.add_argument('--port',type=int,required=True)
p.add_argument('--cert')
p.add_argument('--key')
a=p.parse_args()

class HTTP(BaseHTTPRequestHandler):
    def do_GET(self):
        body=json.dumps({'marker':'DFW_PROTOCOL','source':self.client_address[0],
                         'padding':'X'*32768 if self.path=='/large' else ''}).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,*args):
        pass

if a.mode in ('http','tls'):
    server=ThreadingHTTPServer((a.address,a.port),HTTP)
    if a.mode=='tls':
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(a.cert,a.key)
        server.socket=context.wrap_socket(server.socket,server_side=True)
    server.serve_forever()
elif a.mode in ('dns','udp'):
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.bind((a.address,a.port))
        while True:
            data,remote=s.recvfrom(65535)
            if a.mode=='udp':
                answer=json.dumps({'marker':'DFW_PROTOCOL','source':remote[0],
                                   'port':remote[1],'bytes':len(data)}).encode()
            else:
                if len(data)<12: continue
                pos=12
                while pos<len(data) and data[pos]: pos+=data[pos]+1
                pos+=1
                if pos+4>len(data): continue
                qtype=struct.unpack('!H',data[pos:pos+2])[0]
                question=data[12:pos+4]
                answer=data[:2]+struct.pack('!HHHHH',0x8180,1,1 if qtype==1 else 0,0,0)+question
                if qtype==1:
                    answer+=b'\xc0\x0c'+struct.pack('!HHIH',1,1,30,4)+socket.inet_aton('1.1.1.1')
            s.sendto(answer,remote)
else:
    def client(c,remote):
        with c:
            c.sendall((remote[0]+'\n').encode())
            while True:
                data=c.recv(65535)
                if not data: break
                c.sendall(data)
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.bind((a.address,a.port)); s.listen(32)
        while True:
            c,remote=s.accept()
            threading.Thread(target=client,args=(c,remote),daemon=True).start()
