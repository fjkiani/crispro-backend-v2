"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { Sidebar } from "@/components/Sidebar";
import { scoreTCC, TCCScorerResponse, DrugRecommendation } from "@/lib/api";
import { Pet, BRAF_STATUS_LABELS } from "@/types/pet";

const TIER_COLORS: Record<string, string> = {
  A: "bg-green-100 text-green-700 border-green-200",
  B: "bg-blue-100 text-blue-700 border-blue-200",
  C: "bg-gray-100 text-gray-600 border-gray-200",
};

const SCORE_BAR_COLOR = (score: number) => {
  if (score >= 0.85) return "bg-green-500";
  if (score >= 0.7) return "bg-blue-500";
  if (score >= 0.5) return "bg-yellow-500";
  return "bg-gray-300";
};

function DrugCard({ rec, rank }: { rec: DrugRecommendation; rank: number }) {
  if (rec.quarantine_flag) return null;

  return (
    <div className="bg-white border border-gray-100 rounded-xl p-5 hover:border-blue-200 hover:shadow-sm transition-all">
      <div className="flex items-start justify-between mb-3">
        <div className="flex items-center gap-3">
          <span className="w-7 h-7 bg-gray-100 rounded-full flex items-center justify-center text-sm font-bold text-gray-600">
            {rank}
          </span>
          <div>
            <h3 className="font-semibold text-gray-900 capitalize">{rec.drug}</h3>
            <p className="text-xs text-gray-500">{rec.mechanism}</p>
          </div>
        </div>
        <span
          className={`text-xs font-medium px-2 py-1 rounded-full border ${
            TIER_COLORS[rec.evidence_tier] || TIER_COLORS.C
          }`}
        >
          Tier {rec.evidence_tier}
        </span>
      </div>

      {/* Score bar */}
      <div className="mb-3">
        <div className="flex items-center justify-between text-xs text-gray-500 mb-1">
          <span>Fit score</span>
          <span className="font-medium text-gray-900">{(rec.score * 100).toFixed(0)}%</span>
        </div>
        <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full ${SCORE_BAR_COLOR(rec.score)}`}
            style={{ width: `${rec.score * 100}%` }}
          />
        </div>
      </div>

      {/* Target genes */}
      <div className="flex flex-wrap gap-1 mb-3">
        {rec.target_genes.slice(0, 4).map((g) => (
          <span key={g} className="text-xs bg-gray-50 border border-gray-100 px-2 py-0.5 rounded">
            {g}
          </span>
        ))}
      </div>

      {/* Flags */}
      <div className="flex gap-2 flex-wrap">
        {rec.braf_required && (
          <span className="text-xs bg-orange-50 text-orange-600 px-2 py-0.5 rounded">BRAF+</span>
        )}
        {rec.msh2_required && (
          <span className="text-xs bg-purple-50 text-purple-600 px-2 py-0.5 rounded">MSH2-</span>
        )}
        {rec.breed_bonus_applied && (
          <span className="text-xs bg-blue-50 text-blue-600 px-2 py-0.5 rounded">Breed bonus</span>
        )}
      </div>
    </div>
  );
}

export default function AnalyzePage() {
  const params = useParams();
  const router = useRouter();
  const petId = params.id as string;

  const [pet, setPet] = useState<Pet | null>(null);
  const [result, setResult] = useState<TCCScorerResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const pets: Pet[] = JSON.parse(localStorage.getItem("vetonco_pets") || "[]");
    const found = pets.find((p) => p.id === petId);
    if (found) {
      setPet(found);
    }
  }, [petId]);

  async function runAnalysis() {
    if (!pet) return;
    setLoading(true);
    setError(null);
    try {
      const res = await scoreTCC({
        pet_id: pet.id,
        breed: pet.breed,
        weight_kg: pet.weight_kg,
        braf_status: pet.braf_status,
        msh2_loss: pet.msh2_loss,
      });
      setResult(res);
      // Cache session_id for recipe generation
      localStorage.setItem(`vetonco_session_${petId}`, res.session_id);
      localStorage.setItem(`vetonco_recs_${petId}`, JSON.stringify(res.recommendations));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Analysis failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (pet) {
      runAnalysis();
    }
  }, [pet]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!pet) {
    return (
      <div className="flex min-h-screen bg-gray-50">
        <Sidebar />
        <main className="flex-1 p-8 flex items-center justify-center">
          <p className="text-gray-500">Patient not found. <Link href="/dashboard" className="text-blue-600">Back to dashboard</Link></p>
        </main>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-gray-50">
      <Sidebar />
      <main className="flex-1 p-8">
        {/* Header */}
        <div className="flex items-start justify-between mb-6">
          <div>
            <div className="flex items-center gap-2 text-sm text-gray-500 mb-1">
              <Link href="/dashboard" className="hover:text-gray-700">Dashboard</Link>
              <span>/</span>
              <span>{pet.name}</span>
              <span>/</span>
              <span>Analyze</span>
            </div>
            <h1 className="text-2xl font-bold text-gray-900">{pet.name}</h1>
            <p className="text-gray-500 mt-0.5">
              {pet.breed} · {pet.weight_kg} kg · {BRAF_STATUS_LABELS[pet.braf_status]}
              {pet.msh2_loss === true && " · MSH2 biallelic loss"}
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={runAnalysis}
              disabled={loading}
              className="text-sm border border-gray-200 px-4 py-2 rounded-lg hover:border-gray-300 disabled:opacity-50"
            >
              {loading ? "Analyzing..." : "Re-analyze"}
            </button>
            {result && (
              <Link
                href={`/pets/${petId}/recipe`}
                className="text-sm bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
              >
                Generate recipe
              </Link>
            )}
          </div>
        </div>

        {/* Error */}
        {error && (
          <div className="bg-red-50 border border-red-200 rounded-xl p-4 mb-6">
            <p className="text-sm text-red-700">
              <strong>Backend connection error:</strong> {error}
            </p>
            <p className="text-xs text-red-500 mt-1">
              Make sure crispro-backend-v2 is running on port 8000.
            </p>
          </div>
        )}

        {/* Loading */}
        {loading && (
          <div className="bg-white border border-gray-100 rounded-xl p-12 text-center">
            <div className="text-4xl mb-4 animate-pulse">🧬</div>
            <p className="text-gray-600 font-medium">Running TCC analysis...</p>
            <p className="text-sm text-gray-400 mt-1">
              Scoring {pet.breed} profile against GSE110661 expression data
            </p>
          </div>
        )}

        {/* Results */}
        {result && !loading && (
          <>
            {/* Subtype + session info */}
            <div className="grid grid-cols-3 gap-4 mb-6">
              <div className="bg-white border border-gray-100 rounded-xl p-4">
                <p className="text-xs text-gray-500 uppercase tracking-wide mb-1">Subtype</p>
                <p className="text-lg font-bold text-gray-900 capitalize">{result.subtype}</p>
                <p className="text-xs text-gray-400">
                  {(result.subtype_confidence * 100).toFixed(0)}% confidence
                </p>
              </div>
              <div className="bg-white border border-gray-100 rounded-xl p-4">
                <p className="text-xs text-gray-500 uppercase tracking-wide mb-1">BRAF status</p>
                <p className="text-lg font-bold text-gray-900">
                  {result.braf_status === "BRAF_V595E_positive"
                    ? "BRAF+"
                    : result.braf_status === "BRAF_WT"
                    ? "BRAF-WT"
                    : "Unknown"}
                </p>
              </div>
              <div className="bg-white border border-gray-100 rounded-xl p-4">
                <p className="text-xs text-gray-500 uppercase tracking-wide mb-1">Drugs ranked</p>
                <p className="text-lg font-bold text-gray-900">
                  {result.recommendations.filter((r) => !r.quarantine_flag).length}
                </p>
                <p className="text-xs text-gray-400">
                  {result.quarantined_drugs.length} quarantined
                </p>
              </div>
            </div>

            {/* Drug recommendations */}
            <h2 className="text-lg font-semibold text-gray-900 mb-4">Drug recommendations</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 mb-6">
              {result.recommendations
                .filter((r) => !r.quarantine_flag)
                .map((rec) => (
                  <DrugCard key={rec.drug} rec={rec} rank={rec.rank} />
                ))}
            </div>

            {/* Quarantined drugs */}
            {result.quarantined_drugs.length > 0 && (
              <div className="bg-red-50 border border-red-100 rounded-xl p-4">
                <p className="text-sm font-medium text-red-700 mb-1">
                  Quarantined drugs — DO NOT USE
                </p>
                <p className="text-xs text-red-600">
                  {result.quarantined_drugs.join(", ")} — insufficient evidence or paradoxical resistance in canine TCC
                </p>
              </div>
            )}

            {/* Action buttons */}
            <div className="flex gap-3 mt-6">
              <Link
                href={`/pets/${petId}/dosage`}
                className="flex-1 text-center bg-white border border-gray-200 text-gray-700 py-3 rounded-xl font-medium hover:border-blue-300 hover:text-blue-600 transition-colors"
              >
                Calculate dosage
              </Link>
              <Link
                href={`/pets/${petId}/recipe`}
                className="flex-1 text-center bg-blue-600 text-white py-3 rounded-xl font-medium hover:bg-blue-700 transition-colors"
              >
                Generate recipe card
              </Link>
              <Link
                href={`/pets/${petId}/tests/new`}
                className="flex-1 text-center bg-white border border-gray-200 text-gray-700 py-3 rounded-xl font-medium hover:border-blue-300 hover:text-blue-600 transition-colors"
              >
                Log test results
              </Link>
            </div>

            {/* RUO footer */}
            <p className="text-xs text-gray-400 text-center mt-6">
              Session {result.session_id} · {new Date(result.scored_at).toLocaleString()} · Research Use Only
            </p>
          </>
        )}
      </main>
    </div>
  );
}
