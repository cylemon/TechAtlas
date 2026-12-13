import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  EmbeddingSelectionInput,
  EmbeddingStatus,
  GovernanceConfig,
  SearchToolCreateInput,
  SearchToolsResponse,
  SearchToolTestResponse,
  SearchToolUpdateInput,
} from "../../lib/types";

export const governanceConfigQueryKey = ["configs"] as const;
export const searchToolsQueryKey = ["search-tools"] as const;
export const embeddingStatusQueryKey = ["embedding-status"] as const;

export function useGovernanceConfig() {
  return useQuery({
    queryKey: governanceConfigQueryKey,
    queryFn: api.getGovernanceConfig,
    staleTime: 30_000,
  });
}

export function useUpdateGovernanceConfig() {
  const queryClient = useQueryClient();
  return useMutation<GovernanceConfig, Error, GovernanceConfig>({
    mutationFn: (payload) => api.updateGovernanceConfig(payload),
    onSuccess: (config) => {
      queryClient.setQueryData(governanceConfigQueryKey, config);
    },
  });
}

export function useEmbeddingStatus() {
  return useQuery({
    queryKey: embeddingStatusQueryKey,
    queryFn: api.getEmbeddingStatus,
    staleTime: 5_000,
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.configured ? 5_000 : false;
    },
  });
}

export function useSaveEmbeddingSelection() {
  const queryClient = useQueryClient();
  return useMutation<EmbeddingStatus, Error, EmbeddingSelectionInput>({
    mutationFn: (payload) => api.saveEmbeddingSelection(payload),
    onSuccess: (status) => {
      queryClient.setQueryData(embeddingStatusQueryKey, status);
    },
  });
}

export function useClearEmbeddingSelection() {
  const queryClient = useQueryClient();
  return useMutation<EmbeddingStatus, Error, void>({
    mutationFn: () => api.clearEmbeddingSelection(),
    onSuccess: (status) => {
      queryClient.setQueryData(embeddingStatusQueryKey, status);
    },
  });
}

export function useSearchTools() {
  return useQuery({
    queryKey: searchToolsQueryKey,
    queryFn: api.listSearchTools,
    staleTime: 10_000,
  });
}

function useSetSearchTools() {
  const queryClient = useQueryClient();
  return (snapshot: SearchToolsResponse) => {
    queryClient.setQueryData(searchToolsQueryKey, snapshot);
  };
}

export function useCreateSearchTool() {
  const setSnapshot = useSetSearchTools();
  return useMutation<SearchToolsResponse, Error, SearchToolCreateInput>({
    mutationFn: (payload) => api.createSearchTool(payload),
    onSuccess: setSnapshot,
  });
}

export function useUpdateSearchTool() {
  const setSnapshot = useSetSearchTools();
  return useMutation<
    SearchToolsResponse,
    Error,
    { toolId: string; patch: SearchToolUpdateInput }
  >({
    mutationFn: ({ toolId, patch }) =>
      api.updateSearchTool(toolId, patch),
    onSuccess: setSnapshot,
  });
}

export function useDeleteSearchTool() {
  const setSnapshot = useSetSearchTools();
  return useMutation<SearchToolsResponse, Error, string>({
    mutationFn: (toolId) => api.deleteSearchTool(toolId),
    onSuccess: setSnapshot,
  });
}

export function useTestSearchTool() {
  const setSnapshot = useSetSearchTools();
  return useMutation<SearchToolTestResponse, Error, string>({
    mutationFn: (toolId) => api.testSearchTool(toolId),
    onSuccess: (response) => setSnapshot(response.snapshot),
  });
}
