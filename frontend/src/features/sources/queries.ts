import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  DataSource,
  DataSourceCreateInput,
  DataSourceUpdateInput,
  DeleteDataSourceResult,
  SourceBindingEventList,
} from "../../lib/types";

export const dataSourcesQueryKey = ["data-sources"] as const;

export function useDataSources() {
  return useQuery({
    queryKey: dataSourcesQueryKey,
    queryFn: api.listDataSources,
    staleTime: 5_000,
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.items.some((source) => source.active_job !== null)
        ? 2_000
        : false;
    },
  });
}

function useInvalidateDataSources() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({
      queryKey: dataSourcesQueryKey,
    });
    // Domain cards show subscribed channel summaries; deleting or editing a
    // source changes those summaries.
    void queryClient.invalidateQueries({ queryKey: ["domains"] });
  };
}

export function useCreateDataSource() {
  const invalidate = useInvalidateDataSources();
  return useMutation<DataSource, Error, DataSourceCreateInput>({
    mutationFn: (payload) => api.createDataSource(payload),
    onSuccess: invalidate,
  });
}

export function useUpdateDataSource() {
  const invalidate = useInvalidateDataSources();
  return useMutation<
    DataSource,
    Error,
    { sourceId: string; patch: DataSourceUpdateInput }
  >({
    mutationFn: ({ sourceId, patch }) =>
      api.updateDataSource(sourceId, patch),
    onSuccess: invalidate,
  });
}

export function useDeleteDataSource() {
  const invalidate = useInvalidateDataSources();
  return useMutation<DeleteDataSourceResult, Error, string>({
    mutationFn: (sourceId) => api.deleteDataSource(sourceId),
    onSuccess: invalidate,
  });
}

export function useDataSourceEvents(
  sourceId: string | null,
  domainId?: string,
  enabled = true,
) {
  return useQuery<SourceBindingEventList>({
    queryKey: [
      "data-source-events",
      sourceId,
      domainId ?? null,
    ],
    queryFn: () =>
      api.listDataSourceEvents(
        sourceId as string,
        domainId,
      ),
    enabled: enabled && sourceId !== null,
    staleTime: 5_000,
  });
}
