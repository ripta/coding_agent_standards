// Recorded from a scratch build of `cg rule -o json`. The paths are a throwaway project and HOME.
// Each entry is the exit code, stdout, and stderr of one real run.

export type Captured = { code: number; stdout: unknown; stderr: string }

export const PROJECT_ROOT = '/fixture/project'

export const lsEmpty: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "project_root": "/fixture/project",
    "paths": {
      "global": "/fixture/home/.config/cg/approve.yaml",
      "project": "/fixture/project/.cg.yaml"
    },
    "files": [
      {
        "layer": "global",
        "path": "/fixture/home/.config/cg/approve.yaml",
        "state": "absent"
      },
      {
        "layer": "project",
        "path": "/fixture/project/.cg.yaml",
        "state": "absent"
      },
      {
        "layer": "project",
        "path": "/fixture/project/.cg/approve.yaml",
        "state": "absent"
      },
      {
        "layer": "project",
        "path": "/fixture/project/.claude/cg.yaml",
        "state": "absent"
      }
    ],
    "rules": [
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "sh"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "bash"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "zsh"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "env"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "xargs"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "python",
            "-c"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "python3",
            "-c"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "node",
            "-e"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "node",
            "--eval"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "perl",
            "-e"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "ruby",
            "-e"
          ]
        }
      }
    ]
  },
  stderr: "",
}

export const addAdded: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "added",
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "git",
        "status"
      ]
    },
    "count": 0,
    "restart_required": true
  },
  stderr: "",
}

export const addUnchanged: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "unchanged",
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "git",
        "status"
      ]
    },
    "count": 0,
    "restart_required": false
  },
  stderr: "",
}

export const addDenyMessage: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "added",
    "layer": "project",
    "section": "deny",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "go",
        "test"
      ],
      "message": "use make test"
    },
    "count": 0,
    "restart_required": true
  },
  stderr: "",
}

export const addConflict: Captured = {
  code: 1,
  stdout: {
    "version": 1,
    "error": {
      "code": "conflict",
      "message": "the project deny rules /fixture/project/.cg.yaml already hold prefix [go, test] with different fields (message \"use make test\")"
    },
    "layer": "project",
    "section": "deny",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "go",
        "test"
      ],
      "message": "other"
    },
    "existing": {
      "kind": "prefix",
      "tokens": [
        "go",
        "test"
      ],
      "message": "use make test"
    }
  },
  stderr: "",
}

export const addReplaced: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "replaced",
    "layer": "project",
    "section": "deny",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "go",
        "test"
      ],
      "message": "other"
    },
    "count": 1,
    "restart_required": true
  },
  stderr: "",
}

export const addGlobal: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "added",
    "layer": "global",
    "section": "allow",
    "path": "/fixture/home/.config/cg/approve.yaml",
    "rule": {
      "kind": "glob",
      "pattern": "git *",
      "as_basename": true
    },
    "count": 0,
    "restart_required": true
  },
  stderr: "",
}

export const addInvalid: Captured = {
  code: 1,
  stdout: {
    "version": 1,
    "error": {
      "code": "invalid",
      "message": "rejecting prefix [ls]: message is not valid on an allow rule; use a YAML comment instead"
    },
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "ls"
      ],
      "message": "nope"
    }
  },
  stderr: "",
}

export const addFullfields: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "added",
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "glob",
      "pattern": "make *",
      "as_basename": true,
      "permit_unsafe_envs": [
        "A",
        "B"
      ]
    },
    "count": 0,
    "restart_required": true
  },
  stderr: "",
}

export const addPrefixBasename: Captured = {
  code: 1,
  stdout: {
    "version": 1,
    "error": {
      "code": "invalid",
      "message": "rejecting prefix [make]: as_basename is not valid on a prefix, exact, or wrapper rule; the first token's shape already settles the form (bare name matches the basename, a path matches the resolved or canonical path)"
    },
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "make"
      ],
      "as_basename": true
    }
  },
  stderr: "",
}

export const addRestrict: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "added",
    "layer": "project",
    "section": "restrict",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "regex",
      "pattern": "^make( |$)",
      "message": "only make"
    },
    "count": 0,
    "restart_required": true
  },
  stderr: "",
}

export const addWarning: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "added",
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "wrapper",
      "tokens": [
        "nice",
        "-n"
      ]
    },
    "count": 0,
    "restart_required": true,
    "warnings": [
      "allow wrapper [nice, -n] ends on a bare flag. If the flag takes a value, the wrapper reads the inner command's first token as that value, and cg judges a different command than the one that runs. A rule ending in a boolean flag, such as [caffeinate, -i], also warns. Appending -- changes what the rule matches, so it does not silence this warning."
    ]
  },
  stderr: "",
}

export const lsFull: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "project_root": "/fixture/project",
    "paths": {
      "global": "/fixture/home/.config/cg/approve.yaml",
      "project": "/fixture/project/.cg.yaml"
    },
    "files": [
      {
        "layer": "global",
        "path": "/fixture/home/.config/cg/approve.yaml",
        "state": "loaded"
      },
      {
        "layer": "project",
        "path": "/fixture/project/.cg.yaml",
        "state": "loaded"
      },
      {
        "layer": "project",
        "path": "/fixture/project/.cg/approve.yaml",
        "state": "absent"
      },
      {
        "layer": "project",
        "path": "/fixture/project/.claude/cg.yaml",
        "state": "absent"
      }
    ],
    "rules": [
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "sh"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "bash"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "zsh"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "env"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "xargs"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "python",
            "-c"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "python3",
            "-c"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "node",
            "-e"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "node",
            "--eval"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "perl",
            "-e"
          ]
        }
      },
      {
        "layer": "builtin",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "ruby",
            "-e"
          ]
        }
      },
      {
        "layer": "global",
        "section": "allow",
        "rule": {
          "kind": "glob",
          "pattern": "git *",
          "as_basename": true
        }
      },
      {
        "layer": "project",
        "section": "deny",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "go",
            "test"
          ],
          "message": "other"
        }
      },
      {
        "layer": "project",
        "section": "allow",
        "rule": {
          "kind": "prefix",
          "tokens": [
            "git",
            "status"
          ]
        }
      },
      {
        "layer": "project",
        "section": "allow",
        "rule": {
          "kind": "glob",
          "pattern": "make *",
          "as_basename": true,
          "permit_unsafe_envs": [
            "A",
            "B"
          ]
        }
      },
      {
        "layer": "project",
        "section": "allow",
        "rule": {
          "kind": "wrapper",
          "tokens": [
            "nice",
            "-n"
          ]
        }
      },
      {
        "layer": "project",
        "section": "restrict",
        "rule": {
          "kind": "regex",
          "pattern": "^make( |$)",
          "message": "only make"
        }
      }
    ]
  },
  stderr: "",
}

export const rmRemoved: Captured = {
  code: 0,
  stdout: {
    "version": 1,
    "outcome": "removed",
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "git",
        "status"
      ]
    },
    "count": 1,
    "restart_required": true
  },
  stderr: "",
}

export const rmNotfound: Captured = {
  code: 1,
  stdout: {
    "version": 1,
    "error": {
      "code": "not_found",
      "message": "no allow rule prefix [git, status] in the project rules /fixture/project/.cg.yaml"
    },
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "git",
        "status"
      ]
    }
  },
  stderr: "",
}

export const rmBuiltin: Captured = {
  code: 1,
  stdout: {
    "version": 1,
    "error": {
      "code": "not_found",
      "message": "no deny rule prefix [sh] in the project rules /fixture/project/.cg.yaml; the same rule is in: built-in deny"
    },
    "layer": "project",
    "section": "deny",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "sh"
      ]
    },
    "elsewhere": [
      {
        "layer": "builtin",
        "section": "deny"
      }
    ]
  },
  stderr: "",
}

export const rmElsewhere: Captured = {
  code: 1,
  stdout: {
    "version": 1,
    "error": {
      "code": "not_found",
      "message": "no allow rule prefix [go, test] in the project rules /fixture/project/.cg.yaml; the same rule is in: project deny"
    },
    "layer": "project",
    "section": "allow",
    "path": "/fixture/project/.cg.yaml",
    "rule": {
      "kind": "prefix",
      "tokens": [
        "go",
        "test"
      ]
    },
    "elsewhere": [
      {
        "layer": "project",
        "section": "deny"
      }
    ]
  },
  stderr: "",
}

export const lsBadroot: Captured = {
  code: 2,
  stdout: "",
  stderr: "project root: stat /fixture/nope: no such file or directory (set --project-root)\n",
}
