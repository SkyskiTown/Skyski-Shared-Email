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
    admin,alice,bob=clients;calls=[]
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
    admin,alice,bob=clients;calls=[]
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
