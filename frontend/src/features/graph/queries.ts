import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  BackgroundJob,
  GraphEntityPatchInput,
  GraphRelationPatchInput,
  GraphRelinkJob,
} from "../../lib/types";

const GRAPH_AUTO_REFRESH_MS = 10_000;
const ACTIVE_RELINK_STATUSES = new Set(["PENDING", "RUNNING"]);

export function useGraph(
  domainId: string | null,
  includeSuperseded = false,
) {
  return useQuery({
    queryKey: ["graph", domainId, { includeSuperseded }],
    queryFn: () => api.getGraph({ domainId, includeSuperseded }),
    enabled: domainId !== null,
    staleTime: 5_000,
    refetchInterval: GRAPH_AUTO_REFRESH_MS,
    refetchIntervalInBackground: false,
  });
}

export function useGraphSearch(
  domainId: string | null,
  query: string,
) {
  const normalized = query.trim();
  return useQuery({
    queryKey: ["graph", "search", domainId, normalized],
    queryFn: () =>
      api.searchGraph({ query: normalized, domainId }),
    enabled: domainId !== null && normalized.length > 0,
    staleTime: 10_000,
    placeholderData: keepPreviousData,
  });
}

export function useEntityDetail(entityId: string | null) {
  return useQuery({
    queryKey: ["graph", "entity", entityId],
    queryFn: () => api.getEntityDetail(entityId as string),
    enabled: entityId !== null,
    staleTime: 5_000,
  });
}

export function useRelationDetail(relationId: string | null) {
  return useQuery({
    queryKey: ["graph", "relation", relationId],
    queryFn: () => api.getRelationDetail(relationId as string),
    enabled: relationId !== null,
    staleTime: 5_000,
  });
}

export function useRelinkGraph() {
  const queryClient = useQueryClient();
  return useMutation<
    GraphRelinkJob,
    Error,
    { domainId: string; entityIds?: string[] }
  >({
    mutationFn: ({ domainId, entityIds }) =>
      api.relinkGraph(domainId, entityIds),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["graph"] });
    },
  });
}

export function useGraphRelinkJob(jobId: string | null) {
  return useQuery<BackgroundJob>({
    queryKey: ["graph", "relink-job", jobId],
    queryFn: () => api.getBackgroundJob(jobId as string),
    enabled: jobId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status && ACTIVE_RELINK_STATUSES.has(status)
        ? 2_000
        : false;
    },
  });
}

export function useUpdateGraphEntity() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      entityId,
      patch,
    }: {
      entityId: string;
      patch: GraphEntityPatchInput;
    }) => api.updateEntity(entityId, patch),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["graph"] });
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
    },
  });
}

export function useUpdateGraphRelation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      relationId,
      patch,
    }: {
      relationId: string;
      patch: GraphRelationPatchInput;
    }) => api.updateRelation(relationId, patch),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["graph"] });
      void queryClient.invalidateQueries({ queryKey: ["domains"] });
    },
  });
}

export function useToggleSourceFavorite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sourceId,
      saved,
    }: {
      sourceId: string;
      saved: boolean;
    }) => api.setSourceFavorite(sourceId, saved),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["graph"],
      });
    },
  });
}
