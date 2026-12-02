"""Project metadata and recoverable lifecycle for the single-user local alpha."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Literal
from .local_queue import PENDING,PENDING_MARKS

class Metadata(BaseModel):
    title:str=Field(min_length=1,max_length=100)
    objective:str=Field(max_length=2000)
    expected_metadata_revision:int=Field(ge=1)
class Transition(BaseModel):
    action:Literal["archive","trash","restore"]
    expected_metadata_revision:int=Field(ge=1)
    confirmation:str|None=None

def migrate(c):
    cols={r[1] for r in c.execute("PRAGMA table_info(projects)")}
    if "status" not in cols:
        c.execute("ALTER TABLE projects ADD COLUMN status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','archived','trashed'))")
    if "metadata_revision" not in cols:
        c.execute("ALTER TABLE projects ADD COLUMN metadata_revision INTEGER NOT NULL DEFAULT 1")

def require_active(c,pid):
    row=c.execute("SELECT status FROM projects WHERE id=?",(pid,)).fetchone()
    if not row: raise HTTPException(404,"Project not found")
    if row[0]!="active": raise HTTPException(409,"Restore the project before making changes")

def router(db,audit,project,lock):
    r=APIRouter()
    @r.patch("/api/projects/{pid}")
    def metadata(pid:str,p:Metadata):
        title=p.title.strip()
        if not title: raise HTTPException(422,"Project name is required")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            require_active(c,pid)
            updated=c.execute("UPDATE projects SET title=?,objective=?,metadata_revision=metadata_revision+1 WHERE id=? AND metadata_revision=?",(title,p.objective.strip(),pid,p.expected_metadata_revision))
            if updated.rowcount!=1: raise HTTPException(409,"Project details changed; reload")
            audit(c,"project.edited",pid,{"metadata_revision":p.expected_metadata_revision+1})
        return project(pid)
    @r.post("/api/projects/{pid}/lifecycle")
    def lifecycle(pid:str,p:Transition):
        with lock:
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                row=c.execute("SELECT title,status,metadata_revision FROM projects WHERE id=?",(pid,)).fetchone()
                if not row: raise HTTPException(404,"Project not found")
                if row["metadata_revision"]!=p.expected_metadata_revision: raise HTTPException(409,"Project details changed; reload")
                if p.action=="trash" and p.confirmation!=row["title"]: raise HTTPException(422,"Type the exact project name to confirm")
                target={"archive":"archived","trash":"trashed","restore":"active"}[p.action]
                allowed={"archive":{"active"},"trash":{"active","archived"},"restore":{"archived","trashed"}}
                if row["status"] not in allowed[p.action]: raise HTTPException(409,"Invalid project transition")
                if c.execute(f"SELECT 1 FROM runs WHERE project_id=? AND state IN ({PENDING_MARKS}) LIMIT 1",(pid,*PENDING)).fetchone(): raise HTTPException(409,"Cancel or finish pending training before moving the project")
                c.execute("UPDATE projects SET status=?,metadata_revision=metadata_revision+1 WHERE id=?",(target,pid))
                audit(c,"project."+p.action,pid,{"status":target})
        return project(pid)
    return r
