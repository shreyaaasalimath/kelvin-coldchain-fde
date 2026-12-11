import type { Config } from "tailwindcss";
export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: { extend: { colors: { ink: "#0f172a", frost: "#e0f2fe", brand: { 500: "#0ea5e9", 600: "#0284c7", 700: "#0369a1" } },
    fontFamily: { sans: ["ui-sans-serif", "system-ui", "Segoe UI", "Inter", "sans-serif"] } } },
  plugins: [],
} satisfies Config;
