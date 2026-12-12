"""Actual miniupnpd SOAP mapping and legal WAN delivery through the static guard."""
import json
import time
from driver import request


def test(work):
    results=[]
    def guest(cmd):
        r=request(work,{'action':'guest','command':cmd})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/upnp.json').write_text(json.dumps(results,indent=2))
    # The isolated WAN uses RFC 5737 addresses; this daemon otherwise refuses all mappings.
    guest('uci set upnpd.config.ext_allow_private_ipv4=1; uci set upnpd.config.enabled=1; uci set upnpd.config.external_iface=wan; uci set upnpd.config.internal_iface=lan; uci commit upnpd; /etc/init.d/miniupnpd restart')
    folder=work/'transfer/legal'
    folder.mkdir(exist_ok=True);(folder/'index.html').write_text('DFW_PUBLIC_CONTROL')
    request(work,{'action':'peer','role':'server','background':True,'argv':['python3','-m','http.server','18082','--bind','192.0.2.80','--directory',str(folder)]})
    template='''import urllib.request,urllib.error,xml.etree.ElementTree as ET
root=ET.fromstring(urllib.request.urlopen('http://192.0.2.1:5000/rootDesc.xml',timeout=3).read())
ns={'u':'urn:schemas-upnp-org:device-1-0'}
services=root.findall('.//u:service',ns)
service=next(s for s in services if 'WANIPConnection' in s.find('u:serviceType',ns).text)
kind=service.find('u:serviceType',ns).text
url='http://192.0.2.1:5000'+service.find('u:controlURL',ns).text
args=ARGS
body=('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:ACTION xmlns:u="'+kind+'">'+''.join('<'+k+'>'+v+'</'+k+'>' for k,v in args.items())+'</u:ACTION></s:Body></s:Envelope>').encode()
r=urllib.request.Request(url,data=body,headers={'Content-Type':'text/xml; charset="utf-8"','SOAPAction':'"'+kind+'#ACTION"'})
try: print(urllib.request.urlopen(r,timeout=3).read().decode())
except urllib.error.HTTPError as e: print(e.read().decode()); raise
'''
    def soap(action,args):
        code=template.replace('ARGS',repr(args)).replace('ACTION',action)
        r=request(work,{'action':'peer','role':'server','argv':['python3','-c',code]})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    args={'NewRemoteHost':'','NewExternalPort':'18102','NewProtocol':'TCP','NewInternalPort':'18082',
          'NewInternalClient':'192.0.2.80','NewEnabled':'1','NewPortMappingDescription':'dfw-local','NewLeaseDuration':'120'}
    deadline=time.monotonic()+10
    while True:
        try: out=soap('AddPortMapping',args);break
        except AssertionError:
            if time.monotonic()>deadline: raise
            time.sleep(.2)
    record('real miniupnpd AddPortMapping accepted for declared non-Docker target',out)
    try:
        out=soap('GetSpecificPortMappingEntry',{'NewRemoteHost':'','NewExternalPort':'18102','NewProtocol':'TCP'})
        if '192.0.2.80' not in out or '18082' not in out: raise AssertionError(out)
        record('actual mapping read back from miniupnpd',out)
        code='import urllib.request; print(urllib.request.urlopen("http://198.51.100.2:18102/",timeout=3).read().decode())'
        r=request(work,{'action':'peer','role':'outside','argv':['python3','-c',code]})
        if r['rc'] or 'DFW_PUBLIC_CONTROL' not in r['output']: raise AssertionError(r['output'])
        record('UPnP WAN forwarding survives independent guard and later fw4 policy',r['output'])
        guest('/usr/libexec/docker-fw4-bridge sync; fw4 check')
        r=request(work,{'action':'peer','role':'outside','argv':['python3','-c',code]})
        if r['rc']: raise AssertionError(r['output'])
        record('dynamic reconciliation leaves the existing UPnP mapping usable',r['output'])
    finally:
        soap('DeletePortMapping',{'NewRemoteHost':'','NewExternalPort':'18102','NewProtocol':'TCP'})
    print(f'{len(results)} UPnP checks passed')
