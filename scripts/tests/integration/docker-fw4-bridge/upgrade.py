"""Build a metadata-only newer local test IPK; no remote opkg feed is contacted."""
from pathlib import Path
import io
import re
import tarfile
from driver import request,ROOT
from fix_common import guest


def package():
    makefile=(ROOT/'package/docker-fw4-bridge/Makefile').read_text()
    version=re.search(r'^PKG_VERSION:=(.+)$',makefile,re.M).group(1)
    release=re.search(r'^PKG_RELEASE:=(.+)$',makefile,re.M).group(1)
    p=ROOT/('bin/packages/x86_64/base/docker-fw4-bridge_'+version+'-'+release+'_all.ipk')
    if not p.is_file(): raise RuntimeError('build current source package first: '+str(p))
    return p,version+'-'+release


def prepare(work):
    source,source_version=package()
    installed=guest(work,'opkg status docker-fw4-bridge')['output'].replace('\r','')
    base=source_version.rsplit('-',1)[0]
    versions=re.findall(r'^Version: '+re.escape(base)+r'-(\d+)$',installed,re.M)
    release=max([int(source_version.rsplit('-',1)[1])]+[int(v) for v in versions])+1
    version=base+'-'+str(release)
    newer=work/('transfer/docker-fw4-bridge_'+version+'_all.ipk')
    with tarfile.open(source,'r:gz') as tar:
        members={m.name.lstrip('./'):tar.extractfile(m).read() for m in tar if m.isfile()}
    controls=[]
    with tarfile.open(fileobj=io.BytesIO(members['control.tar.gz']),mode='r:gz') as tar:
        for m in tar:
            controls.append((m,tar.extractfile(m).read() if m.isfile() else None))
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode='w:gz') as tar:
        for m,data in controls:
            if m.name.lstrip('./')=='control':
                data=data.replace(('Version: '+source_version).encode(),('Version: '+version).encode())
                control=data.decode()
            if data is not None: m.size=len(data)
            tar.addfile(m,io.BytesIO(data) if data is not None else None)
    members['control.tar.gz']=out.getvalue()
    with tarfile.open(newer,'w:gz') as tar:
        for name,data in members.items():
            m=tarfile.TarInfo('./'+name);m.size=len(data);m.mode=0o644
            tar.addfile(m,io.BytesIO(data))
    index=work/'transfer/dfw-upgrade-index'
    index.write_text(control+'Filename: '+newer.name+'\nSize: '+str(newer.stat().st_size)+'\n\n')
    for p,target in ((newer,'/tmp/'+newer.name),(index,'/tmp/dfw-upgrade-index')):
        r=request(work,{'action':'transfer','source':str(p),'target':target})
        if r['rc']: raise AssertionError(r['output'])
    guest(work,"mkdir -p /tmp/dfw-opkg-lists; cp /tmp/dfw-upgrade-index /tmp/dfw-opkg-lists/dfwtest; printf '%s\\n' 'dest root /' 'lists_dir ext /tmp/dfw-opkg-lists' 'src dfwtest file:///tmp' >/tmp/dfw-opkg.conf")
    return 'opkg -f /tmp/dfw-opkg.conf upgrade docker-fw4-bridge',version
