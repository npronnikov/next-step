export type Role = 'PARENT' | 'CHILD'

export interface Household {
  id: string
  name: string
  timezone: string
  revision: number
}

export interface ParentProfile {
  id: string
  displayName: string
  email: string
}

export interface ChildProfile {
  id: string
  displayName: string
  shortName?: string
  status: string
  revision: number
}

export interface SessionDto {
  role: Role
  household: Household
  parent?: ParentProfile
  child?: ChildProfile
  children?: ChildProfile[]
}

export interface AssignmentSummary {
  id: string
  title: string
  dueDate: string
  dueTime?: string | null
  status: string
  xpReward: number
  starsReward: number
}

export interface SkillSummary {
  key: string
  displayName: string
  shortName: string
  icon: string
  currentLevel: number
  percent: number
}

export interface BootstrapDto {
  role: Role
  household: Household
  children: ChildProfile[]
  child: ChildProfile | null
  assignments: AssignmentSummary[]
  skills: SkillSummary[]
  progress: { xp: number; stars: number; level: number; percent: number; revision: number }
  counts: Record<string, number>
  revision: number
  serverTime: string
}
