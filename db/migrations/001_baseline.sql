CREATE TABLE public.runs (
    run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scenario text NOT NULL CHECK (length(trim(scenario)) > 0),
    mode text NOT NULL CHECK (mode IN ('manual','load')),
    strategy text NOT NULL DEFAULT 'postgres' CHECK (strategy IN ('postgres','redis_pg')),
    config jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(config) = 'object'),
    stock integer NOT NULL CHECK (stock >= 0),
    status text NOT NULL DEFAULT 'READY' CHECK (status IN
        ('READY','RUNNING','DRAINING','CHECKING','FINISHED','ABORTED')),
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    ended_at timestamptz,
    end_reason text,
    UNIQUE (run_id, stock),
    CHECK ((status IN ('FINISHED','ABORTED')) = (ended_at IS NOT NULL))
);
CREATE UNIQUE INDEX one_active_run ON public.runs ((1))
    WHERE status NOT IN ('FINISHED','ABORTED');

CREATE TABLE public.inventory (
    run_id uuid PRIMARY KEY,
    stock integer NOT NULL,
    remaining integer NOT NULL CHECK (remaining BETWEEN 0 AND stock),
    FOREIGN KEY (run_id, stock) REFERENCES public.runs(run_id, stock)
);

CREATE TABLE public.purchases (
    purchase_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES public.inventory(run_id),
    user_id text NOT NULL CHECK (length(trim(user_id)) > 0),
    request_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, user_id),
    UNIQUE (run_id, request_id)
);
