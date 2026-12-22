import json
import math
import os
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from backend.storage.database import connect
from backend.control import monitor

router = APIRouter(prefix="/api/load")
ROOT = Path(__file__).resolve().parents[2]
PLANS = {"W01": [(5, 5)], "P01": [(r, 60) for r in (20, 50, 100, 200)],
         "P02": [(20, 30), (200, 10), (20, 60)]}
guard = threading.Lock()
current = None


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["W01", "P01", "P02"]
    scale: Literal[0.5, 1, 2] = 1


class Job:
    def __init__(self, plan, port):
        self.id = str(uuid4())
        self.key = secrets.token_hex(24)
        self.folder = ROOT / "artifacts" / self.id
        self.process = None
        self.cancelled = False
        stages = [dict(rate=math.ceil(rate * plan.scale), seconds=seconds)
                  for rate, seconds in PLANS[plan.scenario]]
        self.config = dict(**plan.model_dump(), stages=stages, run_id=self.id,
                           url=f"http://127.0.0.1:{port}/api/runs/{self.id}/buy")
        self.stock = sum(s["rate"] * s["seconds"] for s in stages)
        self.stats = dict(status="RUNNING", sent=0, completed=0, dropped=None, start_ms=int(time.time()*1000),
                          created=0, sold_out=0, errors=0)
        self.samples = []

    def view(self):
        samples = sorted(self.samples)
        p95 = samples[math.ceil(len(samples)*0.95)-1] if samples else None
        return dict(**self.config, **self.stats, planned=self.stock, p95=p95)

    def record(self, event):
        kind = event.get("type")
        if kind == "start":
            self.stats["sent"] += 1
        elif kind == "end":
            self.stats["completed"] += 1
            self.samples.append(event["ms"])
            result = {(201, "CREATED"): "created", (200, "SOLD_OUT"): "sold_out"}
            self.stats[result.get((event["status"], event["code"]), "errors")] += 1
        elif kind == "summary":
            self.stats["dropped"] = event["dropped"]

    def execute(self):
        status, reason = "ABORTED", "k6_error"
        try:
            with (self.folder / "events.jsonl").open("w", encoding="utf8") as events:
                for line in self.process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    events.write(line)
                    with guard:
                        self.record(event)
            if self.process.wait() == 0 and self.stats["dropped"] is not None:
                status, reason = "FINISHED", "completed"
        finally:
            with guard:
                if self.process.poll() is None:
                    self.process.kill()
                if self.cancelled:
                    status, reason = "ABORTED", "cancelled"
                self.stats["status"] = "DRAINING"
            finish(self, status, reason)


def finish(job, status, reason):
    try:
        with connect() as db:
            db.execute("""
                UPDATE public.runs SET status=%s, end_reason=%s, ended_at=clock_timestamp()
                WHERE run_id=%s AND status='RUNNING'
            """, (status, reason, job.id))
    except Exception:
        status, reason = "ABORTED", "database_error"
    with guard:
        job.stats.update(status=status, reason=reason, end_ms=int(time.time()*1000))
        summary = job.view()
    (job.folder / "summary.json").write_text(json.dumps(summary), encoding="utf8")


@router.get("")
def latest():
    with guard:
        return {"run": current.view() if current else None, "plans": PLANS, "monitor": monitor.latest}


@router.post("", status_code=202)
def launch(plan: Plan, request: Request):
    global current
    executable = shutil.which("k6")
    if not executable:
        raise HTTPException(503, "找不到 k6，请检查后端 PATH")
    job = Job(plan, request.scope["server"][1])
    config = json.dumps(job.config)
    with connect() as db:
        row = db.execute("""
            INSERT INTO public.runs(run_id, scenario, mode, stock, status, started_at, config)
            VALUES (%s,%s,'load',%s,'RUNNING',now(),%s)
            ON CONFLICT DO NOTHING RETURNING run_id
        """, (job.id, plan.scenario, job.stock, config)).fetchone()
        if not row:
            raise HTTPException(409, "已有活动场次，请先结束或取消")
        db.execute("INSERT INTO public.inventory VALUES (%s,%s,%s)",
                   (job.id, job.stock, job.stock))
    try:
        job.folder.mkdir(parents=True)
        (job.folder / "config.json").write_text(config, encoding="utf8")
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {"PATH", "TEMP", "TMP", "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA"}}
        env.update(FCPT_CONFIG=config, FCPT_KEY=job.key)
        with guard, (job.folder / "k6.log").open("w") as log:
            current = job
            job.process = subprocess.Popen(
                [executable, "run", "--quiet", "--log-format=raw", "--log-output=stdout",
                 "--no-usage-report", str(ROOT / "tests/load/sale.js")],
                env=env, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf8",
                errors="replace", cwd=job.folder)
            threading.Thread(target=job.execute, daemon=True).start()
            return job.view()
    except OSError as exc:
        finish(job, "ABORTED", "launch_error")
        raise HTTPException(503, "无法启动 k6") from exc


@router.post("/{run_id}/stop", status_code=202)
def stop(run_id: UUID):
    with guard:
        if not current or current.id != str(run_id):
            raise HTTPException(404, "找不到本轮任务")
        if current.stats["status"] == "RUNNING" and current.process.poll() is None:
            current.cancelled = True
            current.process.terminate()
        return current.view()
