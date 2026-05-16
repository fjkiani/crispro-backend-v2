"use client";

import Link from "next/link";
import { useAuth, UserButton } from "@clerk/nextjs";

export default function LandingPage() {
  const { isSignedIn } = useAuth();

  return (
    <div className="min-h-screen bg-white">
      {/* Nav */}
      <nav className="border-b border-gray-100 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 bg-blue-600 rounded-lg flex items-center justify-center">
            <span className="text-white font-bold text-sm">V</span>
          </div>
          <span className="font-semibold text-gray-900">VetOnco</span>
        </div>
        <div className="flex items-center gap-4">
          <Link href="/pricing" className="text-sm text-gray-600 hover:text-gray-900">
            Pricing
          </Link>
          {!isSignedIn ? (
            <>
              <Link href="/sign-in" className="text-sm text-gray-600 hover:text-gray-900">
                Sign in
              </Link>
              <Link
                href="/sign-up"
                className="text-sm bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
              >
                Get started
              </Link>
            </>
          ) : (
            <>
              <Link
                href="/dashboard"
                className="text-sm bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
              >
                Dashboard
              </Link>
              <UserButton />
            </>
          )}
        </div>
      </nav>

      {/* Hero */}
      <section className="max-w-5xl mx-auto px-6 pt-20 pb-16 text-center">
        <div className="inline-flex items-center gap-2 bg-blue-50 text-blue-700 text-xs font-medium px-3 py-1 rounded-full mb-6">
          <span className="w-1.5 h-1.5 bg-blue-500 rounded-full"></span>
          Research Use Only — Canine TCC/UC
        </div>
        <h1 className="text-5xl font-bold text-gray-900 mb-6 leading-tight">
          Precision oncology for<br />
          <span className="text-blue-600">canine bladder cancer</span>
        </h1>
        <p className="text-xl text-gray-600 mb-10 max-w-2xl mx-auto">
          Evidence-based drug recommendations, weight-adjusted dosing, and vet pharmacist
          recipe cards — powered by GSE110661 expression data and published canine TCC literature.
        </p>
        <div className="flex items-center justify-center gap-4">
          <Link
            href="/sign-up"
            className="bg-blue-600 text-white px-8 py-3 rounded-lg font-medium hover:bg-blue-700 text-lg"
          >
            Start free trial
          </Link>
          <Link
            href="/pricing"
            className="text-gray-600 px-8 py-3 rounded-lg font-medium hover:text-gray-900 border border-gray-200 hover:border-gray-300 text-lg"
          >
            View pricing
          </Link>
        </div>
      </section>

      {/* Features */}
      <section className="max-w-5xl mx-auto px-6 py-16">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
          {[
            {
              icon: "🧬",
              title: "TCC Drug Scoring",
              desc: "Ranked drug recommendations (piroxicam, toceranib, trametinib, and more) based on BRAF status, breed, and MSH2 loss.",
            },
            {
              icon: "⚖️",
              title: "Weight-Based Dosing",
              desc: "Canine-specific mg/kg dosing with BSA calculation, renal/hepatic adjustments, and dose caps from published literature.",
            },
            {
              icon: "📋",
              title: "Vet Pharmacist Recipe",
              desc: "Printable recipe cards with compounding notes, storage requirements, monitoring schedules, and drug interaction flags.",
            },
            {
              icon: "🔬",
              title: "Test Result Analysis",
              desc: "VCOG-CTCAE v1.1 grading for CBC, chemistry, urinalysis, BRAF urine assay, and imaging — with drug adjustment flags.",
            },
            {
              icon: "📈",
              title: "Trend Monitoring",
              desc: "Track biomarkers over time. Automatic alerts for neutropenia, nephrotoxicity, hepatotoxicity, and tumor progression.",
            },
            {
              icon: "🧪",
              title: "ChEMBL Enrichment",
              desc: "Compound data: CHEMBL ID, molecular weight, SMILES, IC50 (canine), plasma Cmax, and achievability gap ratio.",
            },
          ].map((f) => (
            <div key={f.title} className="p-6 border border-gray-100 rounded-xl hover:border-blue-100 hover:bg-blue-50/30 transition-colors">
              <div className="text-3xl mb-3">{f.icon}</div>
              <h3 className="font-semibold text-gray-900 mb-2">{f.title}</h3>
              <p className="text-sm text-gray-600 leading-relaxed">{f.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Evidence banner */}
      <section className="bg-gray-50 border-y border-gray-100 py-12">
        <div className="max-w-5xl mx-auto px-6 text-center">
          <p className="text-sm text-gray-500 mb-4 uppercase tracking-wide font-medium">Evidence base</p>
          <div className="flex flex-wrap items-center justify-center gap-8 text-sm text-gray-600">
            <span>GSE110661 (Dhawan 2018, n=33)</span>
            <span className="text-gray-300">|</span>
            <span>London 2009 (toceranib)</span>
            <span className="text-gray-300">|</span>
            <span>Knapp 1994 (piroxicam)</span>
            <span className="text-gray-300">|</span>
            <span>Jung 2021 (sorafenib)</span>
            <span className="text-gray-300">|</span>
            <span>VCOG-CTCAE v1.1</span>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="max-w-5xl mx-auto px-6 py-8 text-center text-xs text-gray-400">
        <p>VetOnco — Research Use Only. Not for clinical use without veterinary oncologist review.</p>
        <p className="mt-1">Powered by CrisPRO canine TCC module. &copy; 2026</p>
      </footer>
    </div>
  );
}
