#!/usr/bin/env python3
"""Build an exact single-image archive meeting installer v1.4.10's dual OCI/Docker metadata check."""
import argparse, gzip, hashlib, io, json, struct, tarfile
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('arch', choices=['amd64','arm64'])
p.add_argument('binary',type=Path)
p.add_argument('ca',type=Path)
p.add_argument('output',type=Path)
p.add_argument('repo',type=Path)
a=p.parse_args()
def raw(x): return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def sha(b): return 'sha256:'+hashlib.sha256(b).hexdigest()
def add(t,n,b,mode=0o644):
    item=tarfile.TarInfo(n); item.mode=mode; item.size=len(b); item.mtime=0
    t.addfile(item,io.BytesIO(b))
app=a.binary.read_bytes()
if app[:4]!=b'\x7fELF' or struct.unpack_from('<H',app,18)[0]!={'amd64':62,'arm64':183}[a.arch]:
    raise SystemExit('wrong ELF architecture')
ca=a.ca.read_bytes()
if ca.count(b'BEGIN CERTIFICATE')<90: raise SystemExit('CA bundle missing')
layer_buffer=io.BytesIO()
with tarfile.open(fileobj=layer_buffer,mode='w') as layer:
    add(layer,'app',app,0o755)
    add(layer,'etc/ssl/certs/ca-certificates.crt',ca)
    for path in sorted([*a.repo.glob('LICENSE*'),*a.repo.glob('NOTICE*'),*(a.repo/'ci/third-party-licenses').rglob('*')]):
        if path.is_file() and not path.is_symlink():
            add(layer,'usr/share/doc/plugin/'+str(path.relative_to(a.repo)),path.read_bytes())
layer=layer_buffer.getvalue()
a.output.parent.mkdir(parents=True,exist_ok=True)
with tarfile.open(a.output,'w') as archive:
    def blob(b,kind):
        d=sha(b); path='blobs/'+d.replace(':','/'); add(archive,path,b)
        return {'digest':d,'mediaType':'application/vnd.oci.image.'+kind,'size':len(b)},path
    lay,path=blob(gzip.compress(layer,mtime=0),'layer.v1.tar+gzip')
    config={'architecture':a.arch,'os':'linux','config':{'Entrypoint':['/app'],'WorkingDir':'/','User':'65534:65534','Env':['PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin']},'rootfs':{'type':'layers','diff_ids':[sha(layer)]},'history':[{'created_by':'ThingsPanel isolated acceptance'}]}
    conf,cp=blob(raw(config),'config.v1+json')
    manifest,_=blob(raw({'schemaVersion':2,'mediaType':'application/vnd.oci.image.manifest.v1+json','config':conf,'layers':[lay]}),'manifest.v1+json')
    tag='thingspanel/ftp-sftp-connector:0.1.0-'+a.arch
    manifest.update(platform={'os':'linux','architecture':a.arch},annotations={'org.opencontainers.image.ref.name':tag,'io.containerd.image.name':'docker.io/'+tag})
    add(archive,'index.json',raw({'schemaVersion':2,'manifests':[manifest]}))
    add(archive,'oci-layout',raw({'imageLayoutVersion':'1.0.0'}))
    add(archive,'manifest.json',raw([{'Config':cp,'RepoTags':[tag],'Layers':[path]}]))
print(a.arch,conf['digest'])
