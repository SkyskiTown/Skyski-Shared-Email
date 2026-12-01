import os,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
TMP=tempfile.TemporaryDirectory();os.environ['DATA_DIR']=TMP.name
import app as a
from mailcore import parse,compose
from fastapi.testclient import TestClient
from email.message import EmailMessage
from email.utils import formatdate
import pytest

def raw(mid='<m1@sample.org>',body='hello',att=None,stamp=1700000000,sender='source@example.org'):
    m=EmailMessage();m['From']=sender;m['To']='target@example.org';m['Subject']='Test';m['Date']=formatdate(stamp);m['Message-ID']=mid;m.set_content(body)
    if att is not None:m.add_attachment(att,maintype='application',subtype='octet-stream',filename='data.bin')
    return m.as_bytes()
H={'X-Inbox-Request':'1'}
@pytest.fixture(scope='module')
def clients():
    a.init()
    with a.db() as c:
        for name,role in [('admin','admin'),('alice','agent'),('bob','agent')]:a.add_user(c,name,'pass-test-12345',role)
    with TestClient(a.app) as x:
        y=TestClient(a.app);z=TestClient(a.app)
        for cli,name in [(x,'admin'),(y,'alice'),(z,'bob')]:assert cli.post('/api/login',json={'name':name,'password':'pass-test-12345'},headers=H).status_code==200
        yield x,y,z

def test_parse_and_compose():
    p=parse(raw(att=b'one'));assert p['sender']=='source@example.org' and p['attachments'][0][2]==b'one'
    out,mid=compose('a@example.org','b@example.org','Re: Test','reply',p);assert b'In-Reply-To: <m1@sample.org>' in out and mid

def test_dedup():
    a.init()
    first=a.ingest('gmail','g1',raw());assert a.ingest('gmail','g1',raw())==first
    assert a.ingest('outlook','o1',raw())==first
    assert a.ingest('outlook','o2',raw(body='changed'))!=first
    second=a.ingest('gmail','g2',raw(mid='<m2@sample.org>',body='another',att=b'A'))
    assert a.ingest('outlook','o3',raw(mid='<m3@sample.org>',body='another',att=b'A',stamp=1700000010))==second
    assert a.ingest('outlook','o4',raw(mid='<m4@sample.org>',body='another',att=b'B'))!=second
    assert a.ingest('outlook','o5',raw(mid='<m5@sample.org>',body='another',att=b'A',stamp=1700010000))!=second
    assert a.ingest('gmail','g3',raw(mid='<m6@sample.org>',body='another',att=b'A'))!=second

def test_auth_audit_and_claim(clients):
    admin,alice,bob=clients;mid=a.ingest('gmail','gclaim',raw(mid='<claim@sample.org>',body='claim'))
    assert TestClient(a.app).get('/api/messages').status_code==401
    assert alice.post(f'/api/messages/{mid}/seen',json={}).status_code==403
    assert alice.post(f'/api/messages/{mid}/seen',json={},headers=H).status_code==200
    assert next(m for m in alice.get('/api/messages').json() if m['id']==mid)['seen']==1
    assert next(m for m in bob.get('/api/messages').json() if m['id']==mid)['seen']==0
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    assert bob.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==409
    assert bob.post(f'/api/messages/{mid}/action',json={'action':'assign','target':2},headers=H).status_code==403
    assert bob.get('/api/audit').status_code==403
    assert any(r['actor']=='alice' and r['action']=='claim' for r in admin.get('/api/audit').json())

def test_send_idempotent_and_default(clients,monkeypatch):
    admin,alice,bob=clients;calls=[];monkeypatch.setenv('REQUIRE_REVIEW','false')
    class Fake:
        def send(self,raw):calls.append(raw)
    monkeypatch.setattr(a,'client',lambda p:(Fake(),p+'@example.org'))
    mid=a.ingest('gmail','gsend',raw(mid='<send@sample.org>',body='send'))
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    payload={'request_id':'unique-request-000001','message_id':mid,'recipient':'source@example.org','subject':'Re: Test','body':'reply'}
    assert bob.post('/api/send',json=payload,headers=H).status_code==409
    r=alice.post('/api/send',json=payload,headers=H);assert r.status_code==200 and r.json()['status']=='accepted'
    assert alice.post('/api/send',json=payload,headers=H).json()['id']==r.json()['id'] and len(calls)==1
    assert b'From: gmail@example.org' in calls[0]
    assert alice.post('/api/send',json={**payload,'request_id':'unique-request-000002','provider':'outlook'},headers=H).status_code==409
    assert alice.post('/api/send',json={**payload,'request_id':'unique-request-000003','provider':'outlook','message_id':None},headers=H).json()['status']=='accepted'
    assert b'From: outlook@example.org' in calls[-1]

def test_unknown_no_auto_retry(clients,monkeypatch):
    admin,alice,bob=clients;calls=[];monkeypatch.setenv('REQUIRE_REVIEW','false')
    class Bad:
        def send(self,raw):calls.append(1);raise TimeoutError()
    monkeypatch.setattr(a,'client',lambda p:(Bad(),p+'@example.org'))
    mid=a.ingest('outlook','ounknown',raw(mid='<unknown@sample.org>',body='unknown'))
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    payload={'request_id':'unique-request-000004','message_id':mid,'recipient':'source@example.org','subject':'Re: Test','body':'reply','provider':'outlook'}
    r=alice.post('/api/send',json=payload,headers=H).json();assert r['status']=='unknown'
    assert alice.post('/api/send',json=payload,headers=H).json()['status']=='unknown' and len(calls)==1
    assert alice.post('/api/send',json={**payload,'request_id':'unique-request-000005','provider':'gmail'},headers=H).status_code==409
    assert alice.post(f"/api/outgoing/{r['id']}/resolve",json={'result':'confirmed_not_sent'},headers=H).status_code==403
    assert admin.post(f"/api/outgoing/{r['id']}/resolve",json={'result':'confirmed_not_sent'},headers=H).status_code==200

def test_attachment(clients):
    _,alice,_=clients;mid=a.ingest('gmail','gattach',raw(mid='<attach@sample.org>',att=b'file'))
    assert alice.get(f'/api/messages/{mid}/attachment/0').content==b'file'
    assert alice.get(f'/api/messages/{mid}/attachment/1').status_code==404

def test_draft_workflow(clients,monkeypatch):
    admin,alice,bob=clients;calls=[]
    class Fake:
        def send(self,raw):calls.append(raw)
    monkeypatch.setattr(a,'client',lambda p:(Fake(),p+'@example.org'))
    monkeypatch.setenv('REQUIRE_REVIEW','true')
    mid=a.ingest('gmail','draft-review',raw(mid='<draft@sample.org>',body='draft review'))
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    content={'message_id':mid,'recipient':'source@example.org','subject':'Re: Test','body':'first draft','reply':True}
    assert bob.post('/api/drafts',json=content,headers=H).status_code==409
    did=alice.post('/api/drafts',json=content,headers=H).json()['id'];path=f'/api/drafts/{did}'
    def act(cli,action,revision=1,note=''):return cli.post(path+'/action',json={'action':action,'revision':revision,'note':note},headers=H)
    def edit(cli,revision,**changes):return cli.put(path,json={**content,**changes,'revision':revision},headers=H)
    def send(cli,revision):return cli.post(path+'/send',json={'revision':revision},headers=H)
    assert alice.post('/api/send',json={**content,'request_id':'bypass-review-123456'},headers=H).status_code==403
    assert send(alice,1).status_code==409
    assert act(alice,'submit').status_code==200
    assert edit(alice,1,body='blocked').status_code==409
    assert act(alice,'approve').status_code==403 and act(bob,'approve').status_code==403
    assert act(admin,'reject',note='').status_code==400
    assert act(admin,'reject',note='Please revise').status_code==200
    assert edit(alice,1,body='second draft').json()['revision']==2
    assert act(alice,'submit',2).status_code==200
    assert act(admin,'approve',1).status_code==409
    assert act(admin,'approve',2).status_code==200
    assert edit(alice,2,body='third draft',provider='outlook').json()['revision']==3
    assert send(alice,2).status_code==409 and send(alice,3).status_code==409
    assert act(alice,'submit',3).status_code==200 and act(admin,'approve',3).status_code==200
    assert send(bob,3).status_code==403
    # Forged send payload cannot alter an approved draft.
    assert alice.post('/api/send',json={**content,'provider':'outlook','body':'tampered','request_id':'tampered-1234567890','draft_id':did,'draft_revision':3},headers=H).status_code==409
    result=send(alice,3).json();assert result['status']=='accepted'
    assert send(alice,3).json()['id']==result['id'] and len(calls)==1
    assert b'From: outlook@example.org' in calls[0] and b'third draft' in calls[0]
    d=alice.get(path).json();assert [v['revision'] for v in d['versions']]==[3,2,1]
    assert any(e['actor']=='admin' and e['action']=='draft_approve' for e in d['events'])

def test_review_no_self_approval_and_reassign(clients):
    admin,alice,bob=clients
    d=admin.post('/api/drafts',json={'recipient':'x@example.org','subject':'Hi','body':'Hello'},headers=H).json()['id'];path=f'/api/drafts/{d}/action'
    assert admin.post(path,json={'action':'submit','revision':1},headers=H).status_code==200
    assert admin.post(path,json={'action':'approve','revision':1},headers=H).status_code==403
    mid=a.ingest('gmail','draft-reassign',raw(mid='<reassign@sample.org>',body='draft reassign'))
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    did=alice.post('/api/drafts',json={'message_id':mid,'recipient':'x@example.org','body':'draft'},headers=H).json()['id'];path=f'/api/drafts/{did}/action'
    alice.post(path,json={'action':'submit','revision':1},headers=H)
    bobid=bob.get('/api/me').json()['id'];admin.post(f'/api/messages/{mid}/action',json={'action':'assign','target':bobid},headers=H)
    assert admin.post(path,json={'action':'approve','revision':1},headers=H).status_code==409
    assert bob.post(path,json={'action':'adopt','revision':1},headers=H).status_code==200
    d=bob.get(f'/api/drafts/{did}').json();assert d['owner']==bobid and d['state']=='editing' and d['revision']==2

def test_ai_auto_dedup_and_human_adoption(clients,monkeypatch):
    import workflow as w
    admin,alice,bob=clients;calls=[]
    monkeypatch.setenv('AI_MODE','auto');monkeypatch.setenv('AI_BASE_URL','http://127.0.0.1:11434/v1');monkeypatch.setenv('AI_MODEL','test-model')
    def fake(m):calls.append(m['id']);return {'category':'document','priority':'high','summary':'文件咨询','reply_needed':True,'draft':'Thank you. We will check.'}
    monkeypatch.setattr(w,'generate',fake)
    m=raw(mid='<ai-test@sample.org>',body='AI test unique');mid=a.ingest('outlook','ai1',m);assert a.ingest('gmail','ai2',m)==mid
    assert w.run_one(a) and calls==[mid] and not w.run_one(a)
    assert alice.get(f'/api/messages/{mid}/ai').json()['category']=='document'
    rows=alice.get(f'/api/drafts?message_id={mid}').json();assert len(rows)==1 and rows[0]['origin']=='ai' and rows[0]['owner'] is None and rows[0]['provider']=='gmail'
    did=rows[0]['id'];path=f'/api/drafts/{did}/action'
    assert alice.post(path,json={'action':'adopt','revision':1},headers=H).status_code==409
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    assert alice.post(path,json={'action':'adopt','revision':1},headers=H).status_code==200
    assert alice.post(path,json={'action':'submit','revision':2},headers=H).status_code==200
    assert admin.post(path,json={'action':'approve','revision':2},headers=H).status_code==200
    assert any(x['actor']=='AI' and x['action']=='draft_create' for x in admin.get('/api/audit').json())
    with a.db() as c:assert not c.execute('SELECT 1 FROM outgoing WHERE message_id=?',(mid,)).fetchone()

def test_ai_manual_error_retry_and_existing_draft(clients,monkeypatch):
    import workflow as w
    admin,alice,bob=clients
    mid=a.ingest('gmail','ai-manual',raw(mid='<ai-manual@sample.org>',body='manual AI unique'))
    path=f'/api/messages/{mid}/ai';monkeypatch.setenv('AI_MODE','off');assert admin.post(path,json={},headers=H).status_code==409
    monkeypatch.setenv('AI_MODE','manual');monkeypatch.setenv('AI_BASE_URL','http://127.0.0.1:11434/v1');monkeypatch.setenv('AI_MODEL','test-model')
    assert bob.post(path,json={},headers=H).status_code==403
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    assert alice.post('/api/drafts',json={'message_id':mid,'body':'human draft'},headers=H).status_code==200
    assert alice.post(path,json={},headers=H).json()['state']=='queued'
    monkeypatch.setattr(w,'generate',lambda m:{'draft':'invalid'})
    assert w.run_one(a) and alice.get(path).json()['state']=='error'
    monkeypatch.setattr(w,'generate',lambda m:{'category':'other','priority':'normal','summary':'summary','reply_needed':True,'draft':'new text'})
    assert alice.post(path,json={},headers=H).json()['state']=='queued';assert w.run_one(a)
    rows=alice.get(f'/api/drafts?message_id={mid}').json();assert len(rows)==1 and rows[0]['body']=='human draft'

def test_ai_http_payload_and_validation(monkeypatch):
    import workflow as w
    monkeypatch.setenv('AI_MODE','manual');monkeypatch.setenv('AI_BASE_URL','https://api.openai.com/v1');monkeypatch.setenv('AI_MODEL','test-model');monkeypatch.setenv('AI_API_KEY','test-key')
    class FakeResponse:
        status_code=200
        def json(self):return {'choices':[{'message':{'content':'{"category":"other","priority":"normal","summary":"summary","reply_needed":false,"draft":""}'}}]}
    def post(url,**kw):
        assert url=='https://api.openai.com/v1/chat/completions' and kw['allow_redirects'] is False
        assert kw['headers']['Authorization']=='Bearer test-key' and kw['json']['store'] is False
        import json
        data=json.loads(kw['json']['messages'][1]['content']);assert len(data['body'])==16000 and data['truncated'] and 'attachments' not in data
        assert 'tools' not in kw['json'];return FakeResponse()
    monkeypatch.setattr(w.requests,'post',post)
    assert w.generate({'sender':'x@example.org','subject':'x','body':'x'*17000})['reply_needed'] is False

def test_draft_unknown_and_restart_schema(clients,monkeypatch):
    admin,alice,bob=clients;calls=[]
    class Bad:
        def send(self,raw):calls.append(raw);raise TimeoutError()
    monkeypatch.setattr(a,'client',lambda p:(Bad(),p+'@example.org'))
    did=alice.post('/api/drafts',json={'recipient':'x@example.org','subject':'Unknown','body':'Check status'},headers=H).json()['id'];path=f'/api/drafts/{did}'
    for cli,act in [(alice,'submit'),(admin,'approve')]:assert cli.post(path+'/action',json={'action':act,'revision':1},headers=H).status_code==200
    r=alice.post(path+'/send',json={'revision':1},headers=H).json();assert r['status']=='unknown'
    a.init(recover=True)
    assert alice.get(path).json()['send_status']=='unknown'
    assert alice.post(path+'/send',json={'revision':1},headers=H).json()['id']==r['id'] and len(calls)==1
    assert admin.post(f"/api/outgoing/{r['id']}/resolve",json={'result':'confirmed_not_sent'},headers=H).status_code==200
    assert alice.get(path).json()['send_status']=='failed_confirmed'

def test_old_schema_upgrade(tmp_path,monkeypatch):
    import sqlite3
    dbpath=tmp_path/'inbox.db';c=sqlite3.connect(dbpath)
    c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL,active INTEGER DEFAULT 1)')
    c.execute("INSERT INTO users(name,password,role) VALUES('old-user','old-hash','admin')");c.commit();c.close()
    monkeypatch.setattr(a,'DATA',tmp_path);a.init();a.init()
    with a.db() as c:
        assert c.execute('SELECT name,password FROM users').fetchone()[:]==('old-user','old-hash')
        for t in ('drafts','draft_versions','ai_jobs','workflow_events'):assert c.execute(f'SELECT count(*) FROM {t}').fetchone()[0]==0
