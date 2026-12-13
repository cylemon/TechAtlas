import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  ModelDelta,
  ProvidersSnapshot,
  RemoteModelsResponse,
  TestProviderResponse,
} from "../../lib/types";

export const providersQueryKey = ["providers"] as const;

export function useProviders() {
  return useQuery({
    queryKey: providersQueryKey,
    queryFn: api.getProviders,
    staleTime: 15_000,
  });
}

function useSnapshotMutation<TArgs>(
  mutationFn: (args: TArgs) => Promise<ProvidersSnapshot>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (snapshot) => {
      queryClient.setQueryData(providersQueryKey, snapshot);
    },
  });
}

export function useUpdateProvider() {
  return useSnapshotMutation(
    ({
      providerId,
      endpoint,
      models,
    }: {
      providerId: string;
      endpoint?: string;
      models?: ModelDelta[];
    }) => api.updateProvider(providerId, { endpoint, models }),
  );
}

export function useSaveKey() {
  const queryClient = useQueryClient();
  return useMutation<
    TestProviderResponse,
    Error,
    { providerId: string; apiKey: string }
  >({
    mutationFn: ({ providerId, apiKey }) => api.saveKey(providerId, apiKey),
    onSuccess: ({ snapshot }) => {
      queryClient.setQueryData(providersQueryKey, snapshot);
    },
  });
}

export function useRemoveKey() {
  return useSnapshotMutation((providerId: string) =>
    api.removeKey(providerId),
  );
}

export function useTestProvider() {
  const queryClient = useQueryClient();
  return useMutation<
    TestProviderResponse,
    Error,
    { providerId: string; apiKey?: string; endpoint?: string }
  >({
    mutationFn: ({ providerId, apiKey, endpoint }) =>
      api.testProvider(providerId, { api_key: apiKey, endpoint }),
    onSuccess: ({ snapshot }) => {
      queryClient.setQueryData(providersQueryKey, snapshot);
    },
  });
}

export function useFetchRemoteModels() {
  return useMutation<RemoteModelsResponse, Error, string>({
    mutationFn: (providerId) => api.getRemoteModels(providerId),
  });
}

export function useSetStartupDefault() {
  return useSnapshotMutation(
    ({
      providerId,
      modelId,
    }: {
      providerId: string;
      modelId: string;
    }) => api.setStartupDefault(providerId, modelId),
  );
}
