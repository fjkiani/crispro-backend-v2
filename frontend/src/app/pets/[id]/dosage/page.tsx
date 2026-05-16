"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { Sidebar } from "@/components/Sidebar";
import { computePanelDosage, PanelDosageResponse, DosageResult } from "@/lib/api";
import { Pet } from "@/types/pet";

const GATE_COLORS: Record<string, string> = {
  DOSED: "bg-green-100 text-green-700",
  CONTRAINDICATED: "bg-red-100 text-red-700",
  PARTIAL: "bg-yellow-100 text-yellow-700",
};

function DosageCard({ drug, result }: { drug: string; result: DosageResult }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="bg-white border border-gray-100 rounded-xl overflow-hidden">
      <div
        className="p-5 cursor-pointer hover:bg-gray-50"
        onClick={() => setExpanded(!expanded)}
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div>
              <h3 className="font-semibold text-gray-900 capitalize">{drug}</h3>
              <p className="text-sm text-gray-500">
                {result.adjusted_dose_mg} mg · {result.route} · {result.frequency}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span
              className={`text-xs font-medium px-2 py-1 rounded-full ${
                GATE_COLORS[result.gate_status] || GATE_COLORS.PARTIAL
              }`}
            >
              {result.gate_status}
            </span>
            <span className="text-gray-400 text-sm">{expanded ? "▲" : "▼"}</span>
          </div>
        </div>
      </div>

      {expanded && (
        <div className="border-t border-gray-100 p-5 space-y-4 bg-gray-50">
          {/* Dose details */}
          <div className="grid grid-cols-2 gap-4 text-sm">
            <div>
              <p className="text-gray-500 text-xs mb-1">Base dose</p>
              <p className="font-medium">{result.dose_mg} mg</p>
            </div>
            <div>
              <p className="text-gray-500 text-xs mb-1">Adjusted dose</p>
              <p className="font-medium">{result.adjusted_dose_mg} mg</p>
            </div>
            <div>
              <p className="text-gray-500 text-xs mb-1">Per kg</p>
              <p className="font-medium">
                {result.dose_per_kg ? `${result.dose_per_kg} mg/kg` : "BSA-based"}
              </p>
            </div>
            <div>
              <p className="text-gray-500 text-xs mb-1">BSA</p>
              <p className="font-medium">{result.bsa_m2} m²</p>
            </div>
            <div>
              <p className="text-gray-500 text-xs mb-1">With food</p>
              <p className="font-medium">{result.with_food ? "Yes" : "No (fasted)"}</p>
            </div>
            <div>
              <p className="text-gray-500 text-xs mb-1">Tier</p>
              <p className="font-medium">Tier {result.tier}</p>
            </div>
          </div>

          {/* Compounding note */}
          <div>
            <p className="text-xs font-medium text-gray-700 mb-1">Compounding note</p>
            <p className="text-xs text-gray-600 bg-white border border-gray-100 rounded-lg p-3">
              {result.compounding_note}
            </p>
          </div>

          {/* Monitoring */}
          <div>
            <p className="text-xs font-medium text-gray-700 mb-1">Monitoring required</p>
            <div className="flex flex-wrap gap-1">
              {result.monitoring.map((m) => (
                <span key={m} className="text-xs bg-blue-50 text-blue-600 px-2 py-0.5 rounded">
                  {m}
                </span>
              ))}
            </div>
          </div>

          {/* Safety flags */}
          {result.safety_flags.length > 0 && (
            <div>
              <p className="text-xs font-medium text-orange-700 mb-1">Safety flags</p>
              {result.safety_flags.map((f, i) => (
                <p key={i} className="text-xs text-orange-600 bg-orange-50 rounded px-2 py-1 mb-1">
                  ⚠ {f}
                </p>
              ))}
            </div>
          )}

          {/* Contraindications */}
          {result.contraindications_triggered.length > 0 && (
            <div>
              <p className="text-xs font-medium text-red-700 mb-1">Contraindications</p>
              {result.contraindications_triggered.map((c, i) => (
                <p key={i} className="text-xs text-red-600 bg-red-50 rounded px-2 py-1 mb-1">
                  ✗ {c}
                </p>
              ))}
            </div>
          )}

          {/* Evidence */}
          <div>
            <p className="text-xs text-gray-400">
              Evidence: {result.evidence_refs.join(" · ")}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

export default function DosagePage() {
  const params = useParams();
  const petId = params.id as string;

  const [pet, setPet] = useState<Pet | null>(null);
  const [result, setResult] = useState<PanelDosageResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Lab values state
  const [labs, setLabs] = useState({
    creatinine_mg_dl: "",
    bun_mg_dl: "",
    alt_u_l: "",
    ast_u_l: "",
  });

  useEffect(() => {
    const pets: Pet[] = JSON.parse(localStorage.getItem("vetonco_pets") || "[]");
    const found = pets.find((p) => p.id === petId);
    if (found) setPet(found);
  }, [petId]);

  async function computeDosage() {
    if (!pet) return;
    setLoading(true);
    setError(null);
    try {
      const res = await computePanelDosage({
        weight_kg: pet.weight_kg,
        braf_status: pet.braf_status,
        msh2_loss: pet.msh2_loss,
        creatinine_mg_dl: labs.creatinine_mg_dl ? parseFloat(labs.creatinine_mg_dl) : undefined,
        bun_mg_dl: labs.bun_mg_dl ? parseFloat(labs.bun_mg_dl) : undefined,
        alt_u_l: labs.alt_u_l ? parseFloat(labs.alt_u_l) : undefined,
        ast_u_l: labs.ast_u_l ? parseFloat(labs.ast_u_l) : undefined,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Dosage computation failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (pet) computeDosage();
  }, [pet]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!pet) return null;

  return (
    <div className="flex min-h-screen bg-gray-50">
      <Sidebar />
      <main className="flex-1 p-8">
        <div className="flex items-center gap-2 text-sm text-gray-500 mb-1">
          <Link href="/dashboard" className="hover:text-gray-700">Dashboard</Link>
          <span>/</span>
          <span>{pet.name}</span>
          <span>/</span>
          <span>Dosage</span>
        </div>
        <h1 className="text-2xl font-bold text-gray-900 mb-1">Weight-based dosing</h1>
        <p className="text-gray-500 mb-6">
          {pet.name} · {pet.weight_kg} kg · BSA = {(0.101 * Math.pow(pet.weight_kg, 0.667)).toFixed(3)} m²
        </p>

        {/* Lab values form */}
        <div className="bg-white border border-gray-100 rounded-xl p-5 mb-6">
          <h2 className="text-sm font-semibold text-gray-700 mb-3">
            Lab values (optional — for renal/hepatic adjustment)
          </h2>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[
              { key: "creatinine_mg_dl", label: "Creatinine (mg/dL)", placeholder: "e.g. 1.1" },
              { key: "bun_mg_dl", label: "BUN (mg/dL)", placeholder: "e.g. 18" },
              { key: "alt_u_l", label: "ALT (U/L)", placeholder: "e.g. 45" },
              { key: "ast_u_l", label: "AST (U/L)", placeholder: "e.g. 30" },
            ].map((field) => (
              <div key={field.key}>
                <label className="block text-xs text-gray-500 mb-1">{field.label}</label>
                <input
                  type="number"
                  step="0.1"
                  value={labs[field.key as keyof typeof labs]}
                  onChange={(e) =>
                    setLabs((prev) => ({ ...prev, [field.key]: e.target.value }))
                  }
                  placeholder={field.placeholder}
                  className="w-full border border-gray-200 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            ))}
          </div>
          <button
            onClick={computeDosage}
            disabled={loading}
            className="mt-3 text-sm bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 disabled:opacity-50"
          >
            {loading ? "Computing..." : "Recalculate"}
          </button>
        </div>

        {error && (
          <div className="bg-red-50 border border-red-200 rounded-xl p-4 mb-6">
            <p className="text-sm text-red-700">{error}</p>
          </div>
        )}

        {result && (
          <div className="space-y-3">
            {Object.entries(result.dosages).map(([drug, dosage]) => (
              <DosageCard key={drug} drug={drug} result={dosage} />
            ))}
          </div>
        )}

        <div className="flex gap-3 mt-6">
          <Link
            href={`/pets/${petId}/recipe`}
            className="flex-1 text-center bg-blue-600 text-white py-3 rounded-xl font-medium hover:bg-blue-700"
          >
            Generate recipe card
          </Link>
          <Link
            href={`/pets/${petId}/tests/new`}
            className="flex-1 text-center bg-white border border-gray-200 text-gray-700 py-3 rounded-xl font-medium hover:border-blue-300"
          >
            Log test results
          </Link>
        </div>
      </main>
    </div>
  );
}
