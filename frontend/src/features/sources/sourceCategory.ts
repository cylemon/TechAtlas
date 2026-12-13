import type { AuthorityTier, SourceCategory } from "../../lib/types";

export const SOURCE_CATEGORY_ORDER: SourceCategory[] = [
  "OFFICIAL",
  "ACADEMIC",
  "CODE",
  "MEDIA",
  "COMMUNITY",
  "STANDARD",
];

export const SOURCE_CATEGORY_LABELS: Record<SourceCategory, string> = {
  OFFICIAL: "官方",
  ACADEMIC: "学术",
  CODE: "代码",
  MEDIA: "媒体",
  COMMUNITY: "社区",
  STANDARD: "标准",
};

export const AUTHORITY_TIER_LABELS: Record<AuthorityTier, string> = {
  PRIMARY: "权威",
  NORMAL: "常规",
};

export function sourceCategoryLabel(category: string): string {
  return (
    SOURCE_CATEGORY_LABELS[category as SourceCategory] ?? category
  );
}

export function authorityTierLabel(tier: string): string {
  return AUTHORITY_TIER_LABELS[tier as AuthorityTier] ?? tier;
}
