"""Optional internal MSN bridge integration. Existing Email roles remain unchanged."""
import os
import re
from typing import Literal
import requests
from fastapi import Depends,HTTPException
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

def install(ctx):
    app=ctx.app
    @app.get("/api/im/status")
    def status(u=Depends(ctx.user)):
        return {"enabled":enabled()}

    @app.get("/api/im/contacts")
    def contacts(u=Depends(ctx.user)):
        return call("/v1/im/contacts",{"actor":identity(u)})

    @app.post("/api/im/history")
    def history(v:History,u=Depends(ctx.user)):
        return call("/v1/im/history",dict(v.model_dump(),actor=identity(u)))

    @app.post("/api/im/send",status_code=202)
    def send(v:Send,u=Depends(ctx.user)):
        if not v.body.strip():
            raise HTTPException(400,"消息不能为空")
        return call("/v1/im/send",dict(v.model_dump(),actor=identity(u)))

    @app.get("/api/im/admin/contacts")
    def owner_contacts(u=Depends(ctx.admin)):
        return call("/v1/admin/contacts",{},owner=True)

    @app.get("/api/im/admin/users")
    def owner_users(u=Depends(ctx.admin)):
        configuration(owner=True)
        with ctx.db() as c:
            return {"users":[dict(r) for r in c.execute("SELECT id,name,active FROM users ORDER BY name")]}

    @app.post("/api/im/admin/grant")
    def grant(v:Grant,u=Depends(ctx.admin)):
        with ctx.db() as c:
            row=c.execute("SELECT id,active FROM users WHERE id=?",(v.user_id,)).fetchone()
        if row is None or (v.allowed and not row["active"]):
            raise HTTPException(400,"用户不存在或已停用")
        payload=v.model_dump(exclude={"user_id"})
        payload["actor"]="email:"+str(v.user_id)
        result=call("/v1/admin/grant",payload,owner=True)
        # Bridge maintains the grant audit; Email records the owner performing it.
        with ctx.db() as c:
            ctx.audit(c,u,None,"im_grant" if v.allowed else "im_revoke",payload["actor"])
        return result
