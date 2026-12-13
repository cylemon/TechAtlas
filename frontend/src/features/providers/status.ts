import type { Provider, ProviderStatus } from "../../lib/types";

export function providerStatusLabel(status: ProviderStatus): string {
  switch (status) {
    case "CONNECTED":
      return "✓ 已连接";
    case "NEEDS_RETEST":
      return "待复测";
    case "TEST_FAILED":
      return "连接失败";
    case "NO_KEY_REQUIRED":
      return "无需密钥";
    case "NOT_CONFIGURED":
    default:
      return "未设置";
  }
}

export function providerStatusClass(status: ProviderStatus): string {
  switch (status) {
    case "CONNECTED":
      return "text-verified font-semibold";
    case "NEEDS_RETEST":
      return "text-review font-semibold";
    case "TEST_FAILED":
      return "text-danger font-semibold";
    case "NO_KEY_REQUIRED":
    case "NOT_CONFIGURED":
    default:
      return "text-muted";
  }
}

export function savedKeyStatusLabel(provider: Provider): string {
  if (provider.status === "NEEDS_RETEST") return "已保存 · 待复测";
  if (provider.status === "TEST_FAILED") return "已保存 · 连接失败";
  if (provider.status === "CONNECTED") return "✓ 已验证并保存";
  return "已保存";
}

export function savedKeyStatusClass(provider: Provider): string {
  if (provider.status === "NEEDS_RETEST") return "text-review font-semibold";
  if (provider.status === "TEST_FAILED") return "text-danger font-semibold";
  if (provider.status === "CONNECTED") return "text-verified font-semibold";
  return "text-muted";
}
