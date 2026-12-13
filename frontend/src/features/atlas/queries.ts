import { useQuery } from "@tanstack/react-query";

import { api } from "../../lib/api";
import type { AtlasPendingActionsResponse } from "../../lib/types";

export const atlasPendingQueryKey = [
  "atlas",
  "pending-actions",
] as const;

export function usePendingActions() {
  return useQuery<AtlasPendingActionsResponse>({
    queryKey: atlasPendingQueryKey,
    queryFn: api.listPendingAtlasActions,
    staleTime: 15_000,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}
