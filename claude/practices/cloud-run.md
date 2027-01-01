# Google Cloud Run

These standards cover Cloud Run services and jobs. Rules shared by every serverless platform are in
`practices/serverless.md`. Behavior of the `gcloud` command is in `practices/gcloud.md`.

## Container

- Listen on `0.0.0.0` at the port in `PORT`. A server bound to `127.0.0.1` never receives traffic
- Serve plain HTTP. Cloud Run terminates TLS
- Do not serve paths that end in `z`, or that start with `/_ah/`. Cloud Run reserves some of them. Use `/health` and
  `/ready` in place of `/healthz` and `/readyz`, even when a language profile names those
- The filesystem is held in memory, so files count against the memory limit. Delete temporary files, or stream instead

## Shutdown

- Handle `SIGTERM`. Cloud Run sends `SIGKILL` 10 seconds later
- On `SIGTERM`, stop accepting requests, finish those in flight, flush telemetry, and close connections
- Run the server as the container's main process, so the signal reaches it. Use the exec form of `ENTRYPOINT`, not a
  shell wrapper

## Concurrency

- One instance serves many requests at once, so handlers must be safe to run concurrently
- Set concurrency explicitly. The default differs between the console and `gcloud`. Match it to what the server can run
  in parallel, such as its worker threads. Use 1 only for code that cannot share a process
- Set the maximum instance count explicitly. The default is 100 per revision

## CPU Outside Requests

- Request-based billing is the default. CPU is throttled once no request is active, so background goroutines, threads,
  and timers stall
- Send deferred work to Cloud Tasks, Pub/Sub, or a job
- Instance-based billing keeps CPU allocated between requests. It and minimum instances both add a running cost. See
  "Choosing Options" in `rules/decision-making.md`

## Timeouts

- The request timeout defaults to 5 minutes and can go up to 60
- A request that times out returns 504, but the container keeps working on it. Cancel the work in the server at a
  deadline of its own, set below the platform's

## Jobs

- Use a job for work that runs to completion, and a service for work that answers requests
- A failed task is retried 3 times by default, and the timeout applies to each attempt. Make each task idempotent
- Split work across tasks with `CLOUD_RUN_TASK_INDEX` and `CLOUD_RUN_TASK_COUNT`. Do not rely on tasks running in
  order

## Probes

- Set a startup probe when the server needs time before it can serve. The default probe checks only that the port is
  open
- A liveness probe restarts the container. Never make it depend on a database, or one outage restarts every instance
- Put dependency checks in a readiness probe, which only stops traffic

## Identity and Secrets

- Run each service as its own service account. The default is the Compute Engine default account, which may hold the
  Editor role
- Never set `GOOGLE_APPLICATION_CREDENTIALS` on a service. Client libraries find the service identity on their own
- Require authentication unless the service is meant to be public
- Mount secrets from Secret Manager. An environment variable is read once at startup, so pin it to a version. A volume
  reads the latest version on each read, so use one for a secret that rotates

## Logging

- Set `severity` and `message` in each JSON log line. Cloud Logging lifts both out of the payload
- Set `logging.googleapis.com/trace` to `projects/<project>/traces/<trace id>`, so a request's lines group together

## Deploying

- Deploy by image digest, not by a mutable tag
- Deploy with `--no-traffic --tag <name>`, test the tagged URL, then shift traffic with
  `gcloud run services update-traffic`
- Roll back by sending all traffic to the previous revision. Cloud Run does not run its health checks again first

## Limits

Read the current limits at <https://docs.cloud.google.com/run/quotas> before designing around one. An HTTP/1 request
is at most 32 MiB. So is an HTTP/1 response, unless it is streamed. Send larger files through Cloud Storage with a
signed URL.
