#!/bin/bash
#
# Claude Code statusline
# https://cdn.discordapp.com/attachments/688614514505285632/688615423012634664/unknown.sh
#
# Quota history (stored in ~/.local/state/coding_agent_standards/statusline/):
#
#   quota-history.db                    SQLite. One sample per successful usage fetch,
#                                       and one row per limit it lists. Kept forever,
#                                       with the raw response cleared after 90 days.
#                                       Written by record_usage() only. Read it with
#                                       quota_history.py.
#
#   bedrock-history.db                  SQLite. Token counts per AWS account, region,
#                                       model, and hour, from CloudWatch, with the
#                                       prices in effect when recorded. Kept forever.
#                                       Written by record_bedrock_hours() only. Read
#                                       it with quota_history.py.
#
# Cache files (stored in ${TMPDIR:-/tmp}/claude/):
#
#   statusline-usage-cache-<uuid>.json  Paid-account OAuth usage data (5hr/7day/extra quotas)
#                                       TTL: 120s. Keyed by the account UUID, like
#                                       the two files below. A session with a custom
#                                       CLAUDE_CONFIG_DIR has dir-<md5 of its path>
#                                       in place of <uuid>. Any other session whose
#                                       account cannot be trusted drops the -<uuid>
#                                       part. See usage_account_id().
#
#   statusline-usage-attempt-<uuid>     Empty stamp touched on every usage fetch
#                                       attempt, success or not. No fetch runs
#                                       within 120s of it, which backs off after
#                                       failures and dedupes concurrent sessions.
#
#   statusline-usage-<uuid>.lock        Lock directory held by a background usage
#                                       fetch, like bedrock-usage-<id>.lock.
#
#   statusline-gitseg-<md5>.txt         Git branch/status per working directory:
#                                       the full segment, then its short form, one
#                                       per line. Key is MD5 of the cwd path. Reused
#                                       until the transcript changes, but kept at
#                                       least 30s and at most 120s. Refreshed in
#                                       background.
#
#   statusline-git-<md5>.lock           Lock directory held by a background refresh,
#                                       like bedrock-usage-<id>.lock.
#
#   bedrock-profile-<id>.txt            Bedrock inference profile → display name
#                                       TTL: 1 hour. Used by resolve_bedrock_arn().
#                                       Replaced by rename, like every cache here,
#                                       so a reader never sees it half-written.
#
#   bedrock-model-<id>.txt              Bedrock inference profile → foundation model ID
#                                       TTL: 1 hour. Used for price table lookup.
#
#   bedrock-usage-<md5>.json            Composite Bedrock usage: tokens + cost for
#                                       today / 2-day / 7-day windows, summed over
#                                       every model the session may call. Key is
#                                       MD5 of the sorted model list.
#                                       TTL: 5 min. Refreshed in background after expiry.
#
#   bedrock-usage-<md5>.lock            Lock directory held by a background refresh.
#                                       Holds the refresh's PID, and is removed when
#                                       the refresh ends. Taken over once that PID
#                                       exits, or after 600s. See run_in_background.
#

# --- Options ---
#
#   --no-scoped-limits   Hide model-scoped weekly limits, such as Fable's. They come from an undocumented field of
#                        the usage endpoint, so this turns them off if that field starts misbehaving.
#
# Unknown options are ignored. A statusline that refuses to draw is worse than one that skips an option.

show_scoped_limits=true
for arg in "$@"; do
    case "$arg" in
        --no-scoped-limits) show_scoped_limits=false ;;
    esac
done

# --- Input Validation ---

input=$(cat)
if ! echo "$input" | jq -e . >/dev/null 2>&1; then
    echo "⚠ invalid input"
    exit 0
fi

# --- Constants ---

# ANSI color codes (foreground only)
RESET=$'\033[0m'
FG_GREEN=$'\033[32m'
FG_YELLOW=$'\033[33m'
FG_BLUE=$'\033[34m'
FG_CYAN=$'\033[36m'
FG_MAGENTA=$'\033[35m'
FG_RED=$'\033[31m'
DIM=$'\033[2m'
BOLD=$'\033[1m'
BLINK=$'\033[5m'

# Separator between segments, and the columns it takes with its two spaces
SEP="${DIM}│${RESET}"
SEP_WIDTH=3

# Segment priorities for fitting the line to the terminal. When the line is wider than the budget, segments switch
# to their short form from the lowest priority up, then drop from the lowest priority up. Segments keep their
# left-to-right order either way. Equal priorities give way right to left.
#
# The model never drops. If it alone overflows, Claude Code truncates the line with an ellipsis.
PRIO_MODEL=100
PRIO_CONTEXT=90
PRIO_AWS_PROFILE=85
PRIO_KUBECONFIG=84
PRIO_QUOTA_FIVE_HOUR=70
PRIO_QUOTA_WEEKLY=65
PRIO_EXTRA_USAGE=62
PRIO_SCOPED_LIMIT=60
PRIO_GIT=50
PRIO_DIR=45
PRIO_CACHE=35
PRIO_DATETIME=20

# Bedrock has no quota windows. Its usage totals rank like them: one day like the five-hour window, seven days like
# the weekly one, and two days just below.
PRIO_BEDROCK_1D=70
PRIO_BEDROCK_7D=65
PRIO_BEDROCK_2D=63

# Claude Code sets COLUMNS to the terminal width when it runs this script. The status row loses columns to its
# indent and to the right edge, where Claude Code draws an ellipsis when the line is cut. On 2.1.337 a cut line in a
# 162-column terminal spans 157 columns, ellipsis included. That was read off a screenshot, so the margin keeps one
# column spare.
STATUSLINE_MARGIN=6

# Prevent index.lock contention with Claude Code's own git operations
# (see anthropics/claude-code#11005)
export GIT_OPTIONAL_LOCKS=0

# Cache settings
cache_dir="${TMPDIR:-/tmp}/claude"
cache_file="${cache_dir}/statusline-usage-cache.json"
attempt_file="${cache_dir}/statusline-usage-attempt"
usage_lock="${cache_dir}/statusline-usage.lock"
cache_max_age=120
# Quota history, kept for analysis. See record_usage().
history_dir="$HOME/.local/state/coding_agent_standards/statusline"
history_db="${history_dir}/quota-history.db"
# Bedrock hourly history, kept for analysis. See record_bedrock_hours(). CloudWatch keeps hourly data for 455 days, so
# a backfill reaches no further.
bedrock_history_db="${history_dir}/bedrock-history.db"
bedrock_backfill_seconds=$(( 455 * 86400 ))
# Keep the git segment at least min_age, so a busy turn does not rerun git on
# every update. Refresh it after max_age even if the transcript is unchanged, to
# catch edits made outside Claude.
git_cache_min_age=30
git_cache_max_age=120
bedrock_cache_max_age=300

# Bedrock pricing: $/1M tokens (input output cache_read cache_write_5m)
# The two cache fields are optional. Omit them for models without prompt
# caching, and the cost calculation drops the cache terms.
# Source: AWS Bedrock pricing, global endpoint.
# Regional inference profiles (us./eu./jp./apac.) add a 10% premium that this
# table does not model. Costs shown for those profiles read about 10% low.
#
# BEDROCK_INPUT_PRICE_PER_MTOK and BEDROCK_OUTPUT_PRICE_PER_MTOK price any model
# this table lacks. They never replace a table entry, since one rate cannot price
# a mix such as Opus and Haiku.
#
# Keys are the exact modelId values returned by `aws bedrock
# list-foundation-models`. AWS is inconsistent about whether the ID ends in
# "-v1" or a dated "-YYYYMMDD-v1:0" — we key on whatever is real, not on
# normalized forms. Models served by the newer Messages-API endpoint
# (bedrock-mantle) use a bare "anthropic.claude-<name>" ID with no suffix.
# Haiku 4.5 is reachable under both forms, so both are listed.
# Verified against us-west-2 on 2026-08-17. Entries added on 2026-09-05 were
# verified against the AWS model-card docs, not a live list-foundation-models
# call, so their IDs are documented rather than observed. The same goes for the
# Opus 5.5 and Sonnet 5.5 entries added on 2026-10-03.
#
# This is a case function, not an associative array. macOS ships bash 3.2 as
# /bin/bash, and bash 3.2 has no `declare -A`.
bedrock_price_table() {
    case "$1" in
        # Fable 5.2
        # Cache reads are 0.025x input ($0.20), like Fable 5.1. Rates checked on
        # 2026-11-25 against Anthropic's pricing page, not an AWS rate card.
        anthropic.claude-fable-5-2) echo "8.00 40.00 0.20 10.00" ;;
        # Fable 5.1
        # Input and output match Fable 5. The one price change is cache reads, cut
        # 75% from $1.00 to $0.25 — a 0.025x multiplier on input, against the 0.1x
        # every other Claude model uses. Cache writes stay at $12.50 for 5m.
        anthropic.claude-fable-5-1) echo "10.00 50.00 0.25 12.50" ;;
        # Fable 5
        anthropic.claude-fable-5) echo "10.00 50.00 1.00 12.50" ;;
        # Opus 5.5
        # Cache reads are 0.05x input ($0.20), half the usual 0.1x multiplier.
        anthropic.claude-opus-5-5) echo "4.00 20.00 0.20 5.00" ;;
        # Opus 5
        anthropic.claude-opus-5) echo "5.00 25.00 0.50 6.25" ;;
        # Opus 4.x
        anthropic.claude-opus-4-8) echo "5.00 25.00 0.50 6.25" ;;
        anthropic.claude-opus-4-7) echo "5.00 25.00 0.50 6.25" ;;
        anthropic.claude-opus-4-6-v1) echo "5.00 25.00 0.50 6.25" ;;
        anthropic.claude-opus-4-5-20251101-v1:0) echo "5.00 25.00 0.50 6.25" ;;
        anthropic.claude-opus-4-1-20250805-v1:0) echo "15.00 75.00 1.50 18.75" ;;
        anthropic.claude-opus-4-20250514-v1:0) echo "15.00 75.00 1.50 18.75" ;;
        # Sonnet 5.5
        # Cache reads are 0.05x input ($0.10) since 2026-10-07, half the prior rate.
        anthropic.claude-sonnet-5-5) echo "2.00 10.00 0.10 2.50" ;;
        # Sonnet 5
        # AWS listed $2/$10 as launch pricing through 2026-08-31. Anthropic has
        # since made $2/$10 the standard rate and cancelled the rise to $3/$15.
        # Checked 2026-10-03: AWS has not published a post-launch Bedrock rate.
        anthropic.claude-sonnet-5) echo "2.00 10.00 0.20 2.50" ;;
        # Sonnet 4.x
        anthropic.claude-sonnet-4-6) echo "3.00 15.00 0.30 3.75" ;;
        anthropic.claude-sonnet-4-5-20250929-v1:0) echo "3.00 15.00 0.30 3.75" ;;
        anthropic.claude-sonnet-4-20250514-v1:0) echo "3.00 15.00 0.30 3.75" ;;
        # Haiku 5.5
        # These are the rates for prompts up to 100K tokens. A longer prompt bills
        # the whole request at 5x. See bedrock_price_is_floor below.
        anthropic.claude-haiku-5-5) echo "0.10 0.50 0.01 0.125" ;;
        # Haiku 4.5
        anthropic.claude-haiku-4-5) echo "1.00 5.00 0.10 1.25" ;;
        anthropic.claude-haiku-4-5-20251001-v1:0) echo "1.00 5.00 0.10 1.25" ;;
        # Sonnet 3.7
        anthropic.claude-3-7-sonnet-20250219-v1:0) echo "3.00 15.00 0.30 3.75" ;;
        # Haiku 3.5
        anthropic.claude-3-5-haiku-20241022-v1:0) echo "0.80 4.00 0.08 1.00" ;;
        # Haiku 3
        anthropic.claude-3-haiku-20240307-v1:0) echo "0.25 1.25 0.03 0.30" ;;
        # Sonnet 3 (legacy)
        anthropic.claude-3-sonnet-20240229-v1:0) echo "3.00 15.00 0.30 3.75" ;;
        # Claude Mythos 5.1 and Mythos 5 are on Bedrock but omitted here. Both are
        # gated behind a dedicated access program, same reasoning as Daybreak below.

        # --- OpenAI GPT-6 / GPT-5.x ---
        #
        # The GPT-5.x rates come from each model's AWS model card, which publishes a
        # real price table. GPT-5.6 quotes Global CRIS, Geo CRIS, and In-Region rows.
        # The Global CRIS row is used here, matching the Claude entries above.
        #
        # A caveat this table cannot express: GPT-5.6 bills any request over 272K
        # input tokens at 2x every input rate and 1.5x the output rate, applied to
        # the whole request. Long sessions on its 1M window therefore read low here.
        #
        # GPT-6 Astra is the exception to the model-card sourcing above. It launched
        # 2026-09-03 and has no AWS model card and no Bedrock rate card yet, so the
        # rates below are OpenAI's own list prices standing in for Bedrock's. Treat
        # them as provisional and re-check once AWS publishes. The ID is real: the
        # openai/codex Bedrock catalog carries "openai.gpt-6-astra" for Mantle, plus
        # global. and us. Runtime variants. Astra applies the same 272K
        # long-context surcharge as GPT-5.6, so the caveat above holds here too.
        openai.gpt-6-astra) echo "10.00 50.00 1.00 12.50" ;;
        openai.gpt-5.6-sol) echo "5.00 30.00 0.50 6.25" ;;
        openai.gpt-5.6-terra) echo "2.00 12.00 0.20 2.50" ;;
        openai.gpt-5.6-luna) echo "0.20 1.20 0.02 0.25" ;;
        # GPT-5.5 and GPT-5.4 are In-Region only, so there is no global rate to use.
        # Their cache writes are free, so cache_write is 0.00 rather than omitted.
        # Both cap at 272K context, so no long-context surcharge applies.
        openai.gpt-5.5) echo "5.50 33.00 0.55 0.00" ;;
        openai.gpt-5.4) echo "2.75 16.50 0.275 0.00" ;;

        # --- OpenAI open-weight ---
        #
        # Bedrock lists no prompt caching for these, so the cache fields are omitted.
        # Each has two IDs. The dated "-1:0" form is the bedrock-runtime ID and the
        # bare form is the bedrock-mantle ID. Both are listed.
        # GovCloud CRIS IDs are deliberately absent, since GovCloud prices differ.
        # These model cards carry no price table. The rates below come from the
        # pricing page and model directories instead. Treat them as approximate.
        openai.gpt-oss-120b) echo "0.15 0.60" ;;
        openai.gpt-oss-120b-1:0) echo "0.15 0.60" ;;
        openai.gpt-oss-20b) echo "0.07 0.30" ;;
        openai.gpt-oss-20b-1:0) echo "0.07 0.30" ;;
        # gpt-oss-safeguard-120b and -20b are omitted. Their model cards carry no
        # price table either, and no reliable rate was found elsewhere.
        # The Daybreak cyber models are omitted too. They need Trusted Access enrollment.

        # --- Moonshot AI (Kimi) ---
        #
        # Bedrock carries exactly two Kimi models. Their model cards list no prompt
        # caching, so the cache fields are omitted.
        #
        # Both are In-Region only — neither offers a Geo or Global CRIS profile.
        # There is therefore no single global rate to key on, and the published
        # per-region rates genuinely differ. us-east-1 is used below. Higher-cost
        # regions run about 20% above it, so costs there read low.
        #
        # Kimi K2 Thinking uses a different vendor prefix per endpoint:
        # "moonshot." on bedrock-runtime and "moonshotai." on bedrock-mantle.
        # That is not a typo. Both are listed, same as the gpt-oss pairs above.
        # K2.5 uses "moonshotai." on both endpoints.
        moonshotai.kimi-k2.5) echo "0.60 3.00" ;;
        moonshot.kimi-k2-thinking) echo "0.60 2.50" ;;
        moonshotai.kimi-k2-thinking) echo "0.60 2.50" ;;
        # Kimi K3 is deliberately absent — it is not on Bedrock. Moonshot released
        # it 2026-07-27, but AWS has listed no preview and announced no timeline.
        # Add it here once it lands. There is no "K2.8" model to add: the 2.8
        # figure is K3's parameter count in trillions, not a version number.
        *) return 1 ;;
    esac
}

# Succeeds for models whose table price is the cheapest of several tiers, so their
# cost is only a lower bound.
#
# Haiku 5.5 bills a whole request at 5x once its prompt passes 100K tokens.
# CloudWatch gives only hourly sums, so the tier of each request is lost.
bedrock_price_is_floor() {
    case "$1" in
        anthropic.claude-haiku-5-5) return 0 ;;
        *) return 1 ;;
    esac
}

# --- Helper Functions ---

hash_string() {
    printf '%s' "$1" | md5 -q 2>/dev/null || printf '%s' "$1" | md5sum 2>/dev/null | cut -d' ' -f1
}

# Run a command in the background, unless a run holding the same lock is still
# going. The lock is a directory because mkdir is atomic, so concurrent
# sessions cannot both take it. Returns 1 when another run holds the lock.
#
# The lock holds the job's PID. A lock whose job has exited is taken over at
# once. A live job keeps its lock, so a job stuck on a hung dependency is not
# joined by a new stuck job every fetch interval. Past 600s the lock is taken
# over even from a live PID, which may by then belong to an unrelated process.
# A lock with no PID yet is being set up, unless it is older than 60s.
#
# The job gets no stdin, stdout, or stderr. A job that inherited stdout would
# hold it open, and a reader waits for it to close. That covers both a $(...)
# around the caller and Claude Code reading the line, so the line would wait
# for the job to finish.
run_in_background() {
    local lock="$1"
    shift
    if ! mkdir "$lock" 2>/dev/null; then
        local lk_mtime lk_age lk_pid
        lk_mtime=$(stat -c %Y "$lock" 2>/dev/null || stat -f %m "$lock" 2>/dev/null)
        lk_age=$(( $(date +%s) - ${lk_mtime:-0} ))
        lk_pid=$(cat "$lock/pid" 2>/dev/null)
        if [ -n "$lk_pid" ]; then
            kill -0 "$lk_pid" 2>/dev/null && [ "$lk_age" -le 600 ] && return 1
        else
            [ "$lk_age" -le 60 ] && return 1
        fi
        rm -rf "$lock"
        mkdir "$lock" 2>/dev/null || return 1
    fi
    # A job that ends at once has already removed the lock, so this write can fail
    ( "$@"; rm -rf "$lock" ) </dev/null >/dev/null 2>&1 &
    { echo "$!" > "$lock/pid"; } 2>/dev/null
    disown 2>/dev/null
    return 0
}

# Run a command, killing it after a number of seconds. Prints the command's
# output, and returns its status, or 137 when it was killed. macOS has no
# timeout(1).
#
# The watchdog's own output goes nowhere, so a $(...) around the caller returns
# as soon as the command does instead of waiting out the sleep.
run_with_timeout() {
    local secs="$1"
    shift
    "$@" &
    local pid=$!
    ( sleep "$secs"; kill -9 "$pid" ) </dev/null >/dev/null 2>&1 &
    local watchdog=$!
    wait "$pid"
    local status=$?
    kill "$watchdog" 2>/dev/null
    return "$status"
}

# Print the name of the keychain entry that holds the session's login.
#
# Claude Code gives each custom CLAUDE_CONFIG_DIR its own entry, named with a hash of the path in composed Unicode
# form. The docs say the entry is per directory, but not how it is named. The name was read from the arguments Claude
# Code 2.1.351 passes to `security`. If a later version names it differently, the entry is not found. The read
# never falls back to another directory's login.
keychain_entry() {
    local entry="Claude Code-credentials"
    if [ -n "$CLAUDE_CONFIG_DIR" ]; then
        local composed
        composed=$(printf '%s' "$CLAUDE_CONFIG_DIR" | iconv -f UTF-8-MAC -t UTF-8 2>/dev/null)
        entry+="-$(printf '%s' "${composed:-$CLAUDE_CONFIG_DIR}" | shasum -a 256 2>/dev/null | cut -c1-8)"
    fi
    echo "$entry"
}

# Print the session's OAuth token, or nothing when there is none. Claude Code keeps the login in the keychain on
# macOS, and in .credentials.json elsewhere.
get_oauth_token() {
    if [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ]; then
        echo "$CLAUDE_CODE_OAUTH_TOKEN"
        return 0
    fi

    if command -v security >/dev/null 2>&1; then
        local blob status token
        # A keychain service that stops answering hangs this read forever, so it is capped
        blob=$(run_with_timeout 3 security find-generic-password -s "$(keychain_entry)" -w 2>/dev/null)
        status=$?

        # A killed read does not say whether the keychain holds the login, so the file may be a leftover from another
        # account. Its quota would be recorded under the current one.
        [ "$status" -eq 137 ] && return 0

        token=$(echo "$blob" | jq -r '.claudeAiOauth.accessToken // empty' 2>/dev/null)
        if [ -n "$token" ]; then
            echo "$token"
            return 0
        fi
    fi

    # macOS also writes this file when the keychain refuses the login, such as when it is locked over SSH.
    #
    # A locked keychain may still hold a newer login than the file, so this can be an old login. It is used anyway,
    # since the file is where a login made while locked goes. An expired token only fails the fetch.
    local cred_file="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/.credentials.json"
    if [ -r "$cred_file" ]; then
        jq -r '.claudeAiOauth.accessToken // empty' "$cred_file" 2>/dev/null
    fi
}

# Print the account UUID the usage quota belongs to, then its organization UUID, on one line. Print nothing when the
# account cannot be trusted. The organization is empty when the file lacks it.
#
# The IDs come from ~/.claude.json, which names the account behind the default directory's login, whether that is in
# the keychain or in .credentials.json. A token from CLAUDE_CODE_OAUTH_TOKEN may belong to another account, and a
# custom CLAUDE_CONFIG_DIR may keep its own account file, so neither borrows the IDs. An ID
# that is not a plain UUID never reaches a file name or a query.
usage_account_id() {
    [ -z "$CLAUDE_CODE_OAUTH_TOKEN" ] && [ -z "$CLAUDE_CONFIG_DIR" ] || return 0
    local id org
    # The separator is not whitespace, so an empty account stays empty instead of taking the organization's ID
    IFS='|' read -r id org <<< "$(jq -r \
        '[.oauthAccount.accountUuid // "", .oauthAccount.organizationUuid // ""] | map(tostring) | join("|")' \
        "$HOME/.claude.json" 2>/dev/null)"
    case "$id" in
        "" | *[!0-9a-fA-F-]*) return 0 ;;
    esac
    case "$org" in
        *[!0-9a-fA-F-]*) org="" ;;
    esac
    echo "$id $org"
}

# Prints nothing for an empty or null input. GNU date would read an empty string as today's midnight.
iso_to_epoch() {
    local iso_str="$1"
    [ -n "$iso_str" ] && [ "$iso_str" != "null" ] || return 1

    # Try GNU date first
    local epoch
    epoch=$(date -d "${iso_str}" +%s 2>/dev/null)
    if [ -n "$epoch" ]; then
        echo "$epoch"
        return 0
    fi

    # macOS date fallback
    local stripped="${iso_str%%.*}"
    stripped="${stripped%%Z}"
    stripped="${stripped%%+*}"
    stripped="${stripped%%-[0-9][0-9]:[0-9][0-9]}"

    if [[ "$iso_str" == *"Z"* ]] || [[ "$iso_str" == *"+00:00"* ]] || [[ "$iso_str" == *"-00:00"* ]]; then
        epoch=$(env TZ=UTC date -j -f "%Y-%m-%dT%H:%M:%S" "$stripped" +%s 2>/dev/null)
    else
        epoch=$(date -j -f "%Y-%m-%dT%H:%M:%S" "$stripped" +%s 2>/dev/null)
    fi

    if [ -n "$epoch" ]; then
        echo "$epoch"
        return 0
    fi

    return 1
}

format_reset_epoch() {
    local epoch="$1"
    local style="$2"
    [ -z "$epoch" ] && return

    local result=""
    case "$style" in
        time)
            result=$(date -j -r "$epoch" +"%H:%M" 2>/dev/null)
            [ -z "$result" ] && result=$(date -d "@$epoch" +"%H:%M" 2>/dev/null)
            ;;
        date)
            result=$(date -j -r "$epoch" +"%b-%d" 2>/dev/null | tr '[:upper:]' '[:lower:]')
            [ -z "$result" ] && result=$(date -d "@$epoch" +"%b-%d" 2>/dev/null | tr '[:upper:]' '[:lower:]')
            ;;
    esac
    printf "%s" "$result"
}

resolve_bedrock_arn() {
    local arn="$1"

    # Extract region and resource type from the ARN
    # Format: arn:aws:bedrock:<region>:<account>:<resource-type>/<resource-id>
    local region resource_type resource_id
    region=$(echo "$arn" | cut -d: -f4)
    resource_type=$(echo "$arn" | cut -d: -f6 | cut -d/ -f1)
    resource_id=$(echo "$arn" | cut -d/ -f2)

    # For foundation-model ARNs, the resource ID is already a readable model name
    if [ "$resource_type" = "foundation-model" ]; then
        echo "$resource_id"
        return 0
    fi

    # For inference profiles, try to resolve via AWS CLI with caching
    if [ "$resource_type" = "application-inference-profile" ] || [ "$resource_type" = "inference-profile" ]; then
        local profile_cache="${cache_dir}/bedrock-profile-${resource_id}.txt"

        # Check cache first (cache for 1 hour)
        if [ -f "$profile_cache" ]; then
            local pc_mtime pc_age
            pc_mtime=$(stat -c %Y "$profile_cache" 2>/dev/null || stat -f %m "$profile_cache" 2>/dev/null)
            pc_age=$(( $(date +%s) - pc_mtime ))
            if [ "$pc_age" -lt 3600 ]; then
                cat "$profile_cache"
                return 0
            fi
        fi

        # Try AWS CLI
        if command -v aws >/dev/null 2>&1; then
            local profile_name
            profile_name=$(aws bedrock get-inference-profile \
                --inference-profile-identifier "$arn" \
                --region "$region" \
                --query 'inferenceProfileName' \
                --output text 2>/dev/null)
            if [ -n "$profile_name" ] && [ "$profile_name" != "None" ]; then
                # Rename a finished file over the cache. An in-place write would show a concurrent reader an empty
                # file with a fresh mtime, which it takes as a cache hit.
                echo "$profile_name" > "${profile_cache}.$$"
                mv -f "${profile_cache}.$$" "$profile_cache"
                echo "$profile_name"
                return 0
            fi
        fi

        # Fallback: short profile ID
        echo "bedrock:${resource_id:0:12}"
        return 0
    fi

    # Unknown resource type: just show the tail
    echo "bedrock:${resource_id}"
}

usage_bar_color() {
    local pct=$1
    if [ "$pct" -gt 95 ]; then
        printf "%s" "$FG_RED"
    elif [ "$pct" -gt 80 ]; then
        printf "%s" "$FG_YELLOW"
    else
        printf "%s" "$FG_GREEN"
    fi
}

# The bar takes its severity color from the percentage, unless a color is given.
build_usage_bar() {
    local pct=$1
    local bar_width=5
    [ "$pct" -lt 0 ] 2>/dev/null && pct=0
    [ "$pct" -gt 100 ] 2>/dev/null && pct=100

    local filled=$(( pct * bar_width / 100 ))
    local empty=$(( bar_width - filled ))
    local bar_color="${2:-$(usage_bar_color "$pct")}"

    local filled_str="" empty_str=""
    for ((i=0; i<filled; i++)); do filled_str+="█"; done
    for ((i=0; i<empty; i++)); do empty_str+="░"; done

    printf "%s" "${bar_color}${filled_str}${RESET}${DIM}${empty_str}${RESET}"
}

format_tokens() {
    local count="$1"
    [ -z "$count" ] || [ "$count" = "null" ] && { echo "0"; return; }
    # Truncate any decimal (CloudWatch can return floats)
    count=${count%%.*}
    if [ "$count" -ge 1000000000 ] 2>/dev/null; then
        awk "BEGIN {printf \"%.1fB\", $count/1000000000}"
    elif [ "$count" -ge 1000000 ] 2>/dev/null; then
        awk "BEGIN {printf \"%.1fM\", $count/1000000}"
    elif [ "$count" -ge 1000 ] 2>/dev/null; then
        awk "BEGIN {printf \"%.1fK\", $count/1000}"
    else
        echo "$count"
    fi
}

get_date_offset() {
    # Uses local time. CloudWatch is fetched hourly and bucketed by local date
    # in jq using the offset from get_local_tz_offset_seconds().
    local days="$1"
    if [ "$days" -ge 0 ] 2>/dev/null; then
        date -v+${days}d +%Y-%m-%d 2>/dev/null || date -d "+${days} days" +%Y-%m-%d 2>/dev/null
    else
        local abs=$(( -days ))
        date -v-${abs}d +%Y-%m-%d 2>/dev/null || date -d "${abs} days ago" +%Y-%m-%d 2>/dev/null
    fi
}

# Seconds offset from UTC for local time (e.g., PDT → -25200).
# Used to convert CloudWatch UTC timestamps into local-date bucket keys.
get_local_tz_offset_seconds() {
    local off
    off=$(date +%z 2>/dev/null)
    [ -z "$off" ] && { echo 0; return; }
    # Format is ±HHMM
    local sign="${off:0:1}"
    local hh="${off:1:2}"
    local mm="${off:3:2}"
    # Strip leading zeros to avoid octal interpretation
    hh=$((10#$hh))
    mm=$((10#$mm))
    local total=$(( hh * 3600 + mm * 60 ))
    if [ "$sign" = "-" ]; then
        echo "-$total"
    else
        echo "$total"
    fi
}

get_bedrock_foundation_model() {
    local arn="$1"
    local region resource_type resource_id
    region=$(echo "$arn" | cut -d: -f4)
    resource_type=$(echo "$arn" | cut -d: -f6 | cut -d/ -f1)
    resource_id=$(echo "$arn" | cut -d/ -f2)

    # For foundation-model ARNs, the resource ID is already the model name
    if [ "$resource_type" = "foundation-model" ]; then
        echo "$resource_id"
        return 0
    fi

    # For inference profiles, resolve to the underlying foundation model
    local model_cache="${cache_dir}/bedrock-model-${resource_id}.txt"
    if [ -f "$model_cache" ]; then
        local mc_mtime mc_age
        mc_mtime=$(stat -c %Y "$model_cache" 2>/dev/null || stat -f %m "$model_cache" 2>/dev/null)
        mc_age=$(( $(date +%s) - mc_mtime ))
        if [ "$mc_age" -lt 3600 ]; then
            cat "$model_cache"
            return 0
        fi
    fi

    if command -v aws >/dev/null 2>&1; then
        local foundation_model
        foundation_model=$(aws bedrock get-inference-profile \
            --inference-profile-identifier "$arn" \
            --region "$region" \
            --query 'models[0].modelArn' \
            --output text 2>/dev/null)
        if [ -n "$foundation_model" ] && [ "$foundation_model" != "None" ]; then
            # Extract model ID from foundation model ARN
            local fm_id
            fm_id=$(echo "$foundation_model" | cut -d/ -f2)
            if [ -n "$fm_id" ]; then
                # Replaced by rename, like the profile cache
                echo "$fm_id" > "${model_cache}.$$"
                mv -f "${model_cache}.$$" "$model_cache"
                echo "$fm_id"
                return 0
            fi
        fi
    fi

    echo ""
}

bedrock_default_region() {
    echo "${AWS_REGION:-$AWS_DEFAULT_REGION}"
}

# A model here is an ARN or a bare model ID. These three map one to what
# CloudWatch and the price table need.
bedrock_region_of() {
    case "$1" in
        arn:aws:bedrock:*) echo "$1" | cut -d: -f4 ;;
        *) bedrock_default_region ;;
    esac
}

# CloudWatch's ModelId dimension: the resource ID of an ARN, or a bare ID as is
bedrock_dimension_of() {
    case "$1" in
        arn:aws:bedrock:*) echo "${1##*/}" ;;
        *) echo "$1" ;;
    esac
}

# The account an ARN names, or nothing. Foundation-model ARNs and bare IDs name none.
bedrock_arn_account_of() {
    case "$1" in
        arn:aws:bedrock:*) echo "$1" | cut -d: -f5 ;;
    esac
}

bedrock_foundation_of() {
    case "$1" in
        arn:aws:bedrock:*) get_bedrock_foundation_model "$1" ;;
        *) echo "$1" ;;
    esac
}

# Print the price-table key for a foundation model. A cross-region profile ID
# such as "us.anthropic.claude-haiku-4-5" falls back to the ID under its geo
# prefix. Fails when the table has neither.
bedrock_price_key() {
    local fm="$1"
    [ -n "$fm" ] || return 1
    if bedrock_price_table "$fm" >/dev/null; then
        echo "$fm"
        return 0
    fi
    if [ "${fm#*.}" != "$fm" ] && bedrock_price_table "${fm#*.}" >/dev/null; then
        echo "${fm#*.}"
        return 0
    fi
    return 1
}

# Print each Bedrock model this session may call, one per line, sorted and
# without duplicates.
#
# Claude Code sends subagents and background work to the ANTHROPIC_DEFAULT_*
# models, so the session's own model is only part of the spend. An ARN always
# counts. A bare ID such as "global.anthropic.claude-haiku-4-5" counts only in a
# Bedrock session with a region to query. Aliases such as "opus" have no dot and
# are skipped, since they resolve to one of the other variables.
bedrock_model_set() {
    local m
    for m in "$@" "$ANTHROPIC_MODEL" "$ANTHROPIC_DEFAULT_FABLE_MODEL" \
        "$ANTHROPIC_DEFAULT_OPUS_MODEL" "$ANTHROPIC_DEFAULT_SONNET_MODEL" \
        "$ANTHROPIC_DEFAULT_HAIKU_MODEL" "$CLAUDE_CODE_SUBAGENT_MODEL" \
        "$ANTHROPIC_SMALL_FAST_MODEL"; do
        # A context-size suffix such as "[1m]" is not part of the model ID
        m="${m%\[*\]}"
        case "$m" in
            arn:aws:bedrock:*) ;;
            "" | *[[:space:]/]*) continue ;;
            *.*) { $bedrock_env && [ -n "$(bedrock_default_region)" ]; } || continue ;;
            *) continue ;;
        esac
        printf '%s\n' "$m"
    done | sort -u
}

epoch_to_utc_iso() {
    date -u -r "$1" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null
}

# Print the AWS account the CloudWatch calls read, or nothing when it cannot be told. CloudWatch metrics belong to the
# caller's account, so that is the account a history row is credited to.
bedrock_caller_account() {
    local account
    account=$(run_with_timeout 10 aws sts get-caller-identity --query Account --output text 2>/dev/null)
    [[ "$account" =~ ^[0-9]{12}$ ]] && echo "$account"
}

# Print the hour a backfilling fetch should start from, as epoch seconds. That is the earliest hour any of the models
# has not been fetched through, and never before CloudWatch's hourly retention. A model never fetched that far back
# starts at the retention limit. Prints nothing when the database belongs to a newer writer, since nothing would be
# recorded.
bedrock_history_start() {
    local account="$1" models_json="$2" now="$3"
    local floor=$(( (now - bedrock_backfill_seconds) / 3600 * 3600 ))
    if [ ! -f "$bedrock_history_db" ]; then
        echo "$floor"
        return 0
    fi

    local version
    version=$(sqlite3 -cmd ".timeout 5000" "$bedrock_history_db" "PRAGMA user_version;" 2>/dev/null) || return 0
    [ "$version" = "0" ] || [ "$version" = "1" ] || return 0

    local keys from
    keys=$(echo "$models_json" | jq -r --arg q "'" '
        def lit: $q + gsub($q; $q + $q) + $q;
        map("(" + (.region | lit) + ", " + (.dimension | lit) + ")") | join(", ")')
    [ -n "$keys" ] || return 0

    from=$(sqlite3 -cmd ".timeout 5000" "$bedrock_history_db" 2>/dev/null <<SQL
WITH k (region, model_id) AS (VALUES $keys)
SELECT max($floor, min(coalesce((
    SELECT s.fetched_through FROM series s
    WHERE s.aws_account = '$account' AND s.region = k.region AND s.model_id = k.model_id AND s.backfilled = 1
), $floor))) FROM k;
SQL
)
    echo "${from:-$floor}"
}

# Record a fetch's hourly token counts in the Bedrock history database, one row per account, region, model, and hour.
# A later fetch of the same hour replaces its row, so an hour CloudWatch was still filling in ends up complete. Only
# the statusline writes the database. quota_history.py reads it.
#
# A row is credited to the caller's account, since that is whose CloudWatch the numbers came from. arn_account keeps
# the account the model's ARN names. When the two differ, the numbers may not describe the session's usage: AWS does
# not document which account receives the metrics when one account invokes another's profile.
#
# The series table remembers, per model, the hour it has been fetched through, and whether a fetch ever reached the
# retention limit. A fetch extends that mark only when it started at or before it. A short fetch after a long gap
# leaves the mark alone, so the next backfilling fetch still covers the gap.
#
# Schema version 1 is the only one this script writes, and a later version is left alone, like record_usage(). A
# missing sqlite3 CLI records nothing.
record_bedrock_hours() {
    local account="$1" rows_file="$2" fetch_start="$3" through="$4" backfilled="$5"
    command -v sqlite3 >/dev/null 2>&1 || return 0
    mkdir -p "$history_dir" 2>/dev/null || return 0

    local version
    version=$(sqlite3 -cmd ".timeout 5000" "$bedrock_history_db" "PRAGMA user_version;" 2>/dev/null) || return 0
    [ "$version" = "0" ] || [ "$version" = "1" ] || return 0

    local now raw
    now=$(date +%s)
    raw="'${rows_file//\'/\'\'}'"

    # An INSERT from a SELECT needs a WHERE before ON CONFLICT, or SQLite reads the ON as a join condition
    sqlite3 -cmd ".timeout 5000" "$bedrock_history_db" >/dev/null 2>&1 <<SQL
PRAGMA journal_mode = WAL;
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS hours (
    aws_account TEXT NOT NULL,
    region TEXT NOT NULL,
    model_id TEXT NOT NULL,
    hour_start INTEGER NOT NULL,
    foundation_model TEXT,
    arn_account TEXT,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    input_price REAL,
    output_price REAL,
    cache_read_price REAL,
    cache_write_price REAL,
    price_is_floor INTEGER NOT NULL,
    recorded_at INTEGER NOT NULL,
    PRIMARY KEY (aws_account, region, model_id, hour_start)
);
CREATE TABLE IF NOT EXISTS series (
    aws_account TEXT NOT NULL,
    region TEXT NOT NULL,
    model_id TEXT NOT NULL,
    fetched_through INTEGER NOT NULL,
    backfilled INTEGER NOT NULL,
    PRIMARY KEY (aws_account, region, model_id)
);
PRAGMA user_version = 1;

INSERT INTO hours (
    aws_account, region, model_id, hour_start, foundation_model, arn_account,
    input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
    input_price, output_price, cache_read_price, cache_write_price, price_is_floor, recorded_at
)
SELECT '$account',
    json_extract(h.value, '$.region'), json_extract(h.value, '$.model_id'), json_extract(h.value, '$.hour_start'),
    json_extract(h.value, '$.foundation_model'), json_extract(h.value, '$.arn_account'),
    json_extract(h.value, '$.input_tokens'), json_extract(h.value, '$.output_tokens'),
    json_extract(h.value, '$.cache_read_tokens'), json_extract(h.value, '$.cache_write_tokens'),
    json_extract(h.value, '$.input_price'), json_extract(h.value, '$.output_price'),
    json_extract(h.value, '$.cache_read_price'), json_extract(h.value, '$.cache_write_price'),
    json_extract(h.value, '$.price_is_floor'), $now
FROM (SELECT CAST(readfile($raw) AS TEXT) AS r) AS f, json_each(f.r, '$.hours') AS h
WHERE json_valid(f.r)
ON CONFLICT (aws_account, region, model_id, hour_start) DO UPDATE SET
    foundation_model = excluded.foundation_model,
    arn_account = excluded.arn_account,
    input_tokens = excluded.input_tokens,
    output_tokens = excluded.output_tokens,
    cache_read_tokens = excluded.cache_read_tokens,
    cache_write_tokens = excluded.cache_write_tokens,
    input_price = excluded.input_price,
    output_price = excluded.output_price,
    cache_read_price = excluded.cache_read_price,
    cache_write_price = excluded.cache_write_price,
    price_is_floor = excluded.price_is_floor,
    recorded_at = excluded.recorded_at;

INSERT INTO series (aws_account, region, model_id, fetched_through, backfilled)
SELECT '$account', json_extract(s.value, '$.region'), json_extract(s.value, '$.model_id'), $through, $backfilled
FROM (SELECT CAST(readfile($raw) AS TEXT) AS r) AS f, json_each(f.r, '$.series') AS s
WHERE json_valid(f.r)
ON CONFLICT (aws_account, region, model_id) DO UPDATE SET
    fetched_through = CASE WHEN excluded.backfilled = 1 OR $fetch_start <= series.fetched_through
        THEN max(series.fetched_through, excluded.fetched_through) ELSE series.fetched_through END,
    backfilled = max(series.backfilled, excluded.backfilled);
COMMIT;
SQL
}

# Fetch hourly token counts for a set of Bedrock models. Sum them, and their
# costs, into today / 2-day / 7-day windows, and write the result to the cache.
#
# Each model is priced on its own. A window's cost_partial is true when its cost
# is only a lower bound: a model with tokens in it has no price, or its price is
# the cheapest tier. A failed CloudWatch call writes nothing, so a cache never
# holds totals missing a region.
#
# Every fetch also records its hours in the Bedrock history. With backfill true, it
# starts early enough to cover every hour the history has not fetched yet. The
# foreground fetch passes false, so a first run never waits on a long backfill.
fetch_bedrock_usage() {
    local composite_cache="$1" backfill="$2"
    shift 2

    local today yesterday seven_days_ago
    today=$(get_date_offset 0)
    yesterday=$(get_date_offset -1)
    seven_days_ago=$(get_date_offset -6)

    # CloudWatch aggregates by UTC-aligned buckets when Period=86400, which
    # causes today's usage to land in yesterday's bucket for negative-offset
    # timezones (e.g., PDT). Fetch hourly instead and bucket by local date in
    # jq below.
    #
    # Widen the range by 1 day on each side so local-day windows that straddle
    # UTC midnight are fully covered.
    local tz_offset
    tz_offset=$(get_local_tz_offset_seconds)

    local range_start range_end start_iso
    range_start=$(get_date_offset -7)
    range_end=$(get_date_offset 2)
    start_iso="${range_start}T00:00:00Z"

    local models_tsv="" i=0 m fm key prices floor
    for m in "$@"; do
        fm=$(bedrock_foundation_of "$m")
        prices=""
        floor=false
        if key=$(bedrock_price_key "$fm"); then
            prices=$(bedrock_price_table "$key")
            bedrock_price_is_floor "$key" && floor=true
        elif [ -n "$BEDROCK_INPUT_PRICE_PER_MTOK" ] && [ -n "$BEDROCK_OUTPUT_PRICE_PER_MTOK" ]; then
            prices="$BEDROCK_INPUT_PRICE_PER_MTOK $BEDROCK_OUTPUT_PRICE_PER_MTOK"
        fi
        models_tsv+="${i}"$'\t'"${m}"$'\t'"$(bedrock_region_of "$m")"$'\t'"$(bedrock_dimension_of "$m")"
        models_tsv+=$'\t'"${fm}"$'\t'"${prices}"$'\t'"${floor}"$'\t'"$(bedrock_arn_account_of "$m")"$'\n'
        i=$(( i + 1 ))
    done

    local models_json
    models_json=$(printf '%s' "$models_tsv" | jq -R -s -c '
        [split("\n")[] | select(length > 0) | split("\t")
         | {idx: .[0], id: .[1], region: .[2], dimension: .[3],
            foundation_model: (if .[4] == "" then null else .[4] end),
            price: (if .[5] == "" then null else (.[5] | split(" ") | map(tonumber)) end),
            price_is_floor: (.[6] == "true"),
            arn_account: (if (.[7] // "") == "" then null else .[7] end)}]') || return 1

    # The history needs the account the calls read. Without one, or without sqlite3, nothing is recorded and the
    # fetch keeps its usual range.
    local account="" now fetch_start from backfilled=0
    now=$(date +%s)
    fetch_start=$(iso_to_epoch "$start_iso")
    if [ -n "$fetch_start" ] && command -v sqlite3 >/dev/null 2>&1; then
        account=$(bedrock_caller_account)
    fi
    if [ -n "$account" ] && [ "$backfill" = true ]; then
        from=$(bedrock_history_start "$account" "$models_json" "$now")
        if [ -n "$from" ] && [ "$from" -lt "$fetch_start" ]; then
            fetch_start=$from
            start_iso=$(epoch_to_utc_iso "$from")
        fi
    fi
    [ -n "$account" ] && [ "$fetch_start" -le $(( now - bedrock_backfill_seconds )) ] && backfilled=1

    # One CloudWatch call per region, since a call reads a single region. The CLI
    # pages a long range on its own, so one query's series can span several results.
    local regions region queries response results="[]"
    regions=$(echo "$models_json" | jq -r '[.[].region] | unique[]')
    while IFS= read -r region; do
        [ -n "$region" ] || continue
        queries=$(echo "$models_json" | jq -c --arg region "$region" '
            [.[] | select(.region == $region) | .idx as $i | .dimension as $dim
             | {in: "InputTokenCount", out: "OutputTokenCount",
                cr: "CacheReadInputTokenCount", cw: "CacheWriteInputTokenCount"}
             | to_entries[]
             | {Id: "m\($i)_\(.key)",
                MetricStat: {
                    Metric: {Namespace: "AWS/Bedrock", MetricName: .value,
                             Dimensions: [{Name: "ModelId", Value: $dim}]},
                    Period: 3600, Stat: "Sum"}}]')

        # Force UTC output so the timestamps we hand to jq are unambiguous
        # (jq's fromdateiso8601 requires trailing Z, not ±HH:MM).
        response=$(TZ=UTC aws cloudwatch get-metric-data \
            --region "$region" \
            --start-time "$start_iso" \
            --end-time "${range_end}T00:00:00Z" \
            --metric-data-queries "$queries" \
            --output json 2>/dev/null)
        echo "$response" | jq -e '.MetricDataResults' >/dev/null 2>&1 || return 1
        results=$(jq -c -n --argjson a "$results" --argjson b "$response" '$a + $b.MetricDataResults')
    done <<< "$regions"

    if [ -n "$account" ]; then
        local rows_file="${composite_cache}.hours.$$"
        if jq -c -n --argjson results "$results" --argjson models "$models_json" '
            def series($id):
                ($results | map(select(.Id == $id)))
                | {Timestamps: (map(.Timestamps) | add // []), Values: (map(.Values) | add // [])};

            {
                series: ([$models[] | {region, model_id: .dimension}] | unique),
                hours: [$models[] | . as $m
                    | reduce (["in", "out", "cr", "cw"][] as $k
                              | series("m\($m.idx)_\($k)") as $s
                              | range($s.Timestamps | length) as $i
                              | [$k, ($s.Timestamps[$i] | sub("\\+00:00$"; "Z") | fromdateiso8601 | tostring),
                                 $s.Values[$i]])
                        as $t ({}; .[$t[1]][$t[0]] = $t[2])
                    | to_entries[]
                    | {region: $m.region, model_id: $m.dimension, foundation_model: $m.foundation_model,
                       arn_account: $m.arn_account,
                       hour_start: (.key | tonumber),
                       input_tokens: (.value.in // 0 | floor), output_tokens: (.value.out // 0 | floor),
                       cache_read_tokens: (.value.cr // 0 | floor), cache_write_tokens: (.value.cw // 0 | floor),
                       input_price: ($m.price // [])[0], output_price: ($m.price // [])[1],
                       cache_read_price: ($m.price // [])[2], cache_write_price: ($m.price // [])[3],
                       price_is_floor: (if $m.price_is_floor then 1 else 0 end)}]
            }' > "$rows_file" 2>/dev/null; then
            record_bedrock_hours "$account" "$rows_file" "$fetch_start" $(( now / 3600 * 3600 )) "$backfilled"
        fi
        rm -f "$rows_file"
    fi

    local result
    result=$(jq -n --argjson results "$results" --argjson models "$models_json" \
        --arg today "$today" --arg yesterday "$yesterday" --arg week_start "$seven_days_ago" \
        --argjson tz_offset "$tz_offset" '
        # Convert an hourly CloudWatch timestamp (UTC, "...Z" or "...+00:00")
        # to a local-date string ("YYYY-MM-DD") by shifting by $tz_offset.
        def to_local_date($ts):
            ($ts | sub("\\+00:00$"; "Z"))
            | fromdateiso8601
            | . + $tz_offset
            | strftime("%Y-%m-%d");

        def series($id):
            ($results | map(select(.Id == $id)))
            | {Timestamps: (map(.Timestamps) | add // []), Values: (map(.Values) | add // [])};

        # Build a local-date -> summed-value map for a series.
        # Multiple hourly buckets may share the same local date, so we add.
        #
        # $s is bound as a value. A filter argument would be re-evaluated inside
        # reduce, where . is the accumulator rather than the model.
        def bucket($s):
            reduce range($s.Timestamps | length) as $i ({};
                (to_local_date($s.Timestamps[$i])) as $d
                | .[$d] = ((.[$d] // 0) + $s.Values[$i]));

        def sum_range($start; $end):
            [to_entries[] | select(.key >= $start and .key <= $end) | .value] | add // 0;

        [$models[] | . + {maps: {
            in: bucket(series("m\(.idx)_in")),
            out: bucket(series("m\(.idx)_out")),
            cr: bucket(series("m\(.idx)_cr")),
            cw: bucket(series("m\(.idx)_cw"))
        }}] as $per_model |

        def window($start; $end):
            [$per_model[] | {
                price, price_is_floor,
                in: (.maps.in | sum_range($start; $end)),
                out: (.maps.out | sum_range($start; $end)),
                cr: (.maps.cr | sum_range($start; $end)),
                cw: (.maps.cw | sum_range($start; $end))
            }]
            | {
                input_tokens: (map(.in) | add // 0 | floor),
                output_tokens: (map(.out) | add // 0 | floor),
                cache_read_tokens: (map(.cr) | add // 0 | floor),
                cache_write_tokens: (map(.cw) | add // 0 | floor),
                cost: (if any(.[]; .price != null) then
                    [.[] | select(.price != null)
                     | ( .in * .price[0] + .out * .price[1]
                       + .cr * (.price[2] // 0) + .cw * (.price[3] // 0)) / 1000000]
                    | add | . * 100 | round | . / 100 | tostring
                  else null end),
                cost_partial: any(.[]; (.in + .out + .cr + .cw) > 0
                                       and (.price == null or .price_is_floor))
              };

        {
            today: window($today; $today),
            two_day: window($yesterday; $today),
            seven_day: window($week_start; $today),
            models: ($models | map(del(.idx))),
            fetched_at: (now | todate)
        }
    ' 2>/dev/null)

    # Write to a temp file and rename, so a reader never sees a partial file
    if [ -n "$result" ] && echo "$result" | jq -e '.today' >/dev/null 2>&1; then
        echo "$result" > "${composite_cache}.$$"
        mv -f "${composite_cache}.$$" "$composite_cache"
    fi
}

# Print the composite usage for a set of models. The cache is keyed on the set,
# so changing a model variable starts a fresh cache instead of mixing totals.
get_bedrock_usage() {
    local key
    key=$(hash_string "$(printf '%s\n' "$@")")

    local composite_cache="${cache_dir}/bedrock-usage-${key}.json"
    local lock_file="${cache_dir}/bedrock-usage-${key}.lock"

    # Check composite cache
    if [ -f "$composite_cache" ]; then
        local cc_mtime cc_age
        cc_mtime=$(stat -c %Y "$composite_cache" 2>/dev/null || stat -f %m "$composite_cache" 2>/dev/null)
        cc_age=$(( $(date +%s) - cc_mtime ))
        if [ "$cc_age" -lt "$bedrock_cache_max_age" ]; then
            cat "$composite_cache"
            return 0
        fi

        # Cache is stale. Return it now and refresh in the background, so
        # the next run shows the new data.
        if command -v aws >/dev/null 2>&1; then
            run_in_background "$lock_file" fetch_bedrock_usage "$composite_cache" true "$@"
        fi
        cat "$composite_cache"
        return 0
    fi

    # No cache at all — first run, must block
    if ! command -v aws >/dev/null 2>&1; then
        return 1
    fi

    fetch_bedrock_usage "$composite_cache" false "$@"

    if [ -f "$composite_cache" ]; then
        cat "$composite_cache"
        return 0
    fi

    return 1
}

# --- Data Extraction ---

mkdir -p "$cache_dir" 2>/dev/null

cwd=$(echo "$input" | jq -r '.workspace.current_dir // empty' 2>/dev/null)
dir_name=$(basename "$cwd" 2>/dev/null || echo "?")
transcript=$(echo "$input" | jq -r '.transcript_path // empty' 2>/dev/null)

# Extract model - prefer display_name, fall back to id/name/string
model=$(echo "$input" | jq -r '
  if .model | type == "object" then .model.display_name // .model.id // .model.name // "claude"
  elif .model | type == "string" then .model
  else "claude"
  end
' 2>/dev/null)
{ [ -z "$model" ] || [ "$model" = "null" ]; } && model="claude"
# Preserve raw model string for Bedrock usage detection
#
# Bedrock sessions carry the ARN in .model.id, while display_name can be a
# friendly name such as "Opus 5.5". Check the id so the ARN is still found.
model_raw="$model"
model_id=$(echo "$input" | jq -r 'if .model | type == "object" then .model.id // empty else empty end' 2>/dev/null)
[[ "$model_id" == arn:aws:bedrock:* ]] && model_raw="$model_id"
bedrock_env=false
case "$CLAUDE_CODE_USE_BEDROCK" in
    1 | [Tt][Rr][Uu][Ee] | [Yy][Ee][Ss] | [Oo][Nn]) bedrock_env=true ;;
esac
is_bedrock=$bedrock_env
if [[ "$model_raw" == arn:aws:bedrock:* ]]; then
    is_bedrock=true
    model=$(resolve_bedrock_arn "$model_raw")
fi
# Clean up model name:
# remove claude- prefix, trailing date suffix (8+ digits), and parenthesized context size
model=$(echo "$model" | sed 's/^claude-//' | sed 's/-[0-9]\{8,\}$//' | sed 's/ *([^)]*context[^)]*)$//')

# --- Git Segment ---

# Compute the git segment for a directory and write it to the cache file, the
# full form on the first line and the short form, the branch alone, on the
# second. The file's mtime is set to when the run started, so a transcript
# written while git ran still reads as newer than the cache. A directory outside
# git caches as empty, so it is not re-checked on every run.
refresh_git_segment() {
    local dir="$1" out="$2"
    local start="${out}.$$.start"
    : > "$start"

    local branch_color=$FG_CYAN branch status staged modified ahead behind git_status
    local git_segment="" git_short=""
    if git -C "$dir" rev-parse --git-dir > /dev/null 2>&1; then
        branch=$(git -C "$dir" branch --show-current 2>/dev/null)
        [ -z "$branch" ] && branch=$(git -C "$dir" rev-parse --short HEAD 2>/dev/null)

        # Get status counts. Untracked files are never counted, so skip the
        # scan for them. It is slow in large repos.
        status=$(git -C "$dir" status --porcelain -uno 2>/dev/null)
        if [ -n "$status" ]; then
            staged=$(echo "$status" | grep -c '^[MADRC]')
            modified=$(echo "$status" | grep -c '^.[MD]')
        else
            staged=0
            modified=0
        fi

        # Ahead/behind, as "<ahead> <behind>". Both are empty without an upstream.
        read -r ahead behind <<< "$(git -C "$dir" rev-list --left-right --count HEAD...@{u} 2>/dev/null)"
        ahead=${ahead:-0}
        behind=${behind:-0}

        # Build compact git status (starship style)
        git_status=""
        [ "$ahead" -gt 0 ] && git_status+=" ⇡$ahead"
        [ "$behind" -gt 0 ] && git_status+=" ⇣$behind"
        [ "$staged" -gt 0 ] && git_status+=" +$staged"
        [ "$modified" -gt 0 ] && git_status+=" !$modified"

        if [ -n "$git_status" ]; then
            branch_color=$FG_YELLOW
            git_segment="${branch_color}${BOLD}$branch${RESET}${FG_YELLOW}${git_status}${RESET}"
        else
            git_segment="${branch_color}${BOLD}$branch${RESET}"
        fi
        git_short="${branch_color}${BOLD}$branch${RESET}"
    fi

    printf '%s\n%s\n' "$git_segment" "$git_short" > "${out}.$$"
    touch -r "$start" "${out}.$$"
    mv -f "${out}.$$" "$out"
    rm -f "$start"
}

git_segment=""
git_short=""
git_cache_key=$(hash_string "$cwd")
git_cache_file="${cache_dir}/statusline-gitseg-${git_cache_key}.txt"
git_lock="${cache_dir}/statusline-git-${git_cache_key}.lock"

# Reuse the cache while nothing in the conversation has changed. A stale cache
# is still shown, and the refresh runs in the background for the next run.
# [ -nt ] is a builtin, so the transcript check costs no extra process.
if [ -f "$git_cache_file" ]; then
    { IFS= read -r git_segment; IFS= read -r git_short; } < "$git_cache_file"
    gc_mtime=$(stat -c %Y "$git_cache_file" 2>/dev/null || stat -f %m "$git_cache_file" 2>/dev/null)
    gc_age=$(( $(date +%s) - gc_mtime ))
    if [ "$gc_age" -ge "$git_cache_max_age" ] ||
        { [ "$gc_age" -ge "$git_cache_min_age" ] && [ "$transcript" -nt "$git_cache_file" ]; }; then
        run_in_background "$git_lock" refresh_git_segment "$cwd" "$git_cache_file"
    fi
else
    # First run in this directory: block, since there is nothing to show yet
    refresh_git_segment "$cwd" "$git_cache_file"
    { IFS= read -r git_segment; IFS= read -r git_short; } < "$git_cache_file"
fi

# --- Environment Segment ---
# AWS_PROFILE and KUBECONFIG (basename), shown after the branch.

aws_segment=""
if [ -n "$AWS_PROFILE" ]; then
    aws_segment="${FG_MAGENTA}${AWS_PROFILE}${RESET}"
fi
kube_segment=""
if [ -n "$KUBECONFIG" ]; then
    # KUBECONFIG may hold a colon-separated list; use the first entry.
    kube_file="${KUBECONFIG%%:*}"
    kube_name=$(basename "$kube_file" 2>/dev/null)
    [ -n "$kube_name" ] && kube_segment="${FG_CYAN}${kube_name}${RESET}"
fi

# --- Context Bar Segment ---

context_segment=""
context_short=""
pct=$(echo "$input" | jq '.context_window.used_percentage // empty' 2>/dev/null)

# Recalculate pct relative to auto-compact window if configured
cap_segment=""
if [ -n "$CLAUDE_CODE_AUTO_COMPACT_WINDOW" ] && [ "$CLAUDE_CODE_AUTO_COMPACT_WINDOW" -gt 0 ] 2>/dev/null; then
    ctx_size=$(echo "$input" | jq '.context_window.context_window_size // empty' 2>/dev/null)
    if [ -n "$ctx_size" ] && [ "$ctx_size" -gt 0 ] 2>/dev/null && [ -n "$pct" ] && [ "$pct" != "null" ]; then
        pct=$(( pct * ctx_size / CLAUDE_CODE_AUTO_COMPACT_WINDOW ))
    fi
    cap_k=$(( CLAUDE_CODE_AUTO_COMPACT_WINDOW / 1000 ))
    cap_segment=" ${DIM}@${cap_k}k${RESET}"
fi

if [ -n "$pct" ] && [ "$pct" != "null" ] && [ "$pct" -ge 0 ] 2>/dev/null; then
    # Build progress bar (10 chars wide)
    bar_width=5
    filled=$((pct * bar_width / 100))
    [ "$filled" -gt "$bar_width" ] && filled=$bar_width
    empty=$((bar_width - filled))

    # Colors for filled portion based on level
    if [ "$pct" -gt 95 ]; then
        fill_color=$FG_RED
        bar_blink=$BLINK
    elif [ "$pct" -gt 85 ]; then
        fill_color=$FG_RED
        bar_blink=""
    elif [ "$pct" -gt 70 ]; then
        fill_color=$FG_YELLOW
        bar_blink=""
    else
        fill_color=$FG_GREEN
        bar_blink=""
    fi

    # Build the bar string
    filled_bar=""
    empty_bar=""
    for ((i=0; i<filled; i++)); do filled_bar+="█"; done
    for ((i=0; i<empty; i++)); do empty_bar+="░"; done

    context_segment="${bar_blink}${fill_color}${filled_bar}${RESET}${DIM}${empty_bar}${RESET} ${pct}%"
    context_short="${bar_blink}${fill_color}${pct}%${RESET}"
fi

# Fallback if no context data
if [ -z "$context_segment" ]; then
    context_segment="${DIM}░░░░░░░░░░ --%${RESET}"
    context_short="${DIM}--%${RESET}"
fi

# --- Prompt Cache Segment ---
# Filled circle while the main conversation's cache is warm, empty once cold.
# The countdown only ticks while idle if settings set statusLine.refreshInterval.

cache_segment=""
cache_short=""
pc_fields=$(echo "$input" | jq -r '
    .prompt_cache as $pc
    | if $pc == null then "absent"
      else [($pc.warm // false), ($pc.expires_at // null | if . then floor else "" end),
            ($pc.ttl // ""), ($pc.hit_ratio // ""), ($pc.recache_tokens_if_cold // ""),
            (.context_window.current_usage == null)]
           | map(tostring) | join("|")
      end' 2>/dev/null)
IFS='|' read -r pc_warm pc_expires pc_ttl pc_hit pc_recache pc_no_usage <<< "$pc_fields"

pc_remaining=$(( ${pc_expires:-0} - $(date +%s) ))
if [ "$pc_warm" = "true" ] && [ -n "$pc_expires" ] && [ "$pc_remaining" -gt 0 ]; then
    [ "$pc_ttl" = "1h" ] && pc_ttl_s=3600 || pc_ttl_s=300

    # Yellow once less than 20% of the TTL is left
    pc_color=$FG_GREEN
    [ $(( pc_remaining * 5 )) -lt "$pc_ttl_s" ] && pc_color=$FG_YELLOW

    if [ "$pc_remaining" -ge 60 ]; then
        pc_left="$(( pc_remaining / 60 ))m"
    else
        pc_left="${pc_remaining}s"
    fi

    pc_hit_str=""
    [ -n "$pc_hit" ] && pc_hit_str=" • $(awk "BEGIN {printf \"%.0f\", $pc_hit * 100}")% hit"

    cache_segment="${pc_color}● ${pc_left} / ${pc_ttl}${pc_hit_str}${RESET}"
    cache_short="${pc_color}● ${pc_left}${RESET}"
else
    # Cold, or no cache seen yet. Show what the next turn would re-cache.
    # prompt_cache is absent until the session's first response. After a
    # compaction, current_usage is null until the next response. The count is
    # also null after old tool results are cleared, which gets a bare circle.
    pc_recache_str=""
    if [ "$pc_fields" = "absent" ]; then
        pc_recache_str=" new session"
    elif [ "$pc_no_usage" = "true" ]; then
        pc_recache_str=" compacted"
    elif [ -n "$pc_recache" ]; then
        pc_recache_str=" $(( (pc_recache + 500) / 1000 ))ktok"
    fi
    cache_segment="${DIM}○${pc_recache_str}${RESET}"
    cache_short="${DIM}○${RESET}"
fi

# Model color based on context window pressure
model_color=$FG_GREEN
if [ -n "$pct" ] && [ "$pct" != "null" ] && [ "$pct" -ge 0 ] 2>/dev/null; then
    if [ "$pct" -gt 95 ]; then
        model_color="${BLINK}${FG_RED}"
    elif [ "$pct" -gt 85 ]; then
        model_color=$FG_RED
    elif [ "$pct" -gt 70 ]; then
        model_color=$FG_YELLOW
    fi
fi

# --- Usage Data Fetch + Cache ---

# Record a fetched usage response in the quota history database: one sample row, and one row per entry of its
# `limits` list. Only the statusline writes the database. quota_history.py reads it.
#
# Schema version 1 is the only one this script writes. A database at a later version belongs to a newer writer, so it
# is left alone. Every statement runs in one IMMEDIATE transaction, so concurrent sessions serialize, and the sample's
# ID is the table's largest. The raw response is cleared after 90 days, checked at most once a day.
#
# A missing sqlite3 CLI records nothing. Every output goes nowhere, so recording never touches the line.
record_usage() {
    local response_file="$1"
    command -v sqlite3 >/dev/null 2>&1 || return 0
    mkdir -p "$history_dir" 2>/dev/null || return 0

    local version
    version=$(sqlite3 -cmd ".timeout 5000" "$history_db" "PRAGMA user_version;" 2>/dev/null) || return 0
    [ "$version" = "0" ] || [ "$version" = "1" ] || return 0

    local now raw account org
    now=$(date +%s)
    raw="'${response_file//\'/\'\'}'"
    account=NULL
    org=NULL
    [ -n "$usage_account" ] && account="'$usage_account'"
    [ -n "$usage_org" ] && org="'$usage_org'"

    sqlite3 -cmd ".timeout 5000" "$history_db" >/dev/null 2>&1 <<SQL
PRAGMA journal_mode = WAL;
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY,
    fetched_at INTEGER NOT NULL,
    account_uuid TEXT,
    org_uuid TEXT,
    five_hour_pct REAL,
    five_hour_resets_at INTEGER,
    seven_day_pct REAL,
    seven_day_resets_at INTEGER,
    extra_enabled INTEGER,
    extra_used REAL,
    extra_limit REAL,
    extra_currency TEXT,
    raw TEXT
);
CREATE INDEX IF NOT EXISTS samples_by_account_time ON samples (account_uuid, fetched_at);
CREATE TABLE IF NOT EXISTS limits (
    sample_id INTEGER NOT NULL REFERENCES samples (id),
    kind TEXT,
    model TEXT,
    percent REAL,
    resets_at INTEGER,
    is_active INTEGER
);
CREATE INDEX IF NOT EXISTS limits_by_sample ON limits (sample_id);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
PRAGMA user_version = 1;

INSERT INTO samples (
    fetched_at, account_uuid, org_uuid,
    five_hour_pct, five_hour_resets_at, seven_day_pct, seven_day_resets_at,
    extra_enabled, extra_used, extra_limit, extra_currency, raw
)
SELECT $now, $account, $org,
    coalesce(json_extract(r, '$.five_hour.utilization_precise'), json_extract(r, '$.five_hour.utilization')),
    CAST(strftime('%s', json_extract(r, '$.five_hour.resets_at')) AS INTEGER),
    coalesce(json_extract(r, '$.seven_day.utilization_precise'), json_extract(r, '$.seven_day.utilization')),
    CAST(strftime('%s', json_extract(r, '$.seven_day.resets_at')) AS INTEGER),
    json_extract(r, '$.extra_usage.is_enabled'),
    json_extract(r, '$.extra_usage.used_credits'),
    json_extract(r, '$.extra_usage.monthly_limit'),
    json_extract(r, '$.extra_usage.currency'),
    r
FROM (SELECT CAST(readfile($raw) AS TEXT) AS r) WHERE json_valid(r);

INSERT INTO limits (sample_id, kind, model, percent, resets_at, is_active)
SELECT (SELECT max(id) FROM samples),
    json_extract(l.value, '$.kind'),
    json_extract(l.value, '$.scope.model.display_name'),
    coalesce(json_extract(l.value, '$.percent_precise'), json_extract(l.value, '$.percent')),
    CAST(strftime('%s', json_extract(l.value, '$.resets_at')) AS INTEGER),
    json_extract(l.value, '$.is_active')
FROM (SELECT CAST(readfile($raw) AS TEXT) AS r) AS f, json_each(f.r, '$.limits') AS l
WHERE json_valid(f.r) AND json_type(f.r, '$.limits') = 'array' AND l.type = 'object';

UPDATE samples SET raw = NULL
WHERE raw IS NOT NULL AND fetched_at < $now - 90 * 86400
    AND coalesce((SELECT CAST(value AS INTEGER) FROM meta WHERE key = 'last_prune'), 0) < $now - 86400;
INSERT INTO meta (key, value)
SELECT 'last_prune', $now
WHERE coalesce((SELECT CAST(value AS INTEGER) FROM meta WHERE key = 'last_prune'), 0) < $now - 86400
ON CONFLICT (key) DO UPDATE SET value = excluded.value;
COMMIT;
SQL
}

# Fetch the OAuth usage quota into the cache file. Reading the keychain and the
# request can take up to 8s, so this runs in the background once a cache exists.
fetch_usage() {
    local token response
    token=$(get_oauth_token)
    [ -n "$token" ] && [ "$token" != "null" ] || return 1
    response=$(curl -s --max-time 5 \
        -H "Accept: application/json" \
        -H "Content-Type: application/json" \
        -H "Authorization: Bearer $token" \
        -H "anthropic-beta: oauth-2025-04-20" \
        -H "User-Agent: claude-code/2.1.34" \
        "https://api.anthropic.com/api/oauth/usage" 2>/dev/null)
    # Write to a temp file and rename, so a reader never sees a partial file.
    #
    # Either window may be null: Ultra has no five-hour window, and enterprise plans have no weekly one. An error
    # body has neither key, and must not replace the last good quota.
    if [ -n "$response" ] &&
        echo "$response" | jq -e 'type == "object" and (has("five_hour") or has("seven_day"))' >/dev/null 2>&1; then
        echo "$response" > "${cache_file}.$$"
        record_usage "${cache_file}.$$"
        mv -f "${cache_file}.$$" "$cache_file"
    fi
}

bedrock_usage_data=""
usage_data=""

if $is_bedrock; then
    bedrock_models=()
    while IFS= read -r m; do
        [ -n "$m" ] && bedrock_models+=("$m")
    done <<< "$(bedrock_model_set "${model_id:-$model_raw}")"
    if [ "${#bedrock_models[@]}" -gt 0 ]; then
        bedrock_usage_data=$(get_bedrock_usage "${bedrock_models[@]}")
    fi
else
    # Every session on the machine shares these files, so they are keyed by account. Unkeyed, a switch to another
    # account would draw the old account's quota, and the old account's attempt stamp would hold off the fetch.
    #
    # A custom config directory has its own login but no trusted account, so its path is the key instead.
    read -r usage_account usage_org <<< "$(usage_account_id)"
    usage_key="$usage_account"
    [ -n "$CLAUDE_CONFIG_DIR" ] && usage_key="dir-$(hash_string "$CLAUDE_CONFIG_DIR")"
    if [ -n "$usage_key" ]; then
        cache_file="${cache_dir}/statusline-usage-cache-${usage_key}.json"
        attempt_file="${cache_dir}/statusline-usage-attempt-${usage_key}"
        usage_lock="${cache_dir}/statusline-usage-${usage_key}.lock"
    fi

    needs_refresh=true
    if [ -f "$cache_file" ]; then
        cache_mtime=$(stat -c %Y "$cache_file" 2>/dev/null || stat -f %m "$cache_file" 2>/dev/null)
        now=$(date +%s)
        cache_age=$(( now - cache_mtime ))
        if [ "$cache_age" -lt "$cache_max_age" ]; then
            needs_refresh=false
            usage_data=$(cat "$cache_file" 2>/dev/null)
        fi
    fi

    # Skip the fetch if any session attempted one recently, even a failed one.
    # Without this, a failing endpoint is retried on every refreshInterval tick.
    if $needs_refresh && [ -f "$attempt_file" ]; then
        attempt_mtime=$(stat -c %Y "$attempt_file" 2>/dev/null || stat -f %m "$attempt_file" 2>/dev/null)
        if [ $(( $(date +%s) - attempt_mtime )) -lt "$cache_max_age" ]; then
            needs_refresh=false
        fi
    fi

    if $needs_refresh; then
        touch "$attempt_file"
        if [ -f "$cache_file" ]; then
            # Show the stale quota now. The next run picks up the new one.
            run_in_background "$usage_lock" fetch_usage
        else
            # First fetch: block, since there is nothing to show yet
            fetch_usage
        fi
    fi

    # Fall back to stale data while a fetch runs, or after one failed or was skipped
    if [ -z "$usage_data" ] && [ -f "$cache_file" ]; then
        usage_data=$(cat "$cache_file" 2>/dev/null)
    fi
fi

# --- Usage Segment Assembly ---

# The usage segments, in display order. They are built in a loop, so they are
# kept apart from the fixed segments until the line is assembled.
usage_full=()
usage_short=()
usage_prio=()

add_usage_segment() {
    usage_prio+=("$1")
    usage_full+=("$2")
    usage_short+=("${3:-$2}")
}

if $is_bedrock && [ -n "$bedrock_usage_data" ] && echo "$bedrock_usage_data" | jq -e '.today' >/dev/null 2>&1; then
    # Build segments: "1d 31.1K $1.84", "1d 31.1K" if no prices, or "$1.84+"
    # when the cost is a lower bound
    while IFS='|' read -r lbl tok_total cost partial; do
        [ -n "$lbl" ] || continue
        seg="${DIM}${lbl}${RESET} ${FG_CYAN}$(format_tokens "$tok_total")${RESET}"
        usage_seg_short=""
        if [ -n "$cost" ] && [ "$cost" != "null" ]; then
            [ "$partial" = "true" ] && cost+="+"
            seg+=" ${DIM}\$${cost}${RESET}"
            usage_seg_short="${DIM}${lbl} \$${cost}${RESET}"
        fi

        case "$lbl" in
            1d) usage_seg_prio=$PRIO_BEDROCK_1D ;;
            2d) usage_seg_prio=$PRIO_BEDROCK_2D ;;
            *) usage_seg_prio=$PRIO_BEDROCK_7D ;;
        esac
        add_usage_segment "$usage_seg_prio" "$seg" "$usage_seg_short"
    done <<< "$(echo "$bedrock_usage_data" | jq -r '
        [["1d", .today], ["2d", .two_day], ["7d", .seven_day]][]
        | [.[0],
           ((.[1].input_tokens // 0) + (.[1].output_tokens // 0) | floor),
           (.[1].cost // ""),
           (.[1].cost_partial // false)]
        | map(tostring) | join("|")')"
elif ! $is_bedrock; then
    # Each line is "<style>|<percent>|<reset>", five-hour window first. A window is drawn only when the source has
    # it, whatever the plan: Ultra may or may not have a five-hour window, and enterprise has no weekly one.
    #
    # Claude Code's stdin rate_limits are fresher than the cache, so they win when they hold any window. They lack
    # extra usage, which still comes from the cache. The reset is epoch seconds on stdin and ISO 8601 in the cache.
    quota_windows=$(echo "$input" | jq -r '
        (.rate_limits // {}) as $rl
        | [["time", $rl.five_hour], ["date", $rl.seven_day]][]
        | select(.[1] | type == "object")
        | [.[0], (.[1].used_percentage // 0), (.[1].resets_at // "")] | map(tostring) | join("|")' 2>/dev/null)
    quota_reset_is_epoch=true

    if [ -z "$quota_windows" ] && [ -n "$usage_data" ]; then
        quota_windows=$(echo "$usage_data" | jq -r '
            [["time", .five_hour], ["date", .seven_day]][]
            | select(.[1] | type == "object")
            | [.[0], (.[1].utilization // 0), (.[1].resets_at // "")] | map(tostring) | join("|")' 2>/dev/null)
        quota_reset_is_epoch=false
    fi

    max_pct=0
    weekly_reset_epoch=""
    while IFS='|' read -r style raw_pct reset; do
        [ -n "$style" ] || continue

        win_pct=$(echo "$raw_pct" | awk '{printf "%.0f", $1}')
        [ "$win_pct" -gt "$max_pct" ] && max_pct=$win_pct

        if $quota_reset_is_epoch; then
            win_epoch=$reset
        else
            win_epoch=$(iso_to_epoch "$reset")
        fi
        [ "$style" = "date" ] && weekly_reset_epoch=$win_epoch
        win_reset=$(format_reset_epoch "$win_epoch" "$style")

        win_color=$(usage_bar_color "$win_pct")
        usage_seg_prio=$PRIO_QUOTA_WEEKLY
        [ "$style" = "time" ] && usage_seg_prio=$PRIO_QUOTA_FIVE_HOUR
        add_usage_segment "$usage_seg_prio" \
            "$(build_usage_bar "$win_pct") ${win_color}${win_pct}%${RESET} ${DIM}${win_reset}${RESET}" \
            "${win_color}${win_pct}%${RESET} ${DIM}${win_reset}${RESET}"
    done <<< "$quota_windows"

    # Model-scoped weekly limits, such as Fable's, are only in the cache's undocumented `limits` list. Any entry that
    # lacks a name or a numeric percent is skipped, so a shape change drops these segments and nothing else.
    #
    # The name is reduced to safe characters because it is printed to the terminal and split on `|` below.
    #
    # A limit with is_active false is drawn dim rather than hidden, since what that flag means is undocumented. Its
    # reset date is left out when it falls within a minute of the weekly reset, which in practice it does.
    if $show_scoped_limits && [ -n "$usage_data" ]; then
        scoped_limits=$(echo "$usage_data" | jq -r '
            .limits
            | if type == "array" then .[] else empty end
            | select(type == "object" and .kind == "weekly_scoped")
            | ((.scope | objects | .model | objects | .display_name) // null) as $name
            | (.percent_precise // .percent) as $pct
            | select(($name | type) == "string" and ($pct | type) == "number")
            | ($name | ascii_downcase | gsub("\\s+"; "-") | gsub("[^a-z0-9._-]"; "")) as $label
            | select($label != "")
            | [$label, $pct, (.resets_at // ""), (.is_active != false)] | map(tostring) | join("|")' 2>/dev/null)

        while IFS='|' read -r label raw_pct reset active; do
            [ -n "$label" ] || continue

            lim_pct=$(echo "$raw_pct" | awk '{printf "%.0f", $1}')
            if [ "$active" = "true" ]; then
                lim_color=$(usage_bar_color "$lim_pct")
            else
                lim_color=$DIM
            fi

            lim_reset=""
            lim_epoch=$(iso_to_epoch "$reset")
            if [ -n "$lim_epoch" ]; then
                gap=$(( lim_epoch - ${weekly_reset_epoch:-0} ))
                if [ -z "$weekly_reset_epoch" ] || [ "${gap#-}" -gt 60 ]; then
                    lim_reset=" ${DIM}$(format_reset_epoch "$lim_epoch" "date")${RESET}"
                fi
            fi

            add_usage_segment "$PRIO_SCOPED_LIMIT" \
                "${DIM}${label}${RESET} $(build_usage_bar "$lim_pct" "$lim_color") ${lim_color}${lim_pct}%${RESET}${lim_reset}" \
                "${DIM}${label}${RESET} ${lim_color}${lim_pct}%${RESET}"
        done <<< "$scoped_limits"
    fi

    extra_enabled=false
    if [ -n "$usage_data" ]; then
        extra_enabled=$(echo "$usage_data" | jq -r '.extra_usage.is_enabled // false' 2>/dev/null)
    fi
    if [ "$extra_enabled" = "true" ] && [ "$max_pct" -ge 90 ]; then
        extra_used_raw=$(echo "$usage_data" | jq -r '.extra_usage.used_credits // 0')
        if [ "$extra_used_raw" != "0" ] && [ "$extra_used_raw" != "0.0" ]; then
            extra_pct=$(echo "$usage_data" | jq -r '.extra_usage.utilization // 0' | awk '{printf "%.0f", $1}')
            extra_bar=$(build_usage_bar "$extra_pct")
            extra_color=$(usage_bar_color "$extra_pct")
            extra_used=$(echo "$extra_used_raw" | awk '{printf "%.2f", $1/100}')
            extra_limit=$(echo "$usage_data" | jq -r '.extra_usage.monthly_limit // 0' | awk '{printf "%.2f", $1/100}')
            add_usage_segment "$PRIO_EXTRA_USAGE" \
                "${extra_bar} ${extra_color}\$${extra_used}${DIM}/${RESET}\$${extra_limit}" \
                "${extra_color}\$${extra_used}${RESET}"
        fi
    fi
fi

# --- Output Assembly ---

# Every segment, in display order. A segment with no text is skipped, so a
# segment whose data is missing frees its room for the others.
seg_full=()
seg_short=()
seg_prio=()

add_segment() {
    [ -n "$2" ] || return 0
    seg_prio+=("$1")
    seg_full+=("$2")
    seg_short+=("${3:-$2}")
}

add_segment "$PRIO_MODEL" "${model_color}${BOLD}${model}${RESET}${cap_segment}"
add_segment "$PRIO_DIR" "${FG_BLUE}${BOLD}${dir_name}${RESET}"
add_segment "$PRIO_GIT" "$git_segment" "$git_short"
add_segment "$PRIO_AWS_PROFILE" "$aws_segment"
add_segment "$PRIO_KUBECONFIG" "$kube_segment"
add_segment "$PRIO_CONTEXT" "$context_segment" "$context_short"
add_segment "$PRIO_CACHE" "$cache_segment" "$cache_short"
current_datetime=$(date +"%Y-%m-%d %H:%M")
add_segment "$PRIO_DATETIME" "${DIM}${current_datetime}${RESET}" "${DIM}${current_datetime#* }${RESET}"

for ((i = 0; i < ${#usage_full[@]}; i++)); do
    add_segment "${usage_prio[$i]}" "${usage_full[$i]}" "${usage_short[$i]}"
done

# Print each segment's display width, one per line: the full forms, then the
# short forms. Color codes take no columns. Counting the bytes that do not
# continue a UTF-8 sequence counts characters under any locale. Every glyph the
# segments draw takes one column, so characters are columns.
segment_widths() {
    local esc=$'\033'
    { printf '%s\n' "${seg_full[@]}"; printf '%s\n' "${seg_short[@]}"; } |
        LC_ALL=C sed "s/${esc}\[[0-9;]*m//g" |
        LC_ALL=C tr -d '\200-\277' |
        LC_ALL=C awk '{ print length($0) }'
}

# The state of each segment: 0 shows the full form, 1 the short form, 2 hides it.
seg_state=()
for ((i = 0; i < ${#seg_full[@]}; i++)); do
    seg_state[$i]=0
done

# Set line_w to the width of the line the current states would print.
line_width() {
    local i w=0 shown=0
    for ((i = 0; i < ${#seg_full[@]}; i++)); do
        case "${seg_state[$i]}" in
            0) w=$(( w + full_width[i] )) ;;
            1) w=$(( w + short_width[i] )) ;;
            *) continue ;;
        esac
        shown=$(( shown + 1 ))
    done
    [ "$shown" -gt 1 ] && w=$(( w + (shown - 1) * SEP_WIDTH ))
    line_w=$w
}

fits() {
    line_width
    [ "$line_w" -le "$budget" ]
}

# Shrink the line to the budget. Short forms come first, from the lowest
# priority up, so a segment is abbreviated before anything is hidden. Hiding
# follows the same order, and a hidden segment never returns, so no segment
# shows while one ranked above it is hidden.
#
# Hiding a wide segment can leave room to spare. Short forms grow back to full
# in it, from the highest priority down.
fit_segments() {
    local budget=$1 n=${#seg_full[@]} i k idx

    full_width=()
    short_width=()
    k=0
    while IFS= read -r w; do
        if [ "$k" -lt "$n" ]; then
            full_width[$k]=$w
        else
            short_width[$(( k - n ))]=$w
        fi
        k=$(( k + 1 ))
    done <<< "$(segment_widths)"

    fits && return 0

    # Indices from the lowest priority up. Ties go rightmost first.
    local order=()
    while read -r _ idx; do
        order+=("$idx")
    done <<< "$(for ((i = 0; i < n; i++)); do echo "${seg_prio[$i]} $i"; done | sort -k1,1n -k2,2nr)"

    for idx in "${order[@]}"; do
        [ "${short_width[$idx]}" -lt "${full_width[$idx]}" ] || continue
        seg_state[$idx]=1
        fits && return 0
    done

    for idx in "${order[@]}"; do
        [ "${seg_prio[$idx]}" -ge "$PRIO_MODEL" ] && continue
        seg_state[$idx]=2
        fits && break
    done

    for ((k = n - 1; k >= 0; k--)); do
        idx=${order[$k]}
        [ "${seg_state[$idx]}" -eq 1 ] || continue
        seg_state[$idx]=0
        fits || seg_state[$idx]=1
    done
}

# Without a known width, show everything, as Claude Code cuts the line itself.
# A terminal narrower than the margin still has a width, and gets the model alone.
if [ "${#seg_full[@]}" -gt 0 ] && [[ "$COLUMNS" =~ ^[0-9]+$ ]] && [ "$COLUMNS" -gt 0 ]; then
    fit_budget=$(( COLUMNS - STATUSLINE_MARGIN ))
    [ "$fit_budget" -lt 0 ] && fit_budget=0
    fit_segments "$fit_budget"
fi

line=""
for ((i = 0; i < ${#seg_full[@]}; i++)); do
    case "${seg_state[$i]}" in
        0) seg=${seg_full[$i]} ;;
        1) seg=${seg_short[$i]} ;;
        *) continue ;;
    esac
    [ -n "$line" ] && line+=" ${SEP} "
    line+=$seg
done
echo -n "$line"
