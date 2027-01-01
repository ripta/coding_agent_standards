# Serverless

These standards cover code whose platform starts, scales, and stops its instances. They hold in any language. The
platform files add the specifics: `practices/cloud-run.md`, `practices/aws-lambda.md`, and
`practices/cloudflare-workers.md`. Where a platform file differs from this one or from a language profile, follow the
platform file.

## State

- Treat every instance as disposable. The platform can stop it between any two requests. Keep durable state in a
  database, a queue, or object storage
- Memory and local disk are a cache at most. The code must be correct when the cache is empty, and when another
  instance holds a different copy
- Never keep request or user data in global state. The next request on that instance can see it
- An in-process lock, counter, or rate limiter covers one instance. Use a shared store when the limit is global

## Startup

- Create clients that are safe to share once per instance, and reuse them across requests. Cloudflare Workers
  differ, since `env` arrives with the request
- Keep startup short. Every cold start pays for it. Load rarely used data on first use
- Read and validate configuration at startup where the platform allows it. Fail there, not on the first request that
  needs the value

## Retries and Idempotency

- Assume every event can arrive more than once. Queues, schedulers, and async triggers deliver at least once
- Make each handler idempotent. Key the work on an ID from the event, and record it in the same transaction as the
  effect. A check followed by a separate write is a race
- Separate errors worth a retry from permanent ones. A permanent failure must leave the queue, or it retries until it
  expires
- Give every asynchronous trigger a dead-letter destination, and alert when something lands there

## Time

- Give each outbound call a timeout shorter than the time the request has left
- Finish work before responding, or hand it to a queue. Work left running after the response may be frozen or killed.
  A platform may offer a supported way to extend it, such as `ctx.waitUntil` on Workers
- Split a job that can outlive the limit into steps that each resume from saved progress

## Scaling

- Cap the instance count or concurrency to what the slowest dependency can take
- Size database pools for the whole fleet. The total is the pool size times the maximum instance count. Use a pooler
  when that exceeds the database's connection limit
- A scaling cap is also a spending cap. Set it explicitly on every public endpoint

## Identity and Secrets

- Give each service or function its own identity, with only the permissions it uses
- Use the platform's identity for its own APIs. Never ship a long-lived key file or access key
- Keep secrets in the platform's secret store. Never put them in the image, the bundle, or committed config

## Code Structure

- Keep the handler thin. It parses the event, calls domain code, and maps the result to a response
- Domain code takes plain values, not platform event or context types. It then tests without the platform

## Observability

- Write one JSON object per line to stdout or stderr, with a severity and the request or trace ID
- Log a cold start, a retry attempt, and a dead-lettered event, so that each can be counted

## Deploying

- Define the service and its settings in committed config. Never fix production by hand in a console
- Deploy an immutable version, move traffic to it, and keep the previous one ready for rollback
- Old and new versions run side by side during a rollout. Schema and message changes must work with both
