#!/usr/bin/env python3
"""Exercise signed-local connector through fresh disposable ThingsPanel REST APIs.
No production endpoint, credentials, or data can be configured."""
import datetime as dt
import json, math, pathlib, secrets, sys, time, urllib.error, urllib.parse, urllib.request, uuid

base="http://127.0.0.1:8080"
fixture=pathlib.Path(sys.argv[1]).resolve()
fingerprint=sys.argv[2]
if not fingerprint.startswith('SHA256:'): raise RuntimeError('fixture public-key fingerprint not found')
run=uuid.uuid4().hex[:12]
pw='Tp!'+secrets.token_hex(12)+'9aA'
email='admin-'+run+'@example.invalid'
tenant='tenant-'+run+'@example.invalid'
result={}
def request(method,path,data=None,token=None):
    headers={'Content-Type':'application/json'}
    if token: headers['x-token']=token
    try:
        with urllib.request.urlopen(urllib.request.Request(base+path,method=method,headers=headers,data=None if data is None else json.dumps(data).encode()),timeout=30) as resp:
            body=json.load(resp)
    except (urllib.error.URLError,ValueError) as err:
        raise RuntimeError(f'{method} {path.split("?")[0]} failed ({type(err).__name__})') from None
    if str(body.get('code'))!='200':raise RuntimeError(f'{method} {path.split("?")[0]} business code={body.get("code")}')
    return body.get('data')
def get(path,token=None,**args):
    return request('GET',path+('?' + urllib.parse.urlencode(args) if args else ''),token=token)
def post(path,obj,token=None):return request('POST',path,obj,token)
def mark(key):
    result[key]='PASS';print(key+' PASS',flush=True)
def wait_for(fn,desc,seconds=240):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        ret=fn()
        if ret:return ret
        time.sleep(5)
    raise RuntimeError(desc+' timeout')
def csv(value):
    tmp=fixture/'snapshot.next';tmp.write_text(f'device_id,temperature,state\nsynthetic-meter,{value},on\n',encoding='utf-8')
    tmp.replace(fixture/'meters.csv')
def observation(token,did,expected=None,after=None):
    rows=get('/api/v1/telemetry/datas/current/'+did,token)
    for row in rows or []:
        if row['device_id']==did and row['key']=='temperature':
            if expected is not None and (not isinstance(row['value'],(int,float)) or not math.isclose(row['value'],expected)):
                continue
            stamp=dt.datetime.fromisoformat(row['ts'].replace('Z','+00:00'))
            if after is not None and stamp<=after:continue
            return (row['value'],stamp)
    return None
try:
    if get('/api/v1/tenant/setup-state')['has_admin']:raise RuntimeError('refusing non-fresh platform')
    admin=post('/api/v1/tenant/super-admin/init',{'email':email,'password':pw,'confirm_password':pw})['token']
    mark('fresh_platform_admin')
    catalog=get('/api/v1/plugin/catalog',admin)
    item=next(x for x in catalog if x['id']=='ftp-sftp')
    if item['version']!='0.1.0' or item.get('installation'):raise RuntimeError('unexpected existing install/version')
    installation=post('/api/v1/plugin/installs',{'plugin_id':'ftp-sftp','config':{}},admin)
    install_id=installation['id']
    def health():
        r=get('/api/v1/plugin/installs/'+install_id,admin)
        if r.get('state')=='failed':raise RuntimeError('plug-in install failed code='+str(r.get('error_code')))
        return r if r.get('state')=='enabled' and r.get('health')=='ok' else None
    wait_for(health,'signed catalog install/health')
    mark('signed_local_agent_install')
    post('/api/v1/user',{'name':'synthetic tenant','email':tenant,'password':pw,'phone_number':'fixture-'+run},admin)
    token=post('/api/v1/login',{'email':tenant,'password':pw})['token']
    plugin=get('/api/v1/service/plugin/info',token,service_identifier='ftp-sftp')
    cfg={'source_id':run,'transport':'sftp','address':'sftp-fixture:2022','username':'synthetic','password':'fixture-only','file_path':'/fixtures/meters.csv','id_column':'device_id','number_columns':'temperature','host_key_sha256':fingerprint}
    voucher=json.dumps(cfg,separators=(',',':'))
    acc=post('/api/v1/service/access',{'name':'test-csv-'+run,'service_plugin_id':plugin['id'],'voucher':voucher},token)['id']
    discovered=get('/api/v1/service/access/device/list',token,voucher=voucher,page=1,page_size=10)
    rows=discovered['list']; row=next(x for x in rows if x['device_name']=='synthetic-meter')
    pc=json.loads(row['protocol_config'])
    pc['device_number']=row['device_number']
    created=post('/api/v1/device/service/access/batch',{'service_access_id':acc,'device_list':[{'device_name':row['device_name'],'device_number':row['device_number'],'protocol_config':json.dumps(pc)}]},token)
    did=created[0]['id']
    mark('tenant_discovery_binding')
    first=wait_for(lambda:observation(token,did,22.4),'first telemetry')
    csv(41.8)
    second=wait_for(lambda:observation(token,did,41.8,first[1]),'changed telemetry')
    result['changed_readback']={'value':second[0],'timestamp':str(second[1])}
    mark('changed_telemetry_timestamp')
    # An API deletion unregisters this bound device. Prove it disappears from
    # actual tenant discovery and cannot return later telemetry under its old ID.
    request('DELETE','/api/v1/device/'+did,token=token)
    csv(85.3)
    time.sleep(75)
    current=get('/api/v1/service/access/device/list',token,voucher=voucher,page=1,page_size=10)
    row2=next(x for x in current['list'] if x['device_number']==row['device_number'])
    if row2.get('is_bind'):raise RuntimeError('device still bound')
    try:
        observed=observation(token,did,85.3,second[1])
        if observed:raise RuntimeError('new telemetry still present for deleted ID')
    except RuntimeError as error:
        # Permission / existence failure is expected after device deletion.
        if not str(error).startswith('GET /api/v1/telemetry/datas/current/'):raise
    mark('device_unbind')
    # Explicitly bind same row again, check platform identity is new and telemetry resumes.
    rebound=post('/api/v1/device/service/access/batch',{'service_access_id':acc,'device_list':[{'device_name':row['device_name'],'device_number':row['device_number'],'protocol_config':json.dumps(pc)}]},token)
    new_id=rebound[0]['id']
    if new_id==did:raise RuntimeError('unexpected reused device ID')
    wait_for(lambda:observation(token,new_id,85.3),'rebound telemetry')
    mark('rebind_new_identity')
finally:
    pathlib.Path('platform-smoke-result.json').write_text(json.dumps(result,indent=2))
