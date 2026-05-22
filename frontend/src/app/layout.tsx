import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({ subsets: ["latin"] });

export const metadata: Metadata = {
  title: "CrisPRO — 8D Trial Simulator",
  description: "AI-powered R&D de-risking platform. Match patients to clinical trials using 8D mechanism vectors.",
};

// Conditionally wrap with ClerkProvider only when a real key is present
const CLERK_KEY = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY || "";
const USE_CLERK = CLERK_KEY.startsWith("pk_live_") || CLERK_KEY.startsWith("pk_test_");

let ClerkProviderWrapper: React.ComponentType<{ children: React.ReactNode }>;

if (USE_CLERK) {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { ClerkProvider } = require("@clerk/nextjs");
  ClerkProviderWrapper = ({ children }) => <ClerkProvider>{children}</ClerkProvider>;
} else {
  ClerkProviderWrapper = ({ children }) => <>{children}</>;
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <ClerkProviderWrapper>
      <html lang="en">
        <body className={inter.className}>{children}</body>
      </html>
    </ClerkProviderWrapper>
  );
}
