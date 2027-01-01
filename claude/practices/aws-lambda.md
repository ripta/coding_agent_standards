# AWS Lambda

These standards cover Lambda functions and the event sources that invoke them. Rules shared by every serverless
platform are in `practices/serverless.md`.

## Handler

- Create SDK clients and connection pools outside the handler, so later invocations reuse them
- A standard execution environment handles one invocation at a time. Lambda Managed Instances can send several at once,
  so handlers that run there must be safe to run concurrently
- Finish all work before the handler returns. Lambda freezes the environment afterwards. Unfinished work resumes during
  a later invocation, or never
- Take the deadline from the context object, and stop early enough to report the failure
- Initialization gets 10 seconds. Past that, Lambda runs it again inside the first invocation, on that invocation's
  timeout

## Runtime

- Go: build a binary named `bootstrap`, and run it on `provided.al2023`. The `go1.x` runtime is gone. Use the AWS SDK
  for Go v2
- Other languages: use a managed runtime that still gets updates, and upgrade before its deprecation date
- Prefer `arm64` when every native dependency supports it. Build for the architecture the function declares

## Retries

How a failure is retried depends on the trigger:

| Trigger | On a function error |
|---|---|
| Synchronous call | Lambda does not retry. The caller decides |
| Asynchronous event | Two more attempts by default, set by `MaximumRetryAttempts` |
| SQS | The message returns after the visibility timeout, until the queue's redrive policy moves it |
| Kinesis or DynamoDB stream | The whole batch is retried, and the shard is blocked until it succeeds or expires |

- Give asynchronous functions an `OnFailure` destination
- Bound the retries on a stream, so that one bad record cannot block its shard

## SQS

- Turn on `ReportBatchItemFailures`, and return the ID of each failed message. Otherwise one failure makes the whole
  batch run again
- Return every failed ID. An empty list means that the whole batch succeeded
- On a FIFO queue, stop at the first failure. Return that message and every one after it
- Set the queue's visibility timeout to at least six times the function timeout, plus any batch window
- Put a dead-letter queue on the source queue, with a `maxReceiveCount` of at least 5

## Configuration and Secrets

- Set the timeout explicitly. The default is 3 seconds
- Set memory from a measurement. CPU grows with it, so more memory can cost less
- Keep credentials in Secrets Manager or Parameter Store, and fetch them at run time. This replaces the
  environment variable rule in `practices/security.md`. Cache them, with a lifetime shorter than the rotation period
- Environment variables hold settings that are not secret, such as the secret's name
- Give each function its own execution role. Name the resources it may touch instead of using `*`

## Logging

- Set `LogFormat` to `JSON` in the function's `LoggingConfig`. Lambda does not convert a Go function's own logs, so
  write them with `slog.NewJSONHandler`
- Set a retention period on the log group

## Testing

- Call the handler directly with recorded event payloads. Scrub account IDs and user data from them first
- Test a partial batch failure, and a repeated delivery of the same event
- Check IAM permissions and trigger settings in a deployed test stack. A local emulator does not prove them

## Deploying

- Publish a version, and point an alias at it. Triggers invoke the alias, never `$LATEST`
- Shift traffic with the alias's `AdditionalVersionWeights`. Roll back by pointing the alias at the previous version

## Limits

Read the current limits at <https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html> before designing
around one. The ones that shape code most often:

- A synchronous request or response is at most 6 MB. An asynchronous event is at most 1 MB. Pass larger data through
  S3, and send its key
- All environment variables together hold at most 4 KB
- A zip package is at most 250 MB unzipped, layers included. A container image is at most 10 GB
