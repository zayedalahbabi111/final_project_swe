"""Explicit demo-only seed; never run against production data."""
from .db import initialize, database
from .security import hash_password

DEMO_PASSWORD = "UniBoardDemo!2026"
def seed():
    initialize()
    with database() as db:
        for uid,name,role in [("student","Demo Student","student"),("outsider","Demo Outsider","student"),("admin","Demo Admin","club_admin"),("admin2","Second Admin","club_admin"),("moderator","Demo Moderator","moderator"),("reviewer","Appeal Reviewer","moderator")]:
            if not db.execute("SELECT 1 FROM users WHERE university_id=?",(uid,)).fetchone():
                db.execute("INSERT INTO users(university_id,display_name,password_hash,role) VALUES(?,?,?,?)",(uid,name,hash_password(DEMO_PASSWORD),role))
        ids={r["university_id"]:r["id"] for r in db.execute("SELECT id,university_id FROM users")}
        c=db.execute("SELECT id FROM communities WHERE name='Demo Robotics Club'").fetchone()
        if c:
            return
        cid=db.execute("INSERT INTO communities(name,description,created_by) VALUES(?,?,?)",("Demo Robotics Club","Fictional classroom community",ids["admin"])).lastrowid
        for uid,role in [("student","member"),("admin","admin"),("admin2","admin")]:
            db.execute("INSERT INTO memberships(user_id,community_id,role) VALUES(?,?,?)",(ids[uid],cid,role))
        db.execute("INSERT INTO posts(author_id,audience_type,content,status,kind) VALUES(?,'UNIVERSITY',?,'published','post')",(ids["student"],"<p>Welcome to UniBoard!</p>"))
        db.execute("INSERT INTO posts(author_id,community_id,audience_type,content,status,kind) VALUES(?,?,'COMMUNITY',?,'draft','announcement')",(ids["admin"],cid,"<p>Robotics workshop draft</p>"))
if __name__=="__main__":
    seed()
    print("Demo data loaded. See backend/README.md for fictional credentials.")
