"""Independent PostgreSQL snapshots and FCPT business invariants."""
from collections import Counter


def snapshot(db, run_id):
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        run = db.execute("""
            SELECT r.stock, i.remaining, r.status FROM public.runs r
            LEFT JOIN public.inventory i USING(run_id) WHERE r.run_id=%s
        """, (run_id,)).fetchone()
        orders = db.execute("""
            SELECT user_id, request_id::text, purchase_id::text
            FROM public.purchases WHERE run_id=%s
        """, (run_id,)).fetchall()
    return {**run, "orders": orders}


def differences(run_id, stock, expected, attempts, state):
    orders = state["orders"]
    by_user = {row["user_id"]: row for row in orders}
    problems = []
    if state["status"] != "FINISHED":
        problems.append("场次未正常结束")
    if state["stock"] != stock or state["remaining"] != stock - len(orders) or len(orders) > stock:
        problems.append("库存不守恒或超卖")
    if len(by_user) != len(orders) or len(orders) != expected.get("CREATED", 0):
        problems.append("购买人数或记录数不符")
    counts = Counter(a["body"].get("code", "ERROR") for a in attempts)
    if counts != Counter(expected):
        problems.append(f"响应分布异常: {dict(counts)}")
    for a in attempts:
        body = a["body"]
        code = body.get("code")
        row = by_user.get(a["user_id"])
        valid = (body.get("run_id") == run_id and body.get("user_id") == a["user_id"]
                 and body.get("request_id") == a["request_id"]
                 and a["status"] == (201 if code == "CREATED" else 200))
        if code == "SOLD_OUT":
            valid = valid and row is None and body.get("purchase_id") is None
        else:
            valid = valid and row is not None and row["purchase_id"] == body.get("purchase_id")
            if valid:
                valid = (row["request_id"] == a["request_id"]) == (code != "ALREADY_BOUGHT")
        if not valid:
            problems.append(f"请求 {a['attempt_id']} 与购买记录不符")
    return problems
