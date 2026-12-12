#!/usr/bin/env python3
"""Export a public Docker Hub image without reading Docker config or host credentials."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import urllib.error
import urllib.parse
import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args): return None

p=argparse.ArgumentParser()
p.add_argument('--image',default='louislam/dockge:1')
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
repo,tag=a.image.rsplit(':',1)
assert repo in ('louislam/dockge',), 'only the documented public test image is supported'
output=a.output.resolve()
output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
cache=output.parent/'registry-cache'
cache.mkdir(mode=0o700,exist_ok=True)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
url='https://auth.docker.io/token?'+urllib.parse.urlencode({'service':'registry.docker.io','scope':f'repository:{repo}:pull'})
with opener.open(url,timeout=30) as r: token=json.load(r)['token']
accept=', '.join(['application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json',
                  'application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'])

def fetch(path):
    req=urllib.request.Request('https://registry-1.docker.io/v2/'+repo+'/'+path,
                               headers={'Authorization':'Bearer '+token,'Accept':accept})
    try: return opener.open(req,timeout=60)
    except urllib.error.HTTPError as e:
        if e.code not in (301,302,307,308): raise
        # Never forward the anonymous bearer credential to blob storage.
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(e.headers['Location']),timeout=60)

with fetch('manifests/'+tag) as r: manifest=json.load(r)
if 'manifests' in manifest:
    candidate=[m for m in manifest['manifests'] if m.get('platform',{}).get('architecture')=='amd64'
               and m.get('platform',{}).get('os')=='linux']
    assert len(candidate)==1
    with fetch('manifests/'+candidate[0]['digest']) as r: manifest=json.load(r)

def blob(desc):
    algorithm,value=desc['digest'].split(':')
    assert algorithm=='sha256'
    target=cache/value
    if not target.exists():
        with fetch('blobs/'+desc['digest']) as r, target.with_suffix('.partial').open('wb') as f:
            shutil.copyfileobj(r,f)
        target.with_suffix('.partial').rename(target)
    # OCI blob addressing is part of the image format, not a source-file evidence ledger.
    with target.open('rb') as f:
        assert hashlib.file_digest(f,'sha256').hexdigest()==value, 'registry blob digest mismatch'
    assert target.stat().st_size==desc['size']
    return target

config=blob(manifest['config'])
layers=[blob(d) for d in manifest['layers']]
with tarfile.open(output,'w') as tar:
    config_name=manifest['config']['digest'].split(':')[1]+'.json'
    tar.add(config,arcname=config_name)
    names=[]
    for desc,path in zip(manifest['layers'],layers):
        name=desc['digest'].split(':')[1]+'/layer.tar'
        unpacked=cache/(path.name+'.tar')
        if not unpacked.exists():
            with gzip.open(path,'rb') as source,unpacked.open('wb') as dest: shutil.copyfileobj(source,dest)
        tar.add(unpacked,arcname=name)
        names.append(name)
    data=json.dumps([{'Config':config_name,'RepoTags':[a.image],'Layers':names}]).encode()
    member=tarfile.TarInfo('manifest.json');member.size=len(data)
    tar.addfile(member,io.BytesIO(data))
print('Public amd64 image exported:',a.image,'bytes=',output.stat().st_size)
