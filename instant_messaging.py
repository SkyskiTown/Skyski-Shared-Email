"""Optional internal MSN bridge integration. Existing Email roles remain unchanged."""
import os
import re
import time
from typing import Literal
import requests
from fastapi import Depends,HTTPException,Request
from pydantic import BaseModel,Field,ConfigDict,StrictBool,StrictInt

Platform=Literal["escargot","crosstalk","telegram"]
class Contact(BaseModel):
    model_config=ConfigDict(extra="forbid")
    platform:Platform
    address:str=Field(min_length=1,max_length=256)

class Send(Contact):
    body:str=Field(min_length=1,max_length=4000)

class History(Contact):
    limit:StrictInt=Field(default=50,ge=1,le=100)

class Grant(Contact):
    user_id:StrictInt=Field(gt=0)
    allowed:StrictBool
    expected_revision:StrictInt=Field(ge=0,le=9007199254740991)

class Empty(BaseModel):
    model_config=ConfigDict(extra="forbid")

def enabled():
    return os.environ.get("BRIDGE_IM_ENABLED","false").lower()=="true"

def configuration(owner=False):
    if not enabled():
        raise HTTPException(404,"未启用即时通信")
    token=os.getenv("BRIDGE_IM_ADMIN_KEY" if owner else "BRIDGE_IM_GATEWAY_KEY","")
    other=os.getenv("BRIDGE_IM_GATEWAY_KEY" if owner else "BRIDGE_IM_ADMIN_KEY","")
    port=os.getenv("BRIDGE_IM_PORT","8765")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",token) or token==other or token==os.getenv("SKYSKI_EMAIL_GATEWAY_KEY") or not re.fullmatch(r"[0-9]{1,5}",port) or not 1<=int(port)<=65535:
        raise HTTPException(503,"即时通信配置不可用")
    return "http://127.0.0.1:"+port,token

def call(path,body,*,owner=False):
    base,token=configuration(owner)
    try:
        with requests.Session() as session:
            session.trust_env=False
            # No proxies, redirects or retry of ambiguous sends.
            with session.post(base+path,json=body,headers={"Authorization":"Bearer "+token},
                              timeout=(3,10),allow_redirects=False,stream=True) as response:
                status=response.status_code
                if status in (400,403,409):
                    raise HTTPException(status,"即时通信请求被拒绝")
                if status not in (200,201,202):
                    raise HTTPException(503,"即时通信服务不可用")
                chunks=[]
                size=0
                for chunk in response.iter_content(16384):
                    size+=len(chunk)
                    if size>8*1024*1024:
                        raise HTTPException(503,"即时通信响应过大")
                    chunks.append(chunk)
                import json
                data=json.loads(b"".join(chunks).decode("utf-8"))
                if not isinstance(data,dict):
                    raise ValueError()
                return data
    except (requests.RequestException,ValueError):
        raise HTTPException(503,"即时通信服务不可用；发送结果未知时请先查询历史记录，勿直接重发") from None

def identity(user):
    # Only the existing authenticated Email session determines this ID.
    return "email:"+str(user["id"])

def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS im_revocations (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        next_attempt REAL NOT NULL DEFAULT 0
    )""")
    # Upgrade safety: older disabled accounts may still hold bridge grants.
    c.execute("INSERT OR IGNORE INTO im_revocations(user_id) SELECT id FROM users WHERE active=0")

def queue_revocation(c,uid):
    c.execute("""INSERT INTO im_revocations(user_id,next_attempt) VALUES (?,0)
        ON CONFLICT(user_id) DO UPDATE SET next_attempt=0""",(uid,))

def reconcile_one(ctx,uid=None):
    """Replay only the idempotent revoke operation, never a send or grant."""
    if not enabled():
        return False
    with ctx.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if uid is None:
            row=c.execute("SELECT user_id FROM im_revocations WHERE next_attempt<=? ORDER BY next_attempt,user_id LIMIT 1",(time.time(),)).fetchone()
        else:
            row=c.execute("SELECT user_id FROM im_revocations WHERE user_id=?",(uid,)).fetchone()
        if row is None:
            return False
        target=row["user_id"]
        try:
            result=call("/v1/admin/revoke-actor",{"actor":"email:"+str(target)},owner=True)
            if any(type(result.get(k)) is not int or result[k]<0 for k in ("revoked","cancelled")):
                raise HTTPException(503,"Invalid revocation response")
        except HTTPException:
            c.execute("UPDATE im_revocations SET next_attempt=? WHERE user_id=?",(time.time()+30,target))
        else:
            c.execute("DELETE FROM im_revocations WHERE user_id=?",(target,))
            ctx.audit(c,None,None,"im_revoke_all","email:"+str(target))
        return True

def revocation_worker(ctx):
    while not ctx.STOP.is_set():
        try:
            reconcile_one(ctx)
        except Exception:
            # Database/transport errors must not kill the recovery worker.
            # The transaction rolls back; pending work is retained.
            pass
        ctx.STOP.wait(5)

def require_current(ctx,c,req,u,owner=False):
    # Recheck session and account under the same write lock as grant/deactivation.
    row=c.execute("""SELECT u.active,u.role FROM users u JOIN sessions s ON s.user_id=u.id
        WHERE u.id=? AND u.active=1 AND s.token=? AND s.expires>?""",
        (u["id"],ctx.digest(req.cookies.get("sid","")),time.time())).fetchone()
    if row is None:
        raise HTTPException(401,"请登录")
    # Match the existing app.user SSO identity check under the transaction,
    # not only the preliminary dependency check made outside the write lock.
    binding=c.execute("SELECT subject FROM sso_sessions WHERE token=?",
        (ctx.digest(req.cookies.get("sid","")),)).fetchone()
    if ctx.MFA_MODE=="sso":
        if binding is None or binding[0]!=req.state.sso_subject or req.state.sso_uid!=u["id"]:
            raise HTTPException(401,"会话身份已变化")
    elif binding is not None:
        raise HTTPException(401,"会话身份已变化")
    if owner and row["role"]!="admin":
        raise HTTPException(403,"需要管理员权限")

def require_reconciled(c,uid):
    if c.execute("SELECT 1 FROM im_revocations WHERE user_id=?",(uid,)).fetchone():
        raise HTTPException(409,"即时通信撤权尚未同步，请稍后重试")

def user_call(ctx,req,u,path,payload):
    # Serialize with deactivation and revocation acknowledgement, including
    # requests authenticated just before an account was disabled.
    with ctx.db() as c:
        c.execute("BEGIN IMMEDIATE")
        require_current(ctx,c,req,u)
        require_reconciled(c,u["id"])
        return call(path,dict(payload,actor=identity(u)))

def install(ctx):
    app=ctx.app
    @app.get("/api/im/status")
    def status(u=Depends(ctx.user)):
        return {"enabled":enabled()}

    @app.get("/api/im/contacts")
    def contacts(req:Request,u=Depends(ctx.user)):
        return user_call(ctx,req,u,"/v1/im/contacts",{})

    @app.post("/api/im/history")
    def history(v:History,req:Request,u=Depends(ctx.user)):
        return user_call(ctx,req,u,"/v1/im/history",v.model_dump())

    @app.post("/api/im/send",status_code=202)
    def send(v:Send,req:Request,u=Depends(ctx.user)):
        if not v.body.strip():
            raise HTTPException(400,"消息不能为空")
        return user_call(ctx,req,u,"/v1/im/send",v.model_dump())

    @app.get("/api/im/admin/contacts")
    def owner_contacts(u=Depends(ctx.admin)):
        snapshot=call("/v1/admin/grant-snapshot",{},owner=True)
        revision=snapshot.get("revision")
        if type(revision) is not int or not 0<=revision<=9007199254740991 or not isinstance(snapshot.get("contacts"),list):
            raise HTTPException(503,"即时通信授权版本不可用")
        return snapshot

    @app.get("/api/im/admin/users")
    def owner_users(u=Depends(ctx.admin)):
        configuration(owner=True)
        with ctx.db() as c:
            return {"users":[dict(r) for r in c.execute("""SELECT u.id,u.name,u.active,
                EXISTS(SELECT 1 FROM im_revocations r WHERE r.user_id=u.id) AS im_revocation_pending
                FROM users u ORDER BY u.name""")]}

    @app.post("/api/im/admin/grant")
    def grant(v:Grant,req:Request,u=Depends(ctx.admin)):
        with ctx.db() as c:
            c.execute("BEGIN IMMEDIATE")
            require_current(ctx,c,req,u,owner=True)
            row=c.execute("SELECT id,active FROM users WHERE id=?",(v.user_id,)).fetchone()
            if row is None or (v.allowed and not row["active"]):
                raise HTTPException(400,"用户不存在或已停用")
            if v.allowed:
                require_reconciled(c,v.user_id)
            payload=v.model_dump(exclude={"user_id"})
            payload["actor"]="email:"+str(v.user_id)
            # The browser's expected_revision is retained in payload.
            # The actor-specific version adds a second fence for the mutation.
            # Do not refresh the page revision or retry a conflicting request.
            version=call("/v1/admin/grant-version",{"actor":payload["actor"]},owner=True).get("version")
            if type(version) is not int or version<0:
                raise HTTPException(503,"即时通信授权版本不可用")
            payload["expected_version"]=version
            result=call("/v1/admin/grant",payload,owner=True)
            # Bridge maintains the grant audit; Email records the owner performing it.
            ctx.audit(c,u,None,"im_grant" if v.allowed else "im_revoke",payload["actor"])
            return result
