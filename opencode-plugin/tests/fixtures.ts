import { mkdtempSync, rmdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export const QUEUE = 'work_queue_status'
export const SWEEP = 'bug_sweep_status'
export const LANDING = 'land_branch_status'

export const queueReport = (step: string) => ({
  rows: [{ id: 'row', milestones: [{ id: 'first', status: 'IN PROGRESS' }] }],
  current: { step },
})
export const sweepReport = (step: string) => ({ bugs: [{ id: 'crash', status: 'pending' }], current: { step } })
export const landingReport = (step: string) => ({ batches: [{ name: 'docs', status: 'open' }], current: { step } })

// A land_batch.py run file on disk, which a test rewrites as a run goes.
export function runFiles() {
  const dir = mkdtempSync(join(tmpdir(), 'run-files-'))
  const written = new Set<string>()
  return {
    dir,
    write(name: string, status: string): string {
      const path = join(dir, name)
      writeFileSync(path, JSON.stringify({ plan: { batches: [{ name: 'docs' }] }, batches: { docs: { status } } }))
      written.add(path)
      return path
    },
    delete(path: string): void {
      rmSync(path)
    },
    remove(): void {
      for (const path of written) rmSync(path, { force: true })
      rmdirSync(dir)
    },
  }
}

// The shell call a land-branch coordinator makes, which names the run file it follows.
export const shell = (path: string) => ({ command: `python3 /plugin/scripts/land_batch.py status --run '${path}'` })
