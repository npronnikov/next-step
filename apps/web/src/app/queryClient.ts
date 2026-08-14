import { QueryClient } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: (failures, error) => failures < 2 && !(error instanceof Response && error.status === 401),
      refetchOnWindowFocus: false,
    },
    mutations: { retry: false },
  },
})
