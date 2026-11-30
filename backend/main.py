import os
import sqlite3
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from .db import initialize, database
from .security import authenticate, create_session, verify_password, hash_password, token_hash, clean_html

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield

app = FastAPI(title="UniBoard API", version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS","http://localhost:5173,http://127.0.0.1:5173").split(","), allow_methods=["GET","POST","PATCH","DELETE"], allow_headers=["Authorization","Content-Type"])
bearer = HTTPBearer(auto_error=False)
DUMMY_HASH = hash_password("not-a-real-password")

def context(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate":"Bearer"})
    with database() as db:
        yield db, authenticate(db, credentials.credentials)

def get(db, table, key):
    # Table names are internal constants only.
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row

def member(db, user, community_id):
    return db.execute("SELECT role FROM memberships WHERE user_id=? AND community_id=?", (user["id"],community_id)).fetchone()

def admin(db, user, community_id):
    m = member(db,user,community_id)
    return user["role"]=="club_admin" and m is not None and m["role"]=="admin"

def require_admin(db,user,community_id):
    if not admin(db,user,community_id):
        raise HTTPException(403,"Community administrator required")

def require_moderator(user):
    if user["role"]!="moderator":
        raise HTTPException(403,"Moderator required")

def visible(db,user,post):
    if post["status"] in ("removed","deleted"):
        return False
    if post["community_id"] is not None and not member(db,user,post["community_id"]):
        return False
    return post["status"]=="published" or post["author_id"]==user["id"] or (post["kind"]=="announcement" and admin(db,user,post["community_id"]))

def read_post(db,user,post_id):
    p=get(db,"posts",post_id)
    if not visible(db,user,p):
        raise HTTPException(404,"Post not found")
    return p

def output_post(db,p):
    d=dict(p)
    d["author_name"]=get(db,"users",p["author_id"])["display_name"]
    d["comments_enabled"]=bool(d["comments_enabled"])
    return d

def rows(cursor):
    return [dict(row) for row in cursor.fetchall()]

class Login(BaseModel):
    university_id: str = Field(min_length=1,max_length=128)
    password: str = Field(min_length=1,max_length=256)

class CommunityInput(BaseModel):
    name: str = Field(min_length=1,max_length=120)
    description: str = Field(default="",max_length=2000)

class MembershipInput(BaseModel):
    user_id: int | None = None
    role: Literal["member","admin"] = "member"

class PostInput(BaseModel):
    content: str = Field(min_length=1,max_length=20000)
    audience_type: Literal["UNIVERSITY","COMMUNITY"]="UNIVERSITY"
    community_id: int | None = None
    status: Literal["draft","published"]="published"

class AnnouncementInput(BaseModel):
    community_id: int
    content: str = Field(min_length=1,max_length=20000)

class EditInput(BaseModel):
    content: str = Field(min_length=1,max_length=20000)
    version: int | None = Field(default=None,ge=0)

class CommentInput(BaseModel):
    content: str = Field(min_length=1,max_length=5000)

class CommentsSetting(BaseModel):
    enabled: bool

class ReportInput(BaseModel):
    target_type: Literal["post","comment"]="post"
    target_id: int
    reason: Literal["spam","harassment","hate","inappropriate","privacy","other"]

class DecisionInput(BaseModel):
    decision: Literal["dismiss","remove"]
    reason: str = Field(min_length=1,max_length=2000)

class AppealInput(BaseModel):
    reason: str = Field(min_length=1,max_length=2000)

class AppealDecision(BaseModel):
    decision: Literal["uphold","restore"]
    reason: str = Field(min_length=1,max_length=2000)

@app.get("/health")
def health():
    return {"status":"ok"}

@app.post("/auth/login")
def login(data:Login):
    with database() as db:
        u=db.execute("SELECT * FROM users WHERE university_id=?",(data.university_id,)).fetchone()
        valid=verify_password(data.password,u["password_hash"] if u else DUMMY_HASH)
        if not u or not valid:
            raise HTTPException(401,"Invalid credentials",headers={"WWW-Authenticate":"Bearer"})
        return {"access_token":create_session(db,u["id"]),"token_type":"bearer",
                "user":{k:u[k] for k in ("id","university_id","display_name","role")}}

@app.get("/auth/me")
def me(ctx=Depends(context)):
    return dict(ctx[1])

@app.post("/auth/logout")
def logout(credentials:HTTPAuthorizationCredentials=Depends(bearer),ctx=Depends(context)):
    db,_=ctx
    db.execute("DELETE FROM sessions WHERE token_hash=?",(token_hash(credentials.credentials),))
    return {"status":"logged_out"}

@app.get("/communities")
def communities(ctx=Depends(context)):
    db,u=ctx
    return rows(db.execute("""SELECT c.*,m.role AS membership_role FROM communities c
        LEFT JOIN memberships m ON m.community_id=c.id AND m.user_id=? ORDER BY c.id""",(u["id"],)))

@app.post("/communities",status_code=201)
def create_community(data:CommunityInput,ctx=Depends(context)):
    db,u=ctx
    if u["role"]!="club_admin":
        raise HTTPException(403,"Club administrator required")
    try:
        cid=db.execute("INSERT INTO communities(name,description,created_by) VALUES(?,?,?)",(data.name.strip(),data.description,u["id"])).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409,"Community name already exists")
    db.execute("INSERT INTO memberships(user_id,community_id,role) VALUES(?,?,'admin')",(u["id"],cid))
    return dict(get(db,"communities",cid))

@app.patch("/communities/{community_id}")
def edit_community(community_id:int,data:CommunityInput,ctx=Depends(context)):
    db,u=ctx
    get(db,"communities",community_id)
    require_admin(db,u,community_id)
    try:
        db.execute("UPDATE communities SET name=?,description=? WHERE id=?",(data.name.strip(),data.description,community_id))
    except sqlite3.IntegrityError:
        raise HTTPException(409,"Community name already exists")
    return dict(get(db,"communities",community_id))

@app.get("/communities/{community_id}/members")
def members(community_id:int,ctx=Depends(context)):
    db,u=ctx
    require_admin(db,u,community_id)
    return rows(db.execute("""SELECT u.id,u.display_name,m.role FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.community_id=?""",(community_id,)))

@app.post("/communities/{community_id}/members",status_code=201)
def join(community_id:int,data:MembershipInput=MembershipInput(),ctx=Depends(context)):
    db,u=ctx
    get(db,"communities",community_id)
    uid=data.user_id if data.user_id is not None else u["id"]
    if uid!=u["id"] or data.role=="admin":
        require_admin(db,u,community_id)
    target=get(db,"users",uid)
    if data.role=="admin" and target["role"]!="club_admin":
        raise HTTPException(422,"Only club administrators can administer communities")
    db.execute("INSERT OR IGNORE INTO memberships(user_id,community_id,role) VALUES(?,?,?)",(uid,community_id,data.role))
    if data.role=="admin":
        db.execute("UPDATE memberships SET role='admin' WHERE user_id=? AND community_id=?",(uid,community_id))
    return dict(db.execute("SELECT * FROM memberships WHERE user_id=? AND community_id=?",(uid,community_id)).fetchone())

def leave_member(db,uid,cid):
    m=db.execute("SELECT role FROM memberships WHERE user_id=? AND community_id=?",(uid,cid)).fetchone()
    if not m:
        raise HTTPException(404,"Membership not found")
    if m["role"]=="admin" and db.execute("SELECT COUNT(*) FROM memberships WHERE community_id=? AND role='admin'",(cid,)).fetchone()[0]<=1:
        raise HTTPException(409,"Cannot remove the last administrator")
    db.execute("DELETE FROM memberships WHERE user_id=? AND community_id=?",(uid,cid))
    return {"status":"left"}

@app.delete("/communities/{community_id}/members/me")
def leave(community_id:int,ctx=Depends(context)):
    return leave_member(ctx[0],ctx[1]["id"],community_id)

@app.delete("/communities/{community_id}/members/{user_id}")
def remove_member(community_id:int,user_id:int,ctx=Depends(context)):
    db,u=ctx
    require_admin(db,u,community_id)
    return leave_member(db,user_id,community_id)

@app.get("/posts")
def posts(ctx=Depends(context)):
    db,u=ctx
    return [output_post(db,p) for p in db.execute("SELECT * FROM posts ORDER BY id DESC") if visible(db,u,p)]

@app.post("/posts",status_code=201)
def create_post(data:PostInput,ctx=Depends(context)):
    db,u=ctx
    if (data.audience_type=="COMMUNITY")!=(data.community_id is not None):
        raise HTTPException(422,"Audience and community must match")
    if data.community_id is not None and not member(db,u,data.community_id):
        raise HTTPException(403,"Community membership required")
    pid=db.execute("INSERT INTO posts(author_id,community_id,audience_type,content,status,kind) VALUES(?,?,?,?,?,'post')",(u["id"],data.community_id,data.audience_type,clean_html(data.content),data.status)).lastrowid
    return output_post(db,get(db,"posts",pid))

@app.get("/posts/{post_id}")
def post(post_id:int,ctx=Depends(context)):
    return output_post(ctx[0],read_post(*ctx,post_id))

def editable(db,u,p):
    if p["status"]!="draft":
        raise HTTPException(409,"Only drafts may be edited or deleted")
    if p["kind"]=="announcement":
        require_admin(db,u,p["community_id"])
    elif p["author_id"]!=u["id"]:
        raise HTTPException(403,"Author required")

@app.patch("/posts/{post_id}")
def edit_post(post_id:int,data:EditInput,ctx=Depends(context)):
    db,u=ctx
    p=read_post(db,u,post_id)
    editable(db,u,p)
    if p["kind"]=="announcement" and data.version!=p["version"]:
        raise HTTPException(409,{"message":"Version conflict","current":output_post(db,p)})
    db.execute("UPDATE posts SET content=?,version=version+1,updated_at=CURRENT_TIMESTAMP WHERE id=?",(clean_html(data.content),post_id))
    return output_post(db,get(db,"posts",post_id))

@app.delete("/posts/{post_id}")
def delete_post(post_id:int,ctx=Depends(context)):
    db,u=ctx
    p=read_post(db,u,post_id)
    editable(db,u,p)
    db.execute("UPDATE posts SET status='deleted',updated_at=CURRENT_TIMESTAMP WHERE id=?",(post_id,))
    return {"status":"deleted"}

@app.post("/posts/{post_id}/publish")
def publish_post(post_id:int,ctx=Depends(context)):
    db,u=ctx
    p=read_post(db,u,post_id)
    editable(db,u,p)
    db.execute("UPDATE posts SET status='published',updated_at=CURRENT_TIMESTAMP WHERE id=?",(post_id,))
    return output_post(db,get(db,"posts",post_id))

@app.get("/announcements")
def announcements(ctx=Depends(context)):
    db,u=ctx
    return [output_post(db,p) for p in db.execute("SELECT * FROM posts WHERE kind='announcement' ORDER BY id DESC") if visible(db,u,p)]

@app.post("/announcements",status_code=201)
def create_announcement(data:AnnouncementInput,ctx=Depends(context)):
    db,u=ctx
    require_admin(db,u,data.community_id)
    pid=db.execute("INSERT INTO posts(author_id,community_id,audience_type,content,status,kind) VALUES(?,?,'COMMUNITY',?,'draft','announcement')",(u["id"],data.community_id,clean_html(data.content))).lastrowid
    return output_post(db,get(db,"posts",pid))

def read_announcement(db,u,draft_id):
    p=read_post(db,u,draft_id)
    if p["kind"]!="announcement":
        raise HTTPException(404,"Announcement not found")
    return p

@app.get("/announcements/{draft_id}")
def announcement(draft_id:int,ctx=Depends(context)):
    return output_post(ctx[0],read_announcement(*ctx,draft_id))

@app.patch("/announcements/{draft_id}")
def edit_announcement(draft_id:int,data:EditInput,ctx=Depends(context)):
    read_announcement(*ctx,draft_id)
    return edit_post(draft_id,data,ctx)

@app.post("/announcements/{draft_id}/publish")
def publish_announcement(draft_id:int,ctx=Depends(context)):
    read_announcement(*ctx,draft_id)
    return publish_post(draft_id,ctx)

@app.patch("/announcements/{draft_id}/comments")
def set_comments(draft_id:int,data:CommentsSetting,ctx=Depends(context)):
    db,u=ctx
    p=read_announcement(db,u,draft_id)
    require_admin(db,u,p["community_id"])
    db.execute("UPDATE posts SET comments_enabled=? WHERE id=?",(int(data.enabled),draft_id))
    return output_post(db,get(db,"posts",draft_id))

@app.get("/posts/{post_id}/comments")
def comments(post_id:int,ctx=Depends(context)):
    db,u=ctx
    read_post(db,u,post_id)
    return rows(db.execute("SELECT * FROM comments WHERE post_id=? AND status='published' ORDER BY id",(post_id,)))

@app.post("/posts/{post_id}/comments",status_code=201)
def add_comment(post_id:int,data:CommentInput,ctx=Depends(context)):
    db,u=ctx
    p=read_post(db,u,post_id)
    if p["status"]!="published" or not p["comments_enabled"]:
        raise HTTPException(403,"Comments unavailable")
    cid=db.execute("INSERT INTO comments(post_id,author_id,content) VALUES(?,?,?)",(post_id,u["id"],clean_html(data.content))).lastrowid
    return dict(get(db,"comments",cid))

@app.delete("/comments/{comment_id}")
def delete_comment(comment_id:int,ctx=Depends(context)):
    db,u=ctx
    c=get(db,"comments",comment_id)
    read_post(db,u,c["post_id"])
    if c["author_id"]!=u["id"]:
        raise HTTPException(403,"Author required")
    if c["status"]!="published":
        raise HTTPException(409,"Comment unavailable")
    db.execute("UPDATE comments SET status='deleted' WHERE id=?",(comment_id,))
    return {"status":"deleted"}

def target(db,r):
    return get(db,"posts" if r["target_type"]=="post" else "comments",r["target_id"])

@app.post("/reports",status_code=201)
def report(data:ReportInput,ctx=Depends(context)):
    db,u=ctx
    if data.target_type=="post":
        t=read_post(db,u,data.target_id)
    else:
        t=get(db,"comments",data.target_id)
        read_post(db,u,t["post_id"])
    if t["status"]!="published":
        raise HTTPException(409,"Only published content can be reported")
    if db.execute("SELECT 1 FROM reports WHERE reporter_id=? AND target_type=? AND target_id=? AND status='open'",(u["id"],data.target_type,data.target_id)).fetchone():
        raise HTTPException(409,"Already reported")
    rid=db.execute("INSERT INTO reports(reporter_id,target_type,target_id,reason) VALUES(?,?,?,?)",(u["id"],data.target_type,data.target_id,data.reason)).lastrowid
    return dict(get(db,"reports",rid))

@app.get("/moderation/reports")
def moderation_queue(ctx=Depends(context)):
    db,u=ctx
    require_moderator(u)
    return [{**dict(r),"target":dict(target(db,r))} for r in db.execute("SELECT * FROM reports WHERE status='open' ORDER BY id")]

@app.patch("/moderation/reports/{report_id}")
def decide(report_id:int,data:DecisionInput,ctx=Depends(context)):
    db,u=ctx
    require_moderator(u)
    r=get(db,"reports",report_id)
    if r["status"]!="open":
        raise HTTPException(409,"Report already resolved")
    t=target(db,r)
    if data.decision=="remove" and t["status"]=="published":
        table="posts" if r["target_type"]=="post" else "comments"
        db.execute(f"UPDATE {table} SET status='removed' WHERE id=?",(r["target_id"],))
    did=db.execute("INSERT INTO moderation_decisions(report_id,moderator_id,decision,reason) VALUES(?,?,?,?)",(report_id,u["id"],data.decision,data.reason)).lastrowid
    db.execute("UPDATE reports SET status='resolved' WHERE id=?",(report_id,))
    return dict(get(db,"moderation_decisions",did))

@app.get("/moderation/outcomes")
def outcomes(ctx=Depends(context)):
    db,u=ctx
    result=[]
    for r in db.execute("SELECT * FROM reports WHERE status='resolved'"):
        if target(db,r)["author_id"]==u["id"]:
            d=dict(db.execute("SELECT * FROM moderation_decisions WHERE report_id=?",(r["id"],)).fetchone())
            a=db.execute("SELECT * FROM appeals WHERE report_id=?",(r["id"],)).fetchone()
            result.append({"report_id":r["id"],"target_type":r["target_type"],"target_id":r["target_id"],"decision":d,"appeal":dict(a) if a else None})
    return result

@app.post("/moderation/reports/{report_id}/appeal",status_code=201)
def appeal(report_id:int,data:AppealInput,ctx=Depends(context)):
    db,u=ctx
    r=get(db,"reports",report_id)
    if target(db,r)["author_id"]!=u["id"]:
        raise HTTPException(404,"Report not found")
    d=db.execute("SELECT * FROM moderation_decisions WHERE report_id=?",(report_id,)).fetchone()
    if not d or d["decision"]!="remove":
        raise HTTPException(409,"No removal to appeal")
    try:
        aid=db.execute("INSERT INTO appeals(report_id,appellant_id,reason) VALUES(?,?,?)",(report_id,u["id"],data.reason)).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409,"Appeal already exists")
    return dict(get(db,"appeals",aid))

@app.get("/moderation/appeals")
def appeals(ctx=Depends(context)):
    db,u=ctx
    require_moderator(u)
    return rows(db.execute("SELECT * FROM appeals WHERE status='open' ORDER BY id"))

@app.patch("/moderation/appeals/{appeal_id}")
def resolve_appeal(appeal_id:int,data:AppealDecision,ctx=Depends(context)):
    db,u=ctx
    require_moderator(u)
    a=get(db,"appeals",appeal_id)
    if a["status"]!="open":
        raise HTTPException(409,"Appeal already resolved")
    r=get(db,"reports",a["report_id"])
    original=db.execute("SELECT moderator_id FROM moderation_decisions WHERE report_id=?",(r["id"],)).fetchone()
    if original["moderator_id"]==u["id"]:
        raise HTTPException(403,"A different moderator must review the appeal")
    db.execute("UPDATE appeals SET status=?,reviewer_id=?,resolution_reason=?,resolved_at=CURRENT_TIMESTAMP WHERE id=?",(data.decision,u["id"],data.reason,appeal_id))
    if data.decision=="restore":
        other=db.execute("""SELECT 1 FROM reports r JOIN moderation_decisions d ON d.report_id=r.id
            LEFT JOIN appeals a ON a.report_id=r.id WHERE r.target_type=? AND r.target_id=?
            AND d.decision='remove' AND (a.status IS NULL OR a.status!='restore')""",(r["target_type"],r["target_id"])).fetchone()
        if not other:
            table="posts" if r["target_type"]=="post" else "comments"
            db.execute(f"UPDATE {table} SET status='published' WHERE id=? AND status='removed'",(r["target_id"],))
    return dict(get(db,"appeals",appeal_id))
