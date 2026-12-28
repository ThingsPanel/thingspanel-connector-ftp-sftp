#!/usr/bin/env python3
"""Fresh disposable CE only. No public market calls or production access. Run on SFTP platform gate after fresh stack starts, before platform_smoke.py. The API auth adapter may need an isolated correction if CLI target differs."""
import hashlib, json, os, pathlib, secrets, urllib.request, urllib.error
ROOT=pathlib.Path(__file__).resolve().parent
BASE='http://127.0.0.1:8080'
if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':
    raise SystemExit('Only fresh GitHub-hosted runner supported')
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
opener=urllib.request.build_opener(NoRedirect())
def request(method,path,data=None,token=None,idem=None,legacy=True):
    headers={'Content-Type':'application/json'}
    if token: headers.update({'x-token':token,'Authorization':'Bearer '+token})
    if idem: headers['Idempotency-Key']=idem
    r=urllib.request.Request(BASE+path,method=method,headers=headers,data=None if data is None else json.dumps(data,separators=(',',':')).encode())
    with opener.open(r,timeout=30) as q: out=json.load(q)
    if legacy:
        if str(out.get('code'))!='200':raise RuntimeError(f'{method} {path} legacy code={out.get("code")}')
        return out.get('data')
    return out.get('data',out)
def verify_fields(actual, expected):
    # core.BuildSnapshot canonicalizes only top-level fields; preserve enum/parameter order.
    def key(f): return (f.get('sortOrder', 0), f['kind'], f['identifier'].encode('utf-8'))
    def semantics(f):
        return {k:f.get(k) for k in ('kind','identifier','nameI18n','descriptionI18n','access','valueType','unit','parameters')} | {'sortOrder':f.get('sortOrder',0)}
    a,e=actual['fields'],expected['fields']
    am,em=({f['identifier']:semantics(f) for f in seq} for seq in (a,e))
    assert len(am)==len(a) and len(em)==len(e), 'duplicate identifier'
    missing,extra=sorted(em.keys()-am.keys()),sorted(am.keys()-em.keys())
    changed={i:sorted(k for k in em[i] if em[i][k]!=am[i][k]) for i in sorted(em.keys()&am.keys()) if em[i]!=am[i]}
    assert not (missing or extra or changed), f'field mismatch missing={missing} extra={extra} changed={changed}'
    assert [f['identifier'] for f in a]==[f['identifier'] for f in sorted(e,key=key)], 'incorrect canonical field order'
    if [f['identifier'] for f in a]!=[f['identifier'] for f in e]: print('Verified canonical order only; all field semantics match',flush=True)
def idem(operation,payload):
    return 'tp-template-fixture-'+hashlib.sha256((operation+json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':'))).encode()).hexdigest()
if request('GET','/api/v1/tenant/setup-state').get('has_admin'):
    raise SystemExit('Refusing existing tenant/database')
run=secrets.token_hex(6);pw='Tp!'+secrets.token_hex(12)+'9aA'
admin=request('POST','/api/v1/tenant/super-admin/init',{'email':'fixture-admin-'+run+'@example.invalid','password':pw,'confirm_password':pw})['token']
email='fixture-tenant-'+run+'@example.invalid'
request('POST','/api/v1/user',{'name':'native template fixture','email':email,'password':pw,'phone_number':'fixture-'+run},admin)
token=request('POST','/api/v1/login',{'email':email,'password':pw})['token']
results=[]
for path in sorted(ROOT.glob('*/native-create-draft.json')):
    doc=json.loads(path.read_text())
    created=request('POST','/api/v2/thing-model-commands/create',doc,token,idem('create',doc),legacy=False)
    assert created['modelID'] and created['draftRevision'] and created['resourcesRevision'] is not None
    cmd={'modelID':created['modelID'],'expectedDraftRevision':created['draftRevision'],'expectedResourcesRevision':created['resourcesRevision'],'changelog':'Isolated validated read-only model draft'}
    published=request('POST','/api/v2/thing-model-commands/publish',cmd,token,idem('publish',cmd),legacy=False)
    actual=request('GET',f'/api/v2/thing-models/{created["modelID"]}/versions/{published["publishedRevision"]}',token=token,legacy=False)
    assert actual['modelID']==created['modelID'] and actual['publishedRevision']==published['publishedRevision']
    assert actual['snapshotID'] and len(actual['checksum'])==64 and actual['resources']['modelID']==created['modelID']
    verify_fields(actual['model'],doc['model'])
    results.append({'profile':path.parent.name,'status':'native snapshot roundtrip PASS','fields':len(actual['model']['fields'])})
    # Preserve genuine snapshot envelope only for the disposable acceptance evidence.
    # Do not claim production publisher provenance from a transient fixture.
    print(path.parent.name,'native snapshot roundtrip PASS',flush=True)
(ROOT/'isolated-native-summary.json').write_text(json.dumps(results,indent=2))
