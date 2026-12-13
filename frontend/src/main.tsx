import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { App } from "./App";
import { ToastProvider } from "./components/Toast";
import { THEME_STORAGE_KEY, isThemeId } from "./lib/themes";
import "./styles/index.css";

// Every file in styles/themes/ is one palette; adding a theme file is enough.
import.meta.glob("./styles/themes/*.css", { eager: true });

// Apply the saved theme before the first render so a non-default theme does
// not flash the warm-sunset palette.
try {
  const savedTheme = window.localStorage.getItem(THEME_STORAGE_KEY);
  if (isThemeId(savedTheme)) {
    document.documentElement.dataset.theme = savedTheme;
  }
} catch {
  // Keep the default theme when storage is unavailable.
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <App />
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
);
