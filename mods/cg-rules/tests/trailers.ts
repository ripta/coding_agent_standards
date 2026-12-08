// Error texts of refused cg_run and cg_run_many calls. Each trailer line is taken
// verbatim from the strings cg's own tests pin for the refusal. The prose above a
// trailer is the text those tests expect, or, where noted, built around a pinned line.

export const DECLINED_ONE =
  'cg_run refused: command was declined at the approval prompt\n' +
  'cg-refusal: {"version":1,"reason":"declined","argv":["echo","hi"],"argvs":[["echo","hi"]]}'

export const DECLINED_POOL_ONE =
  'cg_run_many refused: command was declined at the approval prompt\n  printf b\n' +
  'cg-refusal: {"version":1,"reason":"declined","argv":["printf","b"],"argvs":[["printf","b"]]}'

export const DECLINED_POOL_SEVERAL =
  'cg_run_many refused: 2 commands were declined at the approval prompt\n  echo a\n  true c\n' +
  'cg-refusal: {"version":1,"reason":"declined","argv":["echo","a"],"argvs":[["echo","a"],["true","c"]]}'

export const TRAILER_DENY =
  'cg-refusal: {"version":1,"reason":"deny","argv":["rm","-rf","x"],"argvs":[["rm","-rf","x"]]}'

export const TRAILER_STALE_ESCAPES =
  'cg-refusal: {"version":1,"reason":"stale","argv":["sh","-c","a\\nb \\"q\\" && c\\u2028d"],"argvs":[["sh","-c","a\\nb \\"q\\" && c\\u2028d"]]}'

export const TRAILER_INTERNAL_EMPTY =
  'cg-refusal: {"version":1,"reason":"internal","argv":[],"argvs":[[]]}'

// A deny rule whose message holds a line that looks like a trailer. The real
// trailer comes last. The lookalike line is the one cg's own test pins.
export const LOOKALIKE_ABOVE =
  'cg_run refused: command matches a deny rule: no\n' +
  'cg-refusal: {"reason":"declined"}\n' +
  TRAILER_DENY

// Built by hand from the contract's rules: a version and a reason cg has not
// shipped. No cg test pins them.
export const TRAILER_FUTURE_VERSION =
  'cg-refusal: {"version":2,"reason":"declined","argv":["git","push"],"argvs":[["git","push"]]}'

export const TRAILER_UNKNOWN_REASON =
  'cg_run refused: something new\n' +
  'cg-refusal: {"version":1,"reason":"quota","argv":["git","push"],"argvs":[["git","push"]]}'
