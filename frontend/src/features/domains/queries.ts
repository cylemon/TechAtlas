import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { api } from "../../lib/api";
import type {
  CandidateCardPromoteInput,
  CandidateDeleteResult,
  CandidateOrigin,
  CandidatePatchInput,
  CandidateRejudgeResult,
  CandidateStatus,
  DeleteDomainResult,
  DomainCandidate,
  DomainNameReview,
  DomainRefreshJob,
  DomainUpdateInput,
  KnowledgeAcceptResult,
  KnowledgeCandidate,
  KnowledgeCandidateList,
  KnowledgeCandidatePatchInput,
  KnowledgeDecisionInput,
  KnowledgeIntegrationRetryResult,
  KnowledgeRejectResult,
  SeedDomain,
  SourceBindingEventList,
  SourceEventUndoResult,
  SourceRejectionList,
  SourceRejectionResult,
  SourceReviewResult,
} from "../../lib/types";

export const domainsQueryKey = ["domains"] as const;
export const evolutionQueryKey = ["evolution"] as const;
export const knowledgeCandidatesQueryKey = [
  "knowledge-candidates",
] as const;

export function useDomains(options?: { live?: boolean }) {
  const live = options?.live === true;
  return useQuery({
    queryKey: domainsQueryKey,
    queryFn: api.listDomains,
    staleTime: 5_000,
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const busy = items.some(
        (domain) =>
          domain.profile_job?.status === "PENDING" ||
          domain.profile_job?.status === "RUNNING" ||
          domain.refresh_job?.status === "PENDING" ||
          domain.refresh_job?.status === "RUNNING" ||
          domain.source_job?.status === "PENDING" ||
          domain.source_job?.status === "RUNNING",
      );
      if (busy) return 3_000;
      return live ? 10_000 : false;
    },
  });
}

function useInvalidateDomains() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: domainsQueryKey });
    // Data sources expose bound domains and whether they are scheduled.
    void queryClient.invalidateQueries({ queryKey: ["data-sources"] });
    // Deleting a domain removes its graph, briefings and evolution rows.
    void queryClient.invalidateQueries({ queryKey: ["graph"] });
    void queryClient.invalidateQueries({ queryKey: evolutionQueryKey });
    void queryClient.invalidateQueries({
      queryKey: knowledgeCandidatesQueryKey,
    });
    void queryClient.invalidateQueries({ queryKey: ["briefings"] });
  };
}

export function useUpdateDomain() {
  const invalidate = useInvalidateDomains();
  return useMutation<
    SeedDomain,
    Error,
    { domainId: string; patch: DomainUpdateInput }
  >({
    mutationFn: ({ domainId, patch }) =>
      api.updateDomain(domainId, patch),
    onSuccess: invalidate,
  });
}

export function useDeleteDomain() {
  const invalidate = useInvalidateDomains();
  return useMutation<DeleteDomainResult, Error, string>({
    mutationFn: (domainId) => api.deleteDomain(domainId),
    onSuccess: invalidate,
  });
}

export function useReviewDomainName() {
  return useMutation<
    DomainNameReview,
    Error,
    { domainId: string; name: string }
  >({
    mutationFn: ({ domainId, name }) =>
      api.reviewDomainName(domainId, name),
  });
}

export function useRefreshDomain() {
  const invalidate = useInvalidateDomains();
  return useMutation<DomainRefreshJob, Error, string>({
    mutationFn: (domainId) => api.refreshDomain(domainId),
    onSuccess: invalidate,
  });
}

export function useReviewDomainSources() {
  const invalidate = useInvalidateDomains();
  return useMutation<SourceReviewResult, Error, string>({
    mutationFn: (domainId) => api.reviewDomainSources(domainId),
    onSuccess: invalidate,
  });
}

export function useDomainSourceRejections(
  domainId: string | null,
  enabled = true,
) {
  return useQuery<SourceRejectionList>({
    queryKey: ["domain-source-rejections", domainId],
    queryFn: () =>
      api.listDomainSourceRejections(domainId as string),
    enabled: enabled && domainId !== null,
    staleTime: 5_000,
  });
}

function useInvalidateRejections(domainId: string | null) {
  const invalidateDomains = useInvalidateDomains();
  const queryClient = useQueryClient();
  return () => {
    invalidateDomains();
    void queryClient.invalidateQueries({
      queryKey: ["domain-source-rejections", domainId],
    });
  };
}

export function useRestoreDomainSourceRejection(
  domainId: string,
) {
  const invalidate = useInvalidateRejections(domainId);
  return useMutation<
    SourceRejectionResult,
    Error,
    string
  >({
    mutationFn: (rejectionId) =>
      api.restoreDomainSourceRejection(domainId, rejectionId),
    onSuccess: invalidate,
  });
}

export function useReevaluateDomainSourceRejection(
  domainId: string,
) {
  const invalidate = useInvalidateRejections(domainId);
  return useMutation<
    SourceRejectionResult,
    Error,
    string
  >({
    mutationFn: (rejectionId) =>
      api.reevaluateDomainSourceRejection(
        domainId,
        rejectionId,
      ),
    onSuccess: invalidate,
  });
}

export function useCandidateSourceRejections(
  candidateId: string | null,
  enabled = true,
) {
  return useQuery<SourceRejectionList>({
    queryKey: ["candidate-source-rejections", candidateId],
    queryFn: () =>
      api.listCandidateSourceRejections(candidateId as string),
    enabled: enabled && candidateId !== null,
    staleTime: 5_000,
  });
}

export function useRestoreCandidateSourceRejection(
  candidateId: string,
  onSaved?: () => void,
) {
  const queryClient = useQueryClient();
  return useMutation<SourceRejectionResult, Error, string>({
    mutationFn: (rejectionId) =>
      api.restoreCandidateSourceRejection(
        candidateId,
        rejectionId,
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["candidate-source-rejections", candidateId],
      });
      void queryClient.invalidateQueries({
        queryKey: evolutionQueryKey,
      });
      onSaved?.();
    },
  });
}

export function useReevaluateCandidateSourceRejection(
  candidateId: string,
) {
  const queryClient = useQueryClient();
  return useMutation<SourceRejectionResult, Error, string>({
    mutationFn: (rejectionId) =>
      api.reevaluateCandidateSourceRejection(
        candidateId,
        rejectionId,
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["candidate-source-rejections", candidateId],
      });
      void queryClient.invalidateQueries({
        queryKey: evolutionQueryKey,
      });
    },
  });
}

export function useDomainSourceEvents(
  domainId: string | null,
  enabled = true,
) {
  return useQuery<SourceBindingEventList>({
    queryKey: ["domain-source-events", domainId],
    queryFn: () =>
      api.listDomainSourceEvents(domainId as string),
    enabled: enabled && domainId !== null,
    staleTime: 5_000,
  });
}

export function useUndoDomainSourceEvent() {
  const queryClient = useQueryClient();
  return useMutation<
    SourceEventUndoResult,
    Error,
    { domainId: string; eventId: string }
  >({
    mutationFn: ({ domainId, eventId }) =>
      api.undoDomainSourceEvent(domainId, eventId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: domainsQueryKey });
      void queryClient.invalidateQueries({ queryKey: ["data-sources"] });
      void queryClient.invalidateQueries({
        queryKey: ["domain-source-events"],
      });
      void queryClient.invalidateQueries({
        queryKey: ["data-source-events"],
      });
    },
  });
}

export interface CandidateFilters {
  status: CandidateStatus | "ALL";
  origin: CandidateOrigin | "ALL";
}

export function useCandidates(filters: CandidateFilters) {
  return useQuery({
    queryKey: [...evolutionQueryKey, filters],
    queryFn: () => api.listCandidates(filters),
    staleTime: 3_000,
    placeholderData: keepPreviousData,
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const active = items.some(
        (candidate) =>
          candidate.rejudging ||
          candidate.source_plan_status === "PENDING" ||
          candidate.source_plan_status === "DISCOVERING",
      );
      return active ? 4_000 : false;
    },
  });
}

function useInvalidateEvolution() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({
      queryKey: evolutionQueryKey,
    });
    void queryClient.invalidateQueries({ queryKey: domainsQueryKey });
    void queryClient.invalidateQueries({ queryKey: ["data-sources"] });
    void queryClient.invalidateQueries({ queryKey: ["graph"] });
    void queryClient.invalidateQueries({
      queryKey: knowledgeCandidatesQueryKey,
    });
    void queryClient.invalidateQueries({ queryKey: ["briefings"] });
  };
}

export function usePatchCandidate() {
  const invalidate = useInvalidateEvolution();
  return useMutation<
    DomainCandidate,
    Error,
    { candidateId: string; patch: CandidatePatchInput }
  >({
    mutationFn: ({ candidateId, patch }) =>
      api.patchCandidate(candidateId, patch),
    onSuccess: invalidate,
  });
}

export function useRejudgeCandidate() {
  const invalidate = useInvalidateEvolution();
  return useMutation<CandidateRejudgeResult, Error, string>({
    mutationFn: (candidateId) =>
      api.rejudgeCandidate(candidateId),
    onSuccess: invalidate,
  });
}

export function useReviewCandidateSources() {
  const invalidate = useInvalidateEvolution();
  return useMutation<SourceReviewResult, Error, string>({
    mutationFn: (candidateId) =>
      api.reviewCandidateSources(candidateId),
    onSuccess: invalidate,
  });
}

export function usePromoteCandidateCard() {
  const invalidate = useInvalidateEvolution();
  return useMutation<
    DomainCandidate,
    Error,
    { candidateId: string; payload: CandidateCardPromoteInput }
  >({
    mutationFn: ({ candidateId, payload }) =>
      api.promoteCandidateCard(candidateId, payload),
    onSuccess: invalidate,
  });
}

export function useDeleteCandidate() {
  const invalidate = useInvalidateEvolution();
  return useMutation<CandidateDeleteResult, Error, string>({
    mutationFn: (candidateId) => api.deleteCandidate(candidateId),
    onSuccess: invalidate,
  });
}

export function useKnowledgeCandidates(
  domainId: string | null,
  status:
    | "PENDING_CONFIRMATION"
    | "INTEGRATION_FAILED"
    | "ALL" = "PENDING_CONFIRMATION",
) {
  return useQuery<KnowledgeCandidateList>({
    queryKey: [...knowledgeCandidatesQueryKey, domainId, status],
    queryFn: () =>
      api.listKnowledgeCandidates({ domainId, status }),
    staleTime: 3_000,
    // Integration planning runs in the background; poll quickly while a
    // preview is being generated and otherwise keep a gentle refresh.
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const integrating = items.some((item) => {
        const state = item.integration?.status;
        return (
          state === "RUNNING" ||
          state === "REINTEGRATING" ||
          state === "NOT_STARTED"
        );
      });
      return integrating ? 3_000 : 10_000;
    },
  });
}

function useInvalidateKnowledgeCandidates() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({
      queryKey: knowledgeCandidatesQueryKey,
    });
    void queryClient.invalidateQueries({ queryKey: domainsQueryKey });
    void queryClient.invalidateQueries({ queryKey: ["graph"] });
  };
}

export function useAcceptKnowledgeCandidates() {
  const invalidate = useInvalidateKnowledgeCandidates();
  return useMutation<
    KnowledgeAcceptResult,
    Error,
    { domainId: string; payload: KnowledgeDecisionInput }
  >({
    mutationFn: ({ domainId, payload }) =>
      api.acceptKnowledgeCandidates(domainId, payload),
    onSuccess: invalidate,
  });
}

export function useRejectKnowledgeCandidates() {
  const invalidate = useInvalidateKnowledgeCandidates();
  return useMutation<
    KnowledgeRejectResult,
    Error,
    { domainId: string; payload: KnowledgeDecisionInput }
  >({
    mutationFn: ({ domainId, payload }) =>
      api.rejectKnowledgeCandidates(domainId, payload),
    onSuccess: invalidate,
  });
}

export function usePatchKnowledgeCandidate() {
  const invalidate = useInvalidateKnowledgeCandidates();
  return useMutation<
    KnowledgeCandidate,
    Error,
    {
      itemType: "ENTITY" | "RELATION";
      itemId: string;
      payload: KnowledgeCandidatePatchInput;
    }
  >({
    mutationFn: ({ itemType, itemId, payload }) =>
      api.patchKnowledgeCandidate(itemType, itemId, payload),
    onSuccess: invalidate,
  });
}

export function useRetryKnowledgeIntegration() {
  const invalidate = useInvalidateKnowledgeCandidates();
  return useMutation<
    KnowledgeIntegrationRetryResult,
    Error,
    { itemType: "ENTITY" | "RELATION"; itemId: string }
  >({
    mutationFn: ({ itemType, itemId }) =>
      api.retryKnowledgeIntegration(itemType, itemId),
    onSuccess: invalidate,
  });
}

export function useSetKnowledgeOrphanOnly() {
  const invalidate = useInvalidateKnowledgeCandidates();
  return useMutation<
    KnowledgeCandidate,
    Error,
    { itemType: "ENTITY" | "RELATION"; itemId: string }
  >({
    mutationFn: ({ itemType, itemId }) =>
      api.setKnowledgeOrphanOnly(itemType, itemId),
    onSuccess: invalidate,
  });
}
