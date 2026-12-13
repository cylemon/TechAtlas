import {
  useInfiniteQuery,
  useQuery,
} from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  ContentChangesResponse,
  ExecutionRunListResponse,
  ExecutionUsageResponse,
  IngestionStatusResponse,
} from "../../lib/types";

export const executionUsageQueryKey = [
  "ops",
  "execution-usage",
] as const;
export const executionRunsQueryKey = [
  "ops",
  "execution-runs",
] as const;
export const ingestionStatusQueryKey = [
  "ops",
  "ingestion-status",
] as const;

export function useExecutionUsage(days = 30) {
  return useQuery<ExecutionUsageResponse>({
    queryKey: [...executionUsageQueryKey, days],
    queryFn: () => api.getExecutionUsage(days),
    staleTime: 30_000,
  });
}

export function useExecutionRuns(
  unitKey: string | null,
  days: number,
) {
  return useQuery<ExecutionRunListResponse>({
    queryKey: [
      ...executionRunsQueryKey,
      unitKey,
      days,
    ],
    queryFn: () =>
      api.getExecutionRuns({
        unitKey: unitKey ?? "",
        days,
        limit: 20,
      }),
    enabled: Boolean(unitKey),
    staleTime: 10_000,
  });
}

export function useIngestionStatus(domainId: string | null) {
  return useQuery<IngestionStatusResponse>({
    queryKey: [...ingestionStatusQueryKey, domainId],
    queryFn: () =>
      api.getIngestionStatus({
        domainId,
        limit: 20,
        problemsOnly: true,
      }),
    staleTime: 10_000,
  });
}

export const contentChangesQueryKey = [
  "ops",
  "content-changes",
] as const;

export function useContentChanges(
  domainId: string | null,
  kind: string | null,
  days: number,
) {
  return useInfiniteQuery<ContentChangesResponse>({
    queryKey: [
      ...contentChangesQueryKey,
      domainId,
      kind,
      days,
    ],
    queryFn: ({ pageParam }) =>
      api.getContentChanges({
        domainId,
        kinds: kind,
        days,
        limit: 100,
        offset: Number(pageParam ?? 0),
      }),
    initialPageParam: 0,
    getNextPageParam: (lastPage) =>
      lastPage.has_more ? lastPage.next_offset : undefined,
    staleTime: 30_000,
  });
}
