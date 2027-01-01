# Go Library Profile

For Go modules that other modules import. A library exposed through a C ABI uses `go-cgo-library` instead.

@../profiles/baseline.md
@../languages/go.md
@../practices/error-handling.md
@../practices/security.md

The Go standards describe an application. Where this profile differs from them, follow this profile.

## Package Layout

- Put the main package at the module root, so the import path is the module path. Do not add a `pkg/` directory
- Name a package for what it provides. Callers read the name at every use, so `retry.Do` beats `retry.RetryDo`
- Put everything callers do not need in `internal/`. Exporting later is easy, and unexporting breaks callers
- A library needs no `cmd/`. When it ships a tool with its own dependencies, give the tool its own module

## API Design

- Keep the exported API small. Every exported name is a promise until the next major version
- Accept interfaces and return concrete types. Define an interface where it is consumed
- Do not add a method to an exported interface that callers may implement. It breaks their code. Add an optional
  interface instead, or keep the original sealed with an unexported method
- Make the zero value useful, or make the constructor the only way to build the type
- Take optional settings through an options struct or functional options. Pick one style for the whole module
- Take `context.Context` as the first argument of anything that blocks. Never store it in a struct
- Document whether each exported type is safe for concurrent use
- Let the caller own concurrency. When the library must start a goroutine, give the caller a way to stop it and wait

## Behavior Inside a Caller's Process

- Never exit the process, and never panic on bad input. Return an error
- Keep no mutable package state, and do no work in `init()`. Two callers in one binary must not affect each other
- Do not read environment variables, flags, or config files. Take the values as arguments
- Do not log by default. Accept a `*slog.Logger` when callers need diagnostics
- Accept an `*http.Client` or another transport from the caller. Never change `http.DefaultClient`

## Errors

- Exported sentinel errors and error types are part of the API. Document which function returns which
- Callers match them with `errors.Is` and `errors.As`, never by message text
- Wrap with `%w` only when the inner error is part of the contract. Use `%v` otherwise, so that changing a dependency
  does not break callers

## Dependencies

- Every dependency lands in the caller's module graph. Prefer the standard library
- Keep a dependency's types out of the exported API, unless working with that dependency is the library's purpose
- Set the `go` directive to the oldest version the library supports. It is a minimum that callers must meet
- Commit no `replace` directive. Go ignores it when the module is a dependency, so callers get a different build

## Versioning

- Tag releases with semver, as `vX.Y.Z`. A module in a subdirectory needs its directory as a prefix, such as
  `client/v1.2.0`
- From v2 on, the module path ends in the major version, such as `example.com/widget/v2`
- Never move or delete a published tag, since the module proxy keeps the original. Publish a fix, and mark the bad
  version with a `retract` directive
- Mark an API with a `Deprecated:` paragraph that names its replacement. Remove it only in a major version
- Skip ldflags version injection. Callers build the library themselves, so the flags never apply

## Testing

- Test the public API from an external `foo_test` package, the way callers use it
- Write `Example` functions with an `// Output:` comment for the main entry points. They are documentation that
  `go test` checks
- Compare the exported API against the last release with `apidiff` or `gorelease` before tagging
- Run the tests on the oldest supported Go version as well as the newest
- Run the tests with `-race` when a type claims to be safe for concurrent use

## Documentation

- Give every package a doc comment that says what it is for, with a short usage example
- Give every exported name a doc comment that starts with that name
