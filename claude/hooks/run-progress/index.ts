import { bugSweepProgress } from './bug-sweep'
import type { ProgressKind } from './kind'
import { landBranchProgress } from './land-branch'
import { workQueueProgress } from './work-queue'

// Every run kind a host can register, in the order their bands stack.
//
// A host hands each kind only the state it stored for that kind, so the kind's state type holds at
// every call. TypeScript cannot see that through a list of kinds of differing types, hence the cast.
export const PROGRESS_KINDS = [
  workQueueProgress, landBranchProgress, bugSweepProgress,
] as unknown as readonly ProgressKind<unknown>[]
