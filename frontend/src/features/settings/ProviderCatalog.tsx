import { ProviderIcon } from "../../components/ProviderIcon";
import type { Provider } from "../../lib/types";
import {
  providerStatusClass,
  providerStatusLabel,
} from "../providers/status";

interface ProviderCatalogProps {
  providers: Provider[];
  onSelect: (providerId: string) => void;
}

export function ProviderCatalog({
  providers,
  onSelect,
}: ProviderCatalogProps) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {providers.map((provider) => (
        <button
          key={provider.provider_id}
          type="button"
          onClick={() => onSelect(provider.provider_id)}
          className="atlas-card group flex w-full items-center justify-between gap-3 p-4 text-left"
        >
          <span className="flex min-w-0 items-center gap-3">
            <ProviderIcon providerId={provider.provider_id} />
            <span className="flex min-w-0 flex-col gap-1">
              <span className="truncate text-body font-bold tracking-tight text-primary">
                {provider.name}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 truncate text-caption font-medium ${providerStatusClass(
                  provider.status,
                )}`}
              >
                <span className="atlas-status-dot" />
                <span className="truncate">
                  {providerStatusLabel(provider.status)}
                </span>
              </span>
            </span>
          </span>
          <span className="shrink-0 text-title text-muted transition-transform group-hover:translate-x-0.5">
            ›
          </span>
        </button>
      ))}
    </div>
  );
}
