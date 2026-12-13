import { useId, useMemo } from "react";

import { PROVIDER_ICONS } from "./providerIcons";

interface ProviderIconProps {
  providerId: string;
  small?: boolean;
}

/**
 * Brand marks contain fixed <defs> ids (MiniMax, Qwen gradients). Multiple
 * copies coexist in the catalog, detail view and Atlas selector, so every
 * instance suffixes all ids to keep url(#...) references local.
 */
export function ProviderIcon({ providerId, small = false }: ProviderIconProps) {
  const instanceId = useId().replace(/[^a-zA-Z0-9_-]/g, "");

  const svg = useMemo(() => {
    const raw = PROVIDER_ICONS[providerId] ?? "";
    if (!raw) return "";
    return raw.replace(
      /(id="|url\(#)([^")]+)/g,
      (_match, prefix: string, id: string) => `${prefix}${id}-${instanceId}`,
    );
  }, [providerId, instanceId]);

  return (
    <span
      className={`provider-icon${small ? " provider-icon-sm" : ""}`}
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
