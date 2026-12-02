"""Exercise real OAuth routes, token storage and paginated provider sync via a fake HTTP transport.
No actual Google or Microsoft credentials or network calls are used."""
import base64, json, os, sys, tempfile, threading, time
from pathlib import Path
from email.message import EmailMessage
from email.utils import formatdate
from urllib.parse import urlsplit, parse_qs
from unittest.mock import patch
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
H={'X-Inbox-Request':'1'}
def raw(subject,mid):
    m=EmailMessage()
    m['From']='sender@example.org';m['To']='team@example.org'
    m['Subject']=subject;m['Date']=formatdate(1796091960);m['Message-ID']=mid
    m.set_content(subject)
    return m.as_bytes()

class Response:
    def __init__(self,body=None,content=b'',status=200):
        self.body=body;self.content=content;self.status_code=status;self.ok=200<=status<300
    def json(self):return self.body

with tempfile.TemporaryDirectory() as data:
    os.environ.update(DATA_DIR=data,AI_MODE='off',PUBLIC_URL='http://localhost:8080',
        GMAIL_CLIENT_ID='fake-gmail-id',GMAIL_CLIENT_SECRET='fake-gmail-secret',
        OUTLOOK_CLIENT_ID='fake-outlook-id',OUTLOOK_CLIENT_SECRET='fake-outlook-secret')
    import app as a
    import mailcore as m
    a.init()
    with a.db() as c:
        a.add_user(c,'admin','test-password-12345','admin')
        a.add_user(c,'agent','test-password-12345','agent')
    calls=[];events={p:threading.Event() for p in m.PROVIDERS}
    real_sync=a.sync
    def tracked(p):
        try:real_sync(p)
        finally:events[p].set()
    def post(url,*,data,**kw):
        p=next(k for k,v in m.PROVIDERS.items() if url==v['token'])
        calls.append((p,'token',data['grant_type']))
        if data['grant_type']=='authorization_code':
            assert data['code']=='synthetic-code'
            assert data['redirect_uri']==a.PUBLIC+'/oauth/'+p+'/callback'
            assert data['client_id']=='fake-'+p+'-id'
            return Response({'access_token':p+'-access','refresh_token':p+'-refresh','expires_in':3600})
        assert data['grant_type']=='refresh_token'
        assert data['refresh_token']==p+'-refresh'
        return Response({'access_token':p+'-renewed','refresh_token':p+'-rotated','expires_in':3600})
    def get(url,**kw):
        assert url==m.PROVIDERS['outlook']['base']
        assert kw['headers']['Authorization']=='Bearer outlook-access'
        return Response({'mail':'outlook@example.org'})
    messages={'shared':raw('Shared fixture','<shared@example.org>'),
              'gmail':raw('Gmail fixture','<gmail@example.org>'),
              'outlook':raw('Outlook fixture','<outlook@example.org>')}
    def request(method,url,**kw):
        assert method=='GET'
        p=next(k for k,v in m.PROVIDERS.items() if url.startswith(v['base']+'/'))
        path=url[len(m.PROVIDERS[p]['base']):]
        assert kw['allow_redirects'] is False
        assert kw['headers']['Authorization'].startswith('Bearer '+p+'-')
        calls.append((p,'http',path))
        if p=='gmail':
            if path=='/profile':return Response({'emailAddress':'gmail@example.org'})
            if path=='/messages':
                params=kw['params'];assert params['labelIds']=='INBOX'
                if 'pageToken' not in params:return Response({'messages':[{'id':'gshared'}],'nextPageToken':'second'})
                assert params['pageToken']=='second'
                return Response({'messages':[{'id':'gonly'}]})
            key={'/messages/gshared':'shared','/messages/gonly':'gmail'}[path]
            assert kw['params']=={'format':'raw'}
            return Response({'raw':base64.urlsafe_b64encode(messages[key]).decode().rstrip('=')})
        assert kw['headers']['Prefer']=='IdType="ImmutableId"'
        if path=='/mailFolders/inbox/messages':
            assert '$filter' in kw['params']
            return Response({'value':[{'id':'oshared'}],'@odata.nextLink':m.PROVIDERS[p]['base']+'/mailFolders/inbox/messages?$skip=1'})
        if path=='/mailFolders/inbox/messages?$skip=1':
            assert kw['params'] is None
            return Response({'value':[{'id':'oonly'}]})
        key={'/messages/oshared/$value':'shared','/messages/oonly/$value':'outlook'}[path]
        return Response(content=messages[key])
    def wait(p):
        assert events[p].wait(10),p
        assert a.STATUS[p]['state']=='ok',a.STATUS[p]
    with patch.object(a,'sync',tracked),patch.object(m.requests,'post',post),patch.object(m.requests,'get',get),patch.object(m.requests,'request',request):
        admin=TestClient(a.app);agent=TestClient(a.app)
        for client,name in [(admin,'admin'),(agent,'agent')]:
            assert client.post('/api/login',json={'name':name,'password':'test-password-12345'},headers=H).status_code==200
        for p in m.PROVIDERS:
            assert agent.get('/oauth/'+p+'/start',follow_redirects=False).status_code==403
            start=admin.get('/oauth/'+p+'/start',follow_redirects=False)
            assert start.status_code==307
            params=parse_qs(urlsplit(start.headers['location']).query)
            assert params['redirect_uri']==[a.PUBLIC+'/oauth/'+p+'/callback']
            state=params['state'][0]
            assert admin.get('/oauth/'+p+'/callback',params={'state':'wrong','code':'synthetic-code'},follow_redirects=False).status_code==400
            assert admin.get('/oauth/'+p+'/callback',params={'state':state,'code':'synthetic-code'},follow_redirects=False).status_code==307
            wait(p)
            assert admin.get('/oauth/'+p+'/callback',params={'state':state,'code':'synthetic-code'},follow_redirects=False).status_code==400
            assert a.STATUS[p]['new']==2
            with a.db() as c:
                row=c.execute('SELECT * FROM accounts WHERE provider=?',(p,)).fetchone()
                assert (p+'-access').encode() not in row['token']
                token=json.loads(a.FERNET.decrypt(row['token']))
                assert token['refresh_token']==p+'-refresh'
            assert admin.get('/api/accounts').json()[p]['address']==p+'@example.org'
        rows=admin.get('/api/messages?status=all').json()
        assert len(rows)==3 and next(x for x in rows if x['subject']=='Shared fixture')['copies']==2
        n=len([x for x in calls if x[2] in ('/messages/gshared','/messages/gonly','/messages/oshared/$value','/messages/oonly/$value')])
        for p in m.PROVIDERS:
            client,_=a.client(p)
            a.save_token(p,{**client.token,'expires_at':0})
            real_sync(p)
            assert a.STATUS[p]['state']=='ok' and a.STATUS[p]['new']==0
            client,_=a.client(p)
            assert client.token['refresh_token']==p+'-rotated'
        assert len([x for x in calls if x[2] in ('/messages/gshared','/messages/gonly','/messages/oshared/$value','/messages/oonly/$value')])==n
        assert len(admin.get('/api/messages?status=all').json())==3
        assert agent.post('/api/logout',json={},headers=H).status_code==200
        assert agent.get('/api/me').status_code==401
        print('PASS: simulated OAuth, admin-only authorization, state rejection/replay, encrypted credentials, refresh rotation, actual client pagination, sync deduplication and session logout')
