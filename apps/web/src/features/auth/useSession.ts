import { useQuery } from '@tanstack/react-query'

import { ApiError, api } from '../../shared/api/client'
import type { SessionDto } from '../../shared/api/types'

export function useSession() {
  return useQuery({
    queryKey: ['session'],
    queryFn: async () => {
      try {
        return await api<SessionDto>('/auth/session')
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
    staleTime: 60_000,
  })
}
