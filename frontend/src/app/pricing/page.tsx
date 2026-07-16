"use client";

import Link from "next/link";
import { useAuth } from "@clerk/nextjs";

const PLANS = [
  {
    name: "Free",
    price: "$0",
    period: "/month",
    description: "For individual pet owners",
    features: [
      "1 patient profile",
      "3 TCC analyses/month",
      "Drug recommendations",
      "Basic dosing calculator",
    ],
    limitations: ["No recipe export", "No test analysis", "No trend charts"],
    cta: "Get started free",
    href: "/sign-up",
    highlight: false,
  },
  {
    name: "Pro",
    price: "$29",
    period: "/month",
    description: "For veterinary oncologists",
    features: [
      "5 patient profiles",
      "Unlimited TCC analyses",
      "Full drug recommendations",
      "Weight-based dosing calculator",
      "Vet pharmacist recipe cards (PDF)",
      "Test result analysis (VCOG-CTCAE)",
      "Trend monitoring & alerts",
      "ChEMBL compound enrichment",
    ],
    limitations: [],
    cta: "Start Pro trial",
    href: "/sign-up?plan=pro",
    highlight: true,
  },
  {
    name: "Clinic",
    price: "$99",
    period: "/month",
    description: "For veterinary practices",
    features: [
      "Unlimited patient profiles",
      "All Pro features",
      "API access",
      "Priority support",
      "Custom breed panels",
      "Multi-user access",
      "Audit logs",
    ],
    limitations: [],
    cta: "Contact us",
    href: "mailto:hello@vetonco.ai",
    highlight: false,
  },
];

export default function PricingPage() {
  const { isSignedIn } = useAuth();

  return (
    <div className="min-h-screen bg-white">
      {/* Nav */}
      <nav className="border-b border-gray-100 px-6 py-4 flex items-center justify-between">
        <Link href="/" className="flex items-center gap-2">
          <div className="w-8 h-8 bg-blue-600 rounded-lg flex items-center justify-center">
            <span className="text-white font-bold text-sm">V</span>
          </div>
          <span className="font-semibold text-gray-900">VetOnco</span>
        </Link>
        <div className="flex items-center gap-4">
          {isSignedIn ? (
            <Link href="/dashboard" className="text-sm text-blue-600 hover:text-blue-700">
              Dashboard
            </Link>
          ) : (
            <Link href="/sign-in" className="text-sm text-gray-600 hover:text-gray-900">
              Sign in
            </Link>
          )}
        </div>
      </nav>

      <div className="max-w-5xl mx-auto px-6 py-16">
        <div className="text-center mb-12">
          <h1 className="text-4xl font-bold text-gray-900 mb-4">Simple, transparent pricing</h1>
          <p className="text-xl text-gray-600">
            Start free. Upgrade when you need recipe cards and test analysis.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          {PLANS.map((plan) => (
            <div
              key={plan.name}
              className={`rounded-2xl p-6 border ${
                plan.highlight
                  ? "border-blue-500 bg-blue-50 shadow-lg shadow-blue-100"
                  : "border-gray-200 bg-white"
              }`}
            >
              {plan.highlight && (
                <div className="text-xs font-bold text-blue-600 uppercase tracking-wide mb-3">
                  Most popular
                </div>
              )}
              <h2 className="text-xl font-bold text-gray-900">{plan.name}</h2>
              <p className="text-sm text-gray-500 mb-4">{plan.description}</p>
              <div className="flex items-baseline gap-1 mb-6">
                <span className="text-4xl font-bold text-gray-900">{plan.price}</span>
                <span className="text-gray-500">{plan.period}</span>
              </div>

              <Link
                href={plan.href}
                className={`block text-center py-2.5 rounded-xl font-medium text-sm mb-6 ${
                  plan.highlight
                    ? "bg-blue-600 text-white hover:bg-blue-700"
                    : "border border-gray-200 text-gray-700 hover:border-gray-300"
                }`}
              >
                {plan.cta}
              </Link>

              <ul className="space-y-2">
                {plan.features.map((f) => (
                  <li key={f} className="flex items-start gap-2 text-sm text-gray-700">
                    <span className="text-green-500 mt-0.5">✓</span>
                    {f}
                  </li>
                ))}
                {plan.limitations.map((l) => (
                  <li key={l} className="flex items-start gap-2 text-sm text-gray-400">
                    <span className="mt-0.5">✗</span>
                    {l}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        <p className="text-center text-xs text-gray-400 mt-12">
          All plans: Research Use Only. Not for clinical use without veterinary oncologist review.
        </p>
      </div>
    </div>
  );
}
