import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.seed import seed, DEMO_PASSWORD
from backend.db import database

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setenv("UNIBOARD_DB",str(tmp_path/"test.sqlite3"))
    seed()
    with TestClient(app) as c:
        yield c

def auth(client,uid):
    response=client.post("/auth/login",json={"university_id":uid,"password":DEMO_PASSWORD})
    assert response.status_code==200
    return {"Authorization":"Bearer "+response.json()["access_token"]}

def community(client,h):
    return client.get("/communities",headers=h).json()[0]["id"]

def test_auth_and_password_hash(client):
    assert client.get("/posts").status_code==401
    assert client.post("/auth/login",json={"university_id":"student","password":"wrong"}).status_code==401
    h=auth(client,"student")
    assert "password_hash" not in client.get("/auth/me",headers=h).json()
    with database() as db:
        assert db.execute("SELECT password_hash FROM users LIMIT 1").fetchone()[0]!=DEMO_PASSWORD
    assert client.post("/auth/logout",headers=h).status_code==200
    assert client.get("/posts",headers=h).status_code==401

def test_privacy_and_xss(client):
    s=auth(client,"student")
    o=auth(client,"outsider")
    cid=community(client,s)
    p=client.post("/posts",headers=s,json={"content":"<p onclick='bad()'>Hi</p><a href='javascript:bad()'>link</a><img src=x onerror=bad()>","audience_type":"COMMUNITY","community_id":cid})
    assert p.status_code==201
    body=p.json()
    assert "onclick" not in body["content"] and "javascript:" not in body["content"] and "<img" not in body["content"]
    assert client.get(f"/posts/{body['id']}",headers=o).status_code==404
    assert body["id"] not in [x["id"] for x in client.get("/posts",headers=o).json()]
    assert client.post("/posts",headers=o,json={"content":"x","audience_type":"COMMUNITY","community_id":cid}).status_code==403
    assert client.post("/posts",headers=s,json={"content":"x","audience_type":"UNIVERSITY","community_id":cid}).status_code==422

def test_membership_and_announcements(client):
    s=auth(client,"student")
    a=auth(client,"admin")
    a2=auth(client,"admin2")
    cid=community(client,a)
    assert client.post("/announcements",headers=s,json={"community_id":cid,"content":"draft"}).status_code==403
    p=client.post("/announcements",headers=a,json={"community_id":cid,"content":"draft"}).json()
    path=f"/announcements/{p['id']}"
    assert client.get(path,headers=s).status_code==404
    assert client.patch(path,headers=a2,json={"content":"edit","version":0}).json()["version"]==1
    assert client.patch(path,headers=a,json={"content":"stale","version":0}).status_code==409
    assert client.post(path+"/publish",headers=a2).status_code==200
    assert client.get(path,headers=s).status_code==200
    assert client.patch(path,headers=a,json={"content":"edit","version":1}).status_code==409
    assert client.delete(f"/communities/{cid}/members/me",headers=a).status_code==200
    assert client.delete(f"/communities/{cid}/members/me",headers=a2).status_code==409

def test_moderation_and_appeal(client):
    s=auth(client,"student")
    o=auth(client,"outsider")
    m=auth(client,"moderator")
    reviewer=auth(client,"reviewer")
    p=client.post("/posts",headers=s,json={"content":"A post"}).json()
    r=client.post("/reports",headers=o,json={"target_id":p["id"],"reason":"spam"}).json()
    path=f"/moderation/reports/{r['id']}"
    assert client.get("/moderation/reports",headers=s).status_code==403
    assert client.patch(path,headers=o,json={"decision":"remove","reason":"policy"}).status_code==403
    d=client.patch(path,headers=m,json={"decision":"remove","reason":"policy"})
    assert d.status_code==200 and d.json()["decided_at"]
    assert client.get(f"/posts/{p['id']}",headers=s).status_code==404
    assert client.patch(path,headers=m,json={"decision":"dismiss","reason":"again"}).status_code==409
    assert client.post(path+"/appeal",headers=o,json={"reason":"not mine"}).status_code==404
    a=client.post(path+"/appeal",headers=s,json={"reason":"please review"})
    assert a.status_code==201
    ap=f"/moderation/appeals/{a.json()['id']}"
    assert client.patch(ap,headers=m,json={"decision":"restore","reason":"review"}).status_code==403
    assert client.patch(ap,headers=reviewer,json={"decision":"restore","reason":"review"}).status_code==200
    assert client.get(f"/posts/{p['id']}",headers=o).status_code==200
    assert client.get("/moderation/outcomes",headers=s).json()[0]["appeal"]["status"]=="restore"

def test_draft_ownership_and_comments(client):
    s=auth(client,"student")
    o=auth(client,"outsider")
    p=client.post("/posts",headers=s,json={"content":"draft","status":"draft"}).json()
    path=f"/posts/{p['id']}"
    assert client.patch(path,headers=o,json={"content":"steal"}).status_code==404
    assert client.patch(path,headers=s,json={"content":"updated"}).status_code==200
    assert client.post(path+"/publish",headers=s).status_code==200
    c=client.post(path+"/comments",headers=o,json={"content":"hello"}).json()
    assert client.delete(f"/comments/{c['id']}",headers=s).status_code==403
    assert client.delete(f"/comments/{c['id']}",headers=o).status_code==200
    assert client.get(path+"/comments",headers=s).json()==[]
