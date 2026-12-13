import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      borderRadius: {
        chip: "var(--radius-chip)",
        control: "var(--radius-control)",
        panel: "var(--radius-panel)",
        pill: "var(--radius-pill)",
      },
      fontFamily: {
        sans: ["var(--font-sans)"],
        mono: ["var(--font-mono)"],
      },
      fontSize: {
        title: ["var(--text-title)", { lineHeight: "var(--leading-title)" }],
        body: ["var(--text-body)", { lineHeight: "var(--leading-body)" }],
        caption: ["var(--text-caption)", { lineHeight: "var(--leading-caption)" }],
      },
      boxShadow: {
        float: "var(--shadow-float)",
      },
    },
  },
  plugins: [],
};

export default config;
