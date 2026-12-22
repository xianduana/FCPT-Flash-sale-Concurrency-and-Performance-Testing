from uuid import UUID

from typing import Literal

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.api.sale import router
from backend.control import load, monitor
from backend.storage.database import connect

app = FastAPI(title="FCPT", version="0.5.0", lifespan=monitor.lifespan)
app.get("/metrics", include_in_schema=False)(monitor.metrics)


app.include_router(router)
app.include_router(load.router)

class ManualRun(BaseModel):
    scenario: Literal["F01", "C01", "C02-same", "C02-distinct"] = "F01"
    model_config = ConfigDict(extra="forbid")
    stock: int = Field(strict=True, ge=0, le=1000000)


@app.exception_handler(psycopg.Error)
def database_error(request: Request, error: psycopg.Error):
    return JSONResponse(status_code=503, content={"detail": "数据库操作失败，请检查连接与迁移版本"})


def read_run(db, run_id=None):
    query = """
        SELECT r.run_id, r.scenario, r.mode, r.strategy, r.status,
               r.stock, i.remaining, r.created_at, r.started_at, r.ended_at, r.end_reason
        FROM public.runs r JOIN public.inventory i USING (run_id)
    """
    if run_id is None:
        return db.execute(query + " WHERE r.status NOT IN ('FINISHED','ABORTED')").fetchone()
    row = db.execute(query + " WHERE r.run_id = %s", (run_id,)).fetchone()
    if not row:
        raise HTTPException(404, "场次不存在")
    return row


@app.get("/api/runs/active")
def active():
    with connect() as db:
        return {"run": read_run(db)}


@app.get("/api/runs/{run_id}")
def detail(run_id: UUID):
    with connect() as db:
        return read_run(db, run_id)


@app.post("/api/runs", status_code=201)
def create(body: ManualRun):
    with connect() as db:
        row = db.execute("""
            INSERT INTO public.runs (scenario, mode, stock)
            VALUES (%s, 'manual', %s) ON CONFLICT DO NOTHING RETURNING run_id
        """, (body.scenario, body.stock)).fetchone()
        if not row:
            raise HTTPException(409, "已有活动场次，请刷新")
        db.execute("""
            INSERT INTO public.inventory (run_id, stock, remaining) VALUES (%s, %s, %s)
        """, (row["run_id"], body.stock, body.stock))
        return read_run(db, row["run_id"])


@app.post("/api/runs/{run_id}/cancel")
def cancel(run_id: UUID):
    with connect() as db:
        changed = db.execute("""
            UPDATE public.runs SET status='ABORTED', ended_at=now(), end_reason='cancelled'
            WHERE run_id=%s AND status='READY'
        """, (run_id,))
        row = read_run(db, run_id)
        if not changed.rowcount:
            raise HTTPException(409, "只能取消待启动场次")
        return row
