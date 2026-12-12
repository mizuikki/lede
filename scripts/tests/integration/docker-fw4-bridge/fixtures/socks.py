"""Unauthenticated SOCKS5 fixture bound only to an isolated public-service peer."""
import socket
import struct
import threading
import select

def exact(s,n):
    data=b''
    while len(data)<n:
        chunk=s.recv(n-len(data))
        if not chunk: raise EOFError()
        data+=chunk
    return data

def client(c,remote):
    try:
        with c:
            version,count=exact(c,2);exact(c,count)
            if version!=5: return
            c.sendall(b'\x05\x00')
            version,cmd,_,kind=exact(c,4)
            if cmd!=1 or kind!=1: return
            address=socket.inet_ntoa(exact(c,4));port=struct.unpack('!H',exact(c,2))[0]
            # Fixture cannot be used as a general network relay.
            if address!='1.1.1.1' or port!=18096: return
            with socket.create_connection((address,port),timeout=3) as upstream:
                print('DFW_SOCKS source='+remote[0]+' target='+address+':'+str(port),flush=True)
                c.sendall(b'\x05\x00\x00\x01'+socket.inet_aton('1.1.1.1')+struct.pack('!H',1080))
                while True:
                    ready,_,_=select.select([c,upstream],[],[],10)
                    if not ready: return
                    for source in ready:
                        data=source.recv(65535)
                        if not data: return
                        (upstream if source is c else c).sendall(data)
    except (OSError,EOFError): pass

with socket.socket() as s:
    s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    s.bind(('1.1.1.1',1080));s.listen(16)
    while True:
        c,remote=s.accept();threading.Thread(target=client,args=(c,remote),daemon=True).start()
