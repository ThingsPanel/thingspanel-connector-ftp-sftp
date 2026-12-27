#!/usr/bin/env python3
"""Make *only an isolated stage catalog* from the official verified active catalog and real archive.
No state pointers, production trust root, official server, or published asset is changed."""
import argparse, json, pathlib, subprocess, sys, time
p=argparse.ArgumentParser()
p.add_argument('installer',type=pathlib.Path);p.add_argument('stack',type=pathlib.Path)
p.add_argument('archive',type=pathlib.Path);p.add_argument('out',type=pathlib.Path)
p.add_argument('store',choices=['classic','containerd'])
a=p.parse_args()
sys.path.insert(0,str(a.installer.resolve()/'tools'))
import build_connector_catalog as checks
import plugin_catalog
sys.path.insert(0,str(a.installer.resolve()/'config/native'))
import update
bundle=update.active_plugin_directory(a.stack)
if bundle is None: raise RuntimeError('no official activated bundle')
official=a.out/'official-root.pem';a.out.mkdir(mode=0o700,parents=True,exist_ok=True)
official.write_bytes(update.PLUGIN_TRUST_PEM)
catalog=plugin_catalog.load_verified(bundle/'plugins/plugin-catalog.json',official)
catalog_store=catalog.get('image_store','classic')
if catalog['target_platform']!='linux/amd64' or catalog_store!=a.store:raise RuntimeError('Docker store disagrees with activated catalog')
original=list(catalog['plugins'])
if any(p['id']=='ftp-sftp' for p in original):raise RuntimeError('ID collision with production baseline')
meta=checks.image_metadata(a.archive,'amd64','ftp-sftp')
sample=json.loads(pathlib.Path('plugin-catalog-entry.example.json').read_text())
assert sample['id']=='ftp-sftp' and sample['version']=='0.1.0'
sample['image_id']=meta['manifest_id'] if a.store=='containerd' else meta['image_id']
sample.update(image_archive_size=meta['image_archive_size'],image_archive_sha256=meta['image_archive_sha256'],image_platform='linux/amd64')
# Preview archive is preloaded into isolated Docker, no download attempted.
sample['env'].append('SERVICE_SYNC_INTERVAL=10s')
plugin_catalog.check_entry(sample)
catalog['plugins'].append(sample)
assert catalog['plugins'][:-1]==original
catalog['published_at']=max(int(time.time()),catalog['published_at']+1)
catalog['expires_at']=catalog['published_at']+86400
catalog['version']='staging-ftp-0.1.0'
plugin_catalog.validate_catalog_bundle(catalog)
out=a.out/'catalog';out.mkdir(mode=0o700)
cat=out/'plugin-catalog.json';cat.write_text(json.dumps(catalog,sort_keys=True,indent=1))
# Make ephemeral staging trust root, do not retain in artifact/log.
key=a.out/'temporary-stage-key.pem';pub=a.out/'temporary-stage-root.pem'
subprocess.run(['openssl','ecparam','-name','prime256v1','-genkey','-noout','-out',str(key)],check=True)
key.chmod(0o600)
subprocess.run(['openssl','ec','-in',str(key),'-pubout','-out',str(pub)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
subprocess.run(['openssl','dgst','-sha256','-sign',str(key),'-out',str(cat)+'.sig',str(cat)],check=True)
key.unlink()
plugin_catalog.load_verified(cat,pub)
print(json.dumps({'bundle':str(bundle),'catalog':str(cat),'root':str(pub),'image_id':sample['image_id']}))
