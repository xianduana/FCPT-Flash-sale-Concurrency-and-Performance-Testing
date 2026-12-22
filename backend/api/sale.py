from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, Header
from backend.control import load
from backend.control.monitor import track_purchase
from pydantic import BaseModel, ConfigDict, Field

from backend.storage.database import connect

router = APIRouter(prefix="/api/runs/{run_id}")


class Purchase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    user_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    request_id: UUID


def lock_run(db, run_id, *, exclusive=False, key=None):
    lock = "FOR UPDATE" if exclusive else "FOR SHARE"
    row = db.execute(
        f"SELECT status, mode FROM public.runs WHERE run_id=%s {lock}", (run_id,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "场次不存在")
    if row["mode"] == "load":
        job = load.current
        if not job or job.id != str(run_id) or key != job.key:
            raise HTTPException(409, "压测场次由控制台管理")
    return row["status"]


@router.post("/start", status_code=202)
def start(run_id: UUID):
    with connect() as db:
        if lock_run(db, run_id, exclusive=True) != "READY":
            raise HTTPException(409, "只能启动待启动场次")
        db.execute("""
            UPDATE public.runs SET status='RUNNING', started_at=clock_timestamp()
            WHERE run_id=%s
        """, (run_id,))
    return {"run_id": run_id, "status": "RUNNING"}


@router.post("/stop", status_code=202)
def stop(run_id: UUID):
    with connect() as db:
        state = lock_run(db, run_id, exclusive=True)
        if state == "RUNNING":
            db.execute("""
                UPDATE public.runs SET status='FINISHED', ended_at=clock_timestamp(),
                    end_reason='manual' WHERE run_id=%s
            """, (run_id,))
        elif state != "FINISHED":
            raise HTTPException(409, "场次尚未运行或已经取消")
    return {"run_id": run_id, "status": "FINISHED"}


@router.post("/buy", responses={201: {"description": "首次购买成功"}})
def buy(run_id: UUID, body: Purchase, response: Response, x_fcpt_load: str | None = Header(None)):
    with track_purchase(), connect() as db:
        if lock_run(db, run_id, key=x_fcpt_load) != "RUNNING":
            raise HTTPException(409, "场次未开放")
        stock = db.execute("""
            SELECT remaining FROM public.inventory WHERE run_id=%s FOR UPDATE
        """, (run_id,)).fetchone()
        if not stock:
            raise HTTPException(503, "场次库存缺失")

        # Check request ownership before user deduplication, even after sellout.
        prior = db.execute("""
            SELECT purchase_id, user_id, request_id FROM public.purchases
            WHERE run_id=%s AND (request_id=%s OR user_id=%s)
            ORDER BY (request_id=%s) DESC LIMIT 1
        """, (run_id, body.request_id, body.user_id, body.request_id)).fetchone()
        if prior and prior["user_id"] != body.user_id:
            raise HTTPException(409, "请求 ID 属于其他用户")
        if prior:
            code = "REPLAY" if prior["request_id"] == body.request_id else "ALREADY_BOUGHT"
            purchase_id = prior["purchase_id"]
        elif stock["remaining"] == 0:
            code, purchase_id = "SOLD_OUT", None
        else:
            db.execute("UPDATE public.inventory SET remaining=remaining-1 WHERE run_id=%s",
                       (run_id,))
            purchase_id = db.execute("""
                INSERT INTO public.purchases (run_id,user_id,request_id)
                VALUES (%s,%s,%s) RETURNING purchase_id
            """, (run_id, body.user_id, body.request_id)).fetchone()["purchase_id"]
            code = "CREATED"
            response.status_code = 201
    return {"run_id": run_id, **body.model_dump(), "code": code, "purchase_id": purchase_id}
