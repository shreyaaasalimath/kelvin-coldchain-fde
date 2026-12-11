import "./globals.css";
import type { ReactNode } from "react";
export const metadata = { title: "Kelvin — cold-chain excursion disposition", description: "Portfolio project. All customer data is simulated." };
export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
