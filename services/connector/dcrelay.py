"""Loopback RTSP relay, ported unchanged in behaviour from SAI Offline (sai/rtsp_relay.py, 0.7.2 real-NVR fix).

Why: Hikvision NVRs (found on a DS-7616NI-Q2, 2026-10-29) challenge every RTSP request for the login and break the
session when a later request (PLAY) arrives without it; FFmpeg's own RTSP login then gives grey or garbled pictures.
This relay sits between the decoder (on 127.0.0.1) and the camera, answers the login on every request up front as
players do (Digest with a growing nonce count), keeps the password out of the decoder, refuses redirects and foreign
control URLs, and requires RTP interleaved on the one TCP connection, so the decoder never dials anything else.
The only change from SAI: the camera must be a private address on this computer's own network (SAI used its route
policy instead).
"""
import hashlib
import re
import select
import socket
import ssl
import threading
from urllib.parse import urlsplit,urlunsplit,unquote
import ipaddress


class DestinationDenied(ValueError):
    pass


def resolve_destination(url):
    """The camera address, only if it is a private IPv4 address on this computer's own network."""
    import dcdiscovery

    parsed = urlsplit(url)
    if parsed.scheme not in ("rtsp", "rtsps") or not parsed.hostname or parsed.fragment:
        raise DestinationDenied("UNSUPPORTED_SOURCE")
    port = parsed.port or {"rtsp": 554, "rtsps": 322}[parsed.scheme]
    try:
        address = str(ipaddress.ip_address(parsed.hostname))
    except ValueError:
        raise DestinationDenied("CAMERA_MUST_BE_AN_IP_ADDRESS") from None
    if not dcdiscovery.on_own_network(address):
        raise DestinationDenied("CAMERA_NOT_ON_THIS_NETWORK")
    return parsed, address, port

LIMIT=1_000_000

def message(buffer):
    if not buffer: return None
    if buffer[0]==36:  # RFC 2326 interleaved media
        if len(buffer)<4: return None
        size=4+int.from_bytes(buffer[2:4],'big')
        return (buffer[:size],buffer[size:]) if len(buffer)>=size else None
    end=buffer.find(b'\r\n\r\n')
    if end<0:
        if len(buffer)>65536: raise ValueError('RTSP_HEADER_LIMIT')
        return None
    header=buffer[:end].decode('latin1')
    length=re.search(r'(?im)^Content-Length:\s*(\d+)\s*$',header)
    size=int(length[1]) if length else 0
    if size>LIMIT: raise ValueError('RTSP_BODY_LIMIT')
    total=end+4+size
    return (buffer[:total],buffer[total:]) if len(buffer)>=total else None

class RtspRelay:
    def __init__(self,url,policy=None):
        self.origin,self.address,self.port=resolve_destination(url)
        self.url=url;self.stop_event=threading.Event();self.sockets=[]
        # Diagnostics without URLs or credentials: RTSP steps, media volume, failure code.
        self.trace=[];self.media_bytes=0;self.error=None
        self.listener=socket.socket();self.listener.bind(('127.0.0.1',0));self.listener.listen(1);self.listener.settimeout(.5)
        self.local_authority='127.0.0.1:'+str(self.listener.getsockname()[1])
        self.origin_authority=('['+self.origin.hostname+']' if ':' in self.origin.hostname else self.origin.hostname)+':'+str(self.port)
        self.local_base='rtsp://'+self.local_authority
        self.origin_base=self.origin.scheme+'://'+self.origin_authority
        # Do not put credentials into the loopback URI. Auth challenges are handled
        # with the approved source credentials when FFmpeg responds to the challenge.
        self.local_url=urlunsplit(('rtsp',self.local_authority,self.origin.path,self.origin.query,''))
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()

    def rewrite_server(self,data):
        if data.startswith(b'$'): return data
        header,body=data.split(b'\r\n\r\n',1)
        text=header.decode('latin1');status=int(text.split('\r\n',1)[0].split()[1])
        if 300<=status<400: raise ValueError('RTSP_REDIRECT_REJECTED')
        def replace(m):
            value=m[0];parsed=urlsplit(value)
            if parsed.hostname!=self.origin.hostname or (parsed.port or (322 if parsed.scheme=='rtsps' else 554))!=self.port:
                raise ValueError('FOREIGN_RTSP_CONTROL_REJECTED')
            return urlunsplit(('rtsp',self.local_authority,parsed.path,parsed.query,parsed.fragment))
        text=re.sub(r'rtsps?://[^\s\r\n<>]+',replace,text)
        if body:
            content_type=re.search(r'(?im)^Content-Type:\s*([^\r\n]+)',text)
            if content_type and 'application/sdp' in content_type[1].lower():
                sdp=body.decode('utf-8')
                if re.search(r'(?im)^a=control:(?!rtsp[s]?://)[a-z]+://',sdp): raise ValueError('FOREIGN_CONTROL_PROTOCOL_REJECTED')
                sdp=re.sub(r'rtsps?://[^\s\r\n<>]+',replace,sdp);body=sdp.encode()
                text=re.sub(r'(?im)^Content-Length:\s*\d+',f'Content-Length: {len(body)}',text)
        # The relay handles upstream auth so no camera credential is exposed to the
        # decoder. Suppress server challenges only after handling them in run().
        return text.encode('latin1')+b'\r\n\r\n'+body

    def rewrite_client(self,data):
        if data.startswith(b'$'): return data
        head,body=data.split(b'\r\n\r\n',1);lines=head.decode('latin1').split('\r\n');parts=lines[0].split(' ')
        if len(parts)!=3 or parts[0] not in ('OPTIONS','DESCRIBE','SETUP','PLAY','PAUSE','TEARDOWN','GET_PARAMETER','SET_PARAMETER'):
            raise ValueError('UNSUPPORTED_RTSP_METHOD')
        if parts[1]!='*':
            parsed=urlsplit(parts[1])
            if parsed.scheme!='rtsp' or parsed.netloc!=self.local_authority: raise ValueError('FOREIGN_RTSP_REQUEST_REJECTED')
            parts[1]=urlunsplit((self.origin.scheme,self.origin_authority,parsed.path,parsed.query,''))
        if any('transport:'==line[:10].lower() and 'RTP/AVP/TCP' not in line.upper() for line in lines[1:]):
            raise ValueError('INTERLEAVED_TCP_REQUIRED')
        lines[0]=' '.join(parts)
        return '\r\n'.join(lines).encode('latin1')+b'\r\n\r\n'+body

    def authorization(self,request,response):
        header=response.split(b'\r\n\r\n',1)[0].decode('latin1')
        offered=[m.strip() for m in re.findall(r'(?im)^WWW-Authenticate:\s*(.+)$',header)]
        if not offered: return None
        # Prefer Digest when a camera offers both, whatever the header order.
        challenge=next((c for c in offered if c.lower().startswith('digest ')),offered[0])
        username=unquote(self.origin.username or '');password=unquote(self.origin.password or '')
        if not username: return None
        first=request.split(b'\r\n',1)[0].decode('latin1').split();method,uri=first[:2]
        if challenge.lower().startswith('basic '):
            import base64
            auth='Basic '+base64.b64encode((username+':'+password).encode()).decode()
        elif challenge.lower().startswith('digest '):
            values={k.lower():v or bare for k,v,bare in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]+))',challenge)}
            if values.get('algorithm','MD5').upper()!='MD5': return None
            realm=values.get('realm','');nonce=values.get('nonce','');cnonce=hashlib.sha256(request).hexdigest()[:16]
            if any('"' in v or '\r' in v or '\n' in v for v in (username,realm,nonce,uri)): return None
            md5=lambda v:hashlib.md5(v.encode()).hexdigest();ha1=md5(username+':'+realm+':'+password);ha2=md5(method+':'+uri)
            extra=''
            if values.get('qop'):
                if 'auth' not in values['qop'].split(','): return None
                # The same nonce answers several requests, so the nonce count must grow.
                self.nonce_counts=getattr(self,'nonce_counts',{});count=self.nonce_counts[nonce]=self.nonce_counts.get(nonce,0)+1;nc=f'{count:08x}'
                result=md5(ha1+':'+nonce+':'+nc+':'+cnonce+':auth:'+ha2);extra=f', qop=auth, nc={nc}, cnonce="{cnonce}"'
            else: result=md5(ha1+':'+nonce+':'+ha2)
            auth=f'Digest username="{username}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{result}"'+extra
        else: return None
        head,body=request.split(b'\r\n\r\n',1)
        return head+b'\r\nAuthorization: '+auth.encode('latin1')+b'\r\n\r\n'+body

    def run(self):
        client=upstream=None
        try:
            while not self.stop_event.is_set():
                try: client,_=self.listener.accept();break
                except socket.timeout: continue
            if client is None:return
            upstream=socket.create_connection((self.address,self.port),timeout=8)
            if self.origin.scheme=='rtsps': upstream=ssl.create_default_context().wrap_socket(upstream,server_hostname=self.origin.hostname)
            client.settimeout(8);upstream.settimeout(8);self.sockets=[client,upstream]
            # Once a server has challenged, answer that challenge on every later request
            # up front, as RTSP players do. Some recorders (Hikvision NVRs) drop the
            # session when PLAY first arrives without credentials and then reply 455.
            buffers={client:b'',upstream:b''};last_request=None;retried=False;challenge=None
            while not self.stop_event.is_set():
                readable,_,_=select.select([client,upstream],[],[],.5)
                for source in readable:
                    block=source.recv(65536)
                    if not block:return
                    buffers[source]+=block
                    if len(buffers[source])>LIMIT+65536: raise ValueError('RELAY_BUFFER_LIMIT')
                    while parsed:=message(buffers[source]):
                        data,buffers[source]=parsed
                        if source is client:
                            data=self.rewrite_client(data)
                            if not data.startswith(b'$'):
                                last_request=data;retried=False
                                if challenge:data=self.authorization(data,challenge) or data
                            upstream.sendall(data)
                        else:
                            if data.startswith(b'$'):self.media_bytes+=len(data)
                            elif last_request:
                                step=last_request.split(b' ',1)[0].decode('latin1')+' '+data.split(b' ',2)[1].decode('latin1')
                                self.trace=(self.trace+[step])[-12:]
                            if data.startswith(b'RTSP/1.0 401') and last_request and not retried:
                                challenge=data
                                authorized=self.authorization(last_request,data)
                                if authorized:
                                    upstream.sendall(authorized);retried=True;continue
                            client.sendall(self.rewrite_server(data))
        except Exception as exc:
            # No URLs/auth challenges/native data: only a code or exception type.
            self.error=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
        finally:
            for item in (client,upstream):
                if item:
                    try:item.close()
                    except OSError:pass

    def stop(self):
        self.stop_event.set();self.listener.close()
        for item in self.sockets:
            try:item.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        self.thread.join(timeout=2)
