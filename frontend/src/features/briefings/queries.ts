import {
  queryOptions,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  Briefing,
  BriefingDeleteResponse,
  BriefingEntriesResponse,
  BriefingSummary,
  CurrentBriefingResponse,
} from "../../lib/types";

export const briefingsQueryKey = ["briefings"] as const;

export function useBriefings(
  domainId: string | null,
  options?: { enabled?: boolean; limit?: number },
) {
  const limit = options?.limit ?? 20;
  return useQuery({
    queryKey: [...briefingsQueryKey, "list", domainId, limit],
    queryFn: () => api.listBriefings(domainId, limit),
    enabled: options?.enabled ?? domainId !== null,
    staleTime: 5_000,
  });
}

function latestBriefingQuery(domainId: string) {
  return queryOptions({
    queryKey: [...briefingsQueryKey, "latest", domainId],
    queryFn: () => api.getLatestBriefing(domainId),
    staleTime: 5_000,
    refetchInterval: (query) =>
      query.state.data?.briefing?.status === "LIVE"
        ? 30_000
        : false,
  });
}

export function useLatestBriefing(domainId: string | null) {
  return useQuery({
    ...latestBriefingQuery(domainId as string),
    enabled: domainId !== null,
  });
}

export function useLatestBriefings(domainIds: string[]) {
  return useQueries({
    queries: domainIds.map((domainId) =>
      latestBriefingQuery(domainId),
    ),
  });
}

export function useCurrentBriefing(domainId: string | null) {
  return useQuery<CurrentBriefingResponse>({
    queryKey: [...briefingsQueryKey, "current", domainId],
    queryFn: () => api.getCurrentBriefing(domainId as string),
    enabled: domainId !== null,
    staleTime: 5_000,
    refetchInterval: (query) =>
      query.state.data?.briefing?.status === "CLOSED"
        ? false
        : 30_000,
  });
}

export function useBriefingDetail(briefingId: string | null) {
  return useQuery<Briefing>({
    queryKey: [...briefingsQueryKey, "detail", briefingId],
    queryFn: () => api.getBriefing(briefingId as string),
    enabled: briefingId !== null,
    staleTime: 5_000,
    refetchInterval: (query) =>
      query.state.data?.status === "LIVE" ? 30_000 : false,
  });
}

export function useBriefingEntries(
  briefingId: string | null,
  afterSeq: number,
) {
  return useQuery<BriefingEntriesResponse>({
    queryKey: [
      ...briefingsQueryKey,
      "entries",
      briefingId,
      afterSeq,
    ],
    queryFn: () =>
      api.getBriefingEntries(briefingId as string, afterSeq),
    enabled: briefingId !== null,
    staleTime: 2_000,
  });
}

export function useDeleteBriefing() {
  const queryClient = useQueryClient();
  return useMutation<BriefingDeleteResponse, Error, string>({
    mutationFn: (briefingId) => api.deleteBriefing(briefingId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: briefingsQueryKey,
      });
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
    },
  });
}

export function useInvalidateBriefings() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({
      queryKey: briefingsQueryKey,
    });
    void queryClient.invalidateQueries({ queryKey: ["domains"] });
  };
}

export type { BriefingSummary };
