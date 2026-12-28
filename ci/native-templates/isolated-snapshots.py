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
    fields=lambda d: [(f['identifier'],f['kind'],f['valueType']['kind'],f['access']) for f in d['fields']]
    assert fields(actual['model'])==fields(doc['model'])
    results.append({'profile':path.parent.name,'status':'native snapshot roundtrip PASS','fields':len(actual['model']['fields'])})
    # Preserve genuine snapshot envelope only for the disposable acceptance evidence.
    # Do not claim production publisher provenance from a transient fixture.
    print(path.parent.name,'native snapshot roundtrip PASS',flush=True)
(ROOT/'isolated-native-summary.json').write_text(json.dumps(results,indent=2))
