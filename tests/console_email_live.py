"""Real Console + real Shared Email + Nginx TLS + Chromium; isolated data, no live mail.
The Console snapshot is pinned and verified byte-for-byte before use.
"""
import base64,hashlib,json,os,secrets,shutil,socket,subprocess,sys,tempfile,threading,time
from pathlib import Path
import httpx,uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import sync_playwright,expect,Error

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'tests/fixtures/console'
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(FIXTURE))
from console import Store,create_app
from deploy.render_nginx import render
C='https://console.skyski.test'; E='https://email.skyski.test'
PW='console-integration-password-12345'

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def start(app,p):
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=p,log_level='error',access_log=False))
    t=threading.Thread(target=server.run,daemon=True);t.start()
    for _ in range(200):
        if server.started:return server,t
        if not t.is_alive():break
        time.sleep(.05)
    raise RuntimeError('Actual application server failed to start')

def denied(page,url):
    # Chromium commits its internal error document asynchronously. Use a disposable
    # tab in the SAME browser context, preserving cookies and service workers.
    probe=page.context.new_page()
    try:
        try:probe.goto(url,timeout=15000)
        except Error as e:assert 'net::ERR_' in str(e),str(e)
        else:raise AssertionError('Expected browser network error for '+url)
    finally:probe.close()

def login(page,name,code):
    expect(page.locator('#login')).to_be_visible()
    page.locator('#username').fill(name);page.locator('#password').fill(PW)
    page.get_by_role('button',name='继续',exact=True).click()
    expect(page.locator('#factor-form')).to_be_visible()
    denied(page,E)
    page.locator('#code').fill(code)
    page.get_by_role('button',name='验证并登录',exact=True).click()
    expect(page.locator('#dashboard')).to_be_visible(timeout=20000)

def console_action(page,uid,action):
    status=page.evaluate("""async ({uid,action,password})=> (await fetch('/api/admin/users/'+uid+'/action',{method:'POST',headers:{'Content-Type':'application/json','X-Skyski-Request':'1'},body:JSON.stringify({action,owner_password:password})})).status""",{'uid':uid,'action':action,'password':PW})
    assert status==200,(action,status)

def mail_status(page,path,body=None,headers=None):
    return page.evaluate("""async ({path,body,headers})=>{const r=await fetch(path,{method:body===null?'GET':'POST',headers:{'Content-Type':'application/json','X-Inbox-Request':'1',...headers},body:body===null?undefined:JSON.stringify(body)});return {status:r.status,data:await r.json().catch(()=>null)}}""",{'path':path,'body':body,'headers':headers or {}})

def check_workspace(page,uid,role):
    expect(page.locator('#workspace')).to_be_visible(timeout=15000)
    expect(page.locator('#compose')).to_be_visible()
    for id in ('login','loginform','verifyform','forced-password'):expect(page.locator('#'+id)).to_be_hidden()
    me=mail_status(page,'/api/me')
    assert me['status']==200 and me['data']['id']==uid and me['data']['role']==role and me['data']['mfa_mode']=='sso',me
    return me

def main():
    os.environ['SKYSKI_STRICT_DIRECT_ACCESS']='1'
    source=json.loads((FIXTURE/'source.json').read_text())
    for name,expected in source['git_blobs'].items():
        data=(FIXTURE/name).read_bytes()
        assert hashlib.sha1(('blob '+str(len(data))+'\0').encode()+data).hexdigest()==expected,name
    print('Verified exact Console snapshot:',source['commit'],flush=True)
    out=Path(sys.argv[1]);out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='skyski-joint-') as temp:
        d=Path(temp);d.chmod(0o755)
        key=secrets.token_urlsafe(32);proof=secrets.token_urlsafe(32)
        store=Store(d/'console','skyski.test',key)
        _,owner_codes=store.provision('owner01',PW,'admin')
        _,member_codes=store.provision('user01',PW)
        _,unbound_codes=store.provision('user02',PW)
        with store.db() as c:
            c.execute("INSERT INTO services VALUES('email.skyski.test','协作邮件中心','真实联合测试',1,0)")
            c.execute("INSERT INTO grants SELECT id,'email.skyski.test' FROM users WHERE role='member'")
            users={r['name']:dict(r) for r in c.execute('SELECT u.id,u.name,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id')}
        # Mail accounts deliberately have different names and passwords; no password forwarding.
        os.environ.update(DATA_DIR=str(d/'email'),PUBLIC_URL=E,INBOX_MFA_MODE='sso',
            SKYSKI_EMAIL_GATEWAY_KEY=proof,SKYSKI_SSO_BINDINGS=json.dumps({users['owner01']['subject']:1,users['user01']['subject']:2}),
            AI_MODE='off',WEB_PUSH_ENABLED='true',WEB_PUSH_CONTACT='mailto:ci@example.invalid',
            GMAIL_CLIENT_ID='ci-gmail-id',GMAIL_CLIENT_SECRET='ci-gmail-secret',OUTLOOK_CLIENT_ID='ci-outlook-id',OUTLOOK_CLIENT_SECRET='ci-outlook-secret')
        import app as mail
        import web_push
        web_push.worker=lambda app:None # No external push transport in CI.
        mail.init()
        with mail.db() as c:
            mail.add_user(c,'邮件管理员',secrets.token_urlsafe(32),'admin')
            mail.add_user(c,'邮件处理员',secrets.token_urlsafe(32),'agent')
            assert [(r['id'],r['role']) for r in c.execute('SELECT id,role FROM users ORDER BY id')]==[(1,'admin'),(2,'agent')]
        cp,mp,np=port(),port(),port()
        servers=[];proc=None
        try:
            servers.append(start(create_app(store),cp));servers.append(start(mail.app,mp))
            subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-addext','subjectAltName=DNS:console.skyski.test,DNS:email.skyski.test','-keyout',str(d/'tls.key'),'-out',str(d/'tls.crt')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            cert=x509.load_pem_x509_certificate((d/'tls.crt').read_bytes())
            spki=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
            config=render('skyski.test',key,str(d/'tls.crt'),str(d/'tls.key'),{'email.skyski.test':f'127.0.0.1:{mp}'},cp,listen=f'127.0.0.1:{np} ssl',email_gateway_key=proof,strict_direct_access=True)
            conf=d/'nginx.conf'
            conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {config} }}',encoding='utf-8')
            subprocess.run(['nginx','-t','-c',str(conf),'-p',str(d)],check=True)
            proc=subprocess.Popen(['nginx','-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            time.sleep(.3);assert proc.poll() is None
            direct=f'http://127.0.0.1:{mp}'
            with httpx.Client(trust_env=False) as client:
                assert client.get(direct+'/').status_code==403
                assert client.post(direct+'/api/sso',headers={'X-Skyski-Subject':users['owner01']['subject'],'X-Inbox-Request':'1'},json={}).status_code==403
            with sync_playwright() as p:
                args=['--no-sandbox','--no-proxy-server',f'--host-resolver-rules=MAP *.skyski.test 127.0.0.1:{np}',f'--ignore-certificate-errors-spki-list={spki}']
                browser=p.chromium.launch(args=args)
                ctx=browser.new_context(viewport={'width':1440,'height':900})
                page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                denied(page,E);page.goto(C)
                expect(page.locator('#login')).to_be_visible();page.screenshot(path=str(out/'01-console-login.png'))
                login(page,'user01',member_codes[0]);page.goto(E)
                check_workspace(page,2,'agent')
                assert mail_status(page,'/api/login',{'name':'邮件管理员','password':PW})['status']==403
                assert mail_status(page,'/api/admin/users')['status']==403
                for provider in ('gmail','outlook'):
                    assert mail_status(page,'/oauth/'+provider+'/start')['status']==403
                    assert mail_status(page,'/oauth/'+provider+'/callback?state=forged&code=forged')['status']==403
                assert all('token' not in str(value) and 'ci-gmail-secret' not in str(value) and 'ci-outlook-secret' not in str(value) for value in mail_status(page,'/api/accounts')['data'].values())
                assert mail_status(page,'/api/me',headers={'X-Skyski-Subject':users['owner01']['subject'],'X-Skyski-Email-Gateway':'forged'})['data']['id']==2
                page.screenshot(path=str(out/'02-mail-member-sso.png'))
                manifest=mail_status(page,'/manifest.webmanifest')
                assert manifest['status']==200 and manifest['data']['display']=='standalone' and len(manifest['data']['icons'])==3
                page.wait_for_function("()=>!!navigator.serviceWorker.controller",timeout=15000)
                assert mail_status(page,'/api/push/config')['data']['enabled'] is True
                page.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=true}')
                expect(page.locator('#background-push-settings')).to_be_visible()
                expect(page.locator('#browser-notification-settings')).to_be_visible()
                expect(page.locator('#login-install-app, #install-app')).to_have_count(0)
                assert page.evaluate("()=>window.dispatchEvent(new Event('beforeinstallprompt',{cancelable:true}))")
                expect(page.locator('link[rel=manifest]')).to_have_attribute('href','/manifest.webmanifest')
                page.screenshot(path=str(out/'03-mail-pwa-settings.png'))
                # Managed PWA must not hide connection denial behind an offline shell.
                ctx.set_offline(True)
                denied(page,E)
                ctx.set_offline(False);page.goto(E);check_workspace(page,2,'agent')
                # Independent administrator session controls the ordinary user.
                owner=browser.new_context(viewport={'width':1440,'height':900})
                op=owner.new_page();op.goto(C);login(op,'owner01',owner_codes[0])
                expect(op.locator('#admin')).to_be_visible()
                op.goto(E);check_workspace(op,1,'admin')
                op.screenshot(path=str(out/'05-mail-owner-sso.png'))
                assert mail_status(op,'/api/users',{'name':'new-user','password':PW,'role':'agent'})['status']==403
                # Manual redirect mode ensures no request to a real OAuth provider.
                for provider in ('gmail','outlook'):
                    assert op.evaluate("async p=>(await fetch('/oauth/'+p+'/start',{redirect:'manual'})).type",provider)=='opaqueredirect'
                with mail.db() as c:assert c.execute('SELECT count(*) FROM oauth WHERE user_id=1 AND session_id IS NOT NULL').fetchone()[0]==2
                op.goto(C);expect(op.locator('#admin')).to_be_visible()
                console_action(op,users['user01']['id'],'disable')
                denied(page,E)
                console_action(op,users['user01']['id'],'enable')
                page.goto(C);login(page,'user01',member_codes[1]);page.goto(E);check_workspace(page,2,'agent')
                # Retain the old mailbox session cookie and switch the central identity.
                page.goto(C);page.locator('#logout').click();expect(page.locator('#login')).to_be_visible()
                denied(page,E);page.goto(C)
                login(page,'owner01',owner_codes[1]);page.goto(E);check_workspace(page,1,'admin')
                page.goto(C);page.locator('#logout').click();expect(page.locator('#login')).to_be_visible()
                denied(page,E);page.goto(C);login(page,'user02',unbound_codes[0]);page.goto(E)
                expect(page.locator('body')).to_contain_text('Console account is not bound')
                page.screenshot(path=str(out/'06-unbound-account-denied.png'))
                console_action(op,users['user01']['id'],'delete')
                with store.db() as c:assert c.execute('SELECT active FROM users WHERE id=?',(users['user01']['id'],)).fetchone()[0]==0
                with mail.db() as c:assert c.execute('SELECT count(*) FROM users').fetchone()[0]==2
                assert not errors,errors
                ctx.close();owner.close();browser.close()
            print('PASS: actual Console and Shared Email over HTTPS/Nginx, browser SSO, explicit mapping, forged headers, local login denied, account switch, disable/enable/delete, logout, PWA native installation event, no custom installation buttons, worker and native network errors; remote mail/push excluded',flush=True)
        finally:
            if proc is not None:proc.terminate();proc.wait(timeout=10)
            mail.STOP.set()
            for server,t in servers:server.should_exit=True;t.join(timeout=8)
if __name__=='__main__':main()
