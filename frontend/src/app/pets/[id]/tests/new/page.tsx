"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useUser } from "@clerk/nextjs";
import Link from "next/link";
import { Sidebar } from "@/components/Sidebar";
import { logTestResults, analyzeTests, TestAnalysisResult } from "@/lib/api";
import { Pet } from "@/types/pet";

type TestType = "CBC" | "chemistry" | "urinalysis" | "BRAF_urine" | "imaging";

const TEST_TYPES: { value: TestType; label: string; icon: string }[] = [
  { value: "CBC", label: "Complete Blood Count", icon: "🩸" },
  { value: "chemistry", label: "Chemistry Panel", icon: "🧪" },
  { value: "urinalysis", label: "Urinalysis", icon: "💧" },
  { value: "BRAF_urine", label: "BRAF Urine Assay", icon: "🧬" },
  { value: "imaging", label: "Imaging (US/CT/X-ray)", icon: "📷" },
];

const CBC_FIELDS = [
  { key: "neutrophils_k_ul", label: "Neutrophils (K/µL)", placeholder: "3.0–11.5", step: "0.1" },
  { key: "wbc_k_ul", label: "WBC (K/µL)", placeholder: "6.0–17.0", step: "0.1" },
  { key: "plt_k_ul", label: "Platelets (K/µL)", placeholder: "200–500", step: "1" },
  { key: "hct_pct", label: "Hematocrit (%)", placeholder: "37–55", step: "0.1" },
  { key: "hgb_g_dl", label: "Hemoglobin (g/dL)", placeholder: "12–18", step: "0.1" },
];

const CHEM_FIELDS = [
  { key: "creatinine_mg_dl", label: "Creatinine (mg/dL)", placeholder: "0.5–1.4", step: "0.01" },
  { key: "bun_mg_dl", label: "BUN (mg/dL)", placeholder: "7–27", step: "0.1" },
  { key: "alt_u_l", label: "ALT (U/L)", placeholder: "10–80", step: "1" },
  { key: "ast_u_l", label: "AST (U/L)", placeholder: "10–50", step: "1" },
  { key: "alp_u_l", label: "ALP (U/L)", placeholder: "20–150", step: "1" },
  { key: "albumin_g_dl", label: "Albumin (g/dL)", placeholder: "2.5–4.0", step: "0.1" },
];

const UA_FIELDS = [
  { key: "usg", label: "Specific Gravity", placeholder: "1.015–1.045", step: "0.001" },
  { key: "protein_mg_dl", label: "Protein (mg/dL)", placeholder: "<30", step: "1" },
  { key: "rbc_hpf", label: "RBC (/HPF)", placeholder: "<5", step: "1" },
  { key: "wbc_hpf", label: "WBC (/HPF)", placeholder: "<5", step: "1" },
];

const SEVERITY_COLORS: Record<string, string> = {
  CRITICAL: "bg-red-100 border-red-200 text-red-800",
  HIGH: "bg-orange-100 border-orange-200 text-orange-800",
  MODERATE: "bg-yellow-100 border-yellow-200 text-yellow-800",
  LOW: "bg-blue-100 border-blue-200 text-blue-800",
};

const STATUS_COLORS: Record<string, string> = {
  CRITICAL: "bg-red-600",
  CONCERNING: "bg-orange-500",
  RESPONDING: "bg-green-500",
  PROGRESSING: "bg-red-500",
  STABLE: "bg-green-400",
};

export default function NewTestPage() {
  const params = useParams();
  const router = useRouter();
  const { user } = useUser();
  const petId = params.id as string;

  const [pet, setPet] = useState<Pet | null>(null);
  const [testType, setTestType] = useState<TestType>("CBC");
  const [testDate, setTestDate] = useState(new Date().toISOString().split("T")[0]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [brafResult, setBrafResult] = useState<string>("positive");
  const [brafVaf, setBrafVaf] = useState<string>("");
  const [imagingData, setImagingData] = useState({
    response_category: "",
    tumor_diameter_cm: "",
    prior_diameter_cm: "",
    new_lesions: false,
    lymph_node_involvement: false,
    hydronephrosis: false,
  });

  const [submitting, setSubmitting] = useState(false);
  const [analysis, setAnalysis] = useState<TestAnalysisResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const pets: Pet[] = JSON.parse(localStorage.getItem("vetonco_pets") || "[]");
    const found = pets.find((p) => p.id === petId);
    if (found) setPet(found);
  }, [petId]);

  function buildValues(): Record<string, unknown> {
    if (testType === "BRAF_urine") {
      return {
        result: brafResult,
        allele_fraction: brafVaf ? parseFloat(brafVaf) / 100 : undefined,
      };
    }
    if (testType === "imaging") {
      return {
        response_category: imagingData.response_category || undefined,
        tumor_diameter_cm: imagingData.tumor_diameter_cm
          ? parseFloat(imagingData.tumor_diameter_cm)
          : undefined,
        prior_diameter_cm: imagingData.prior_diameter_cm
          ? parseFloat(imagingData.prior_diameter_cm)
          : undefined,
        new_lesions: imagingData.new_lesions,
        lymph_node_involvement: imagingData.lymph_node_involvement,
        hydronephrosis: imagingData.hydronephrosis,
      };
    }
    // CBC / chemistry / urinalysis
    const result: Record<string, number> = {};
    Object.entries(values).forEach(([k, v]) => {
      if (v !== "") result[k] = parseFloat(v);
    });
    return result;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!pet) return;
    setSubmitting(true);
    setError(null);

    const testValues = buildValues();

    try {
      // Log to backend
      await logTestResults({
        pet_id: petId,
        owner_id: user?.id || "anonymous",
        test_type: testType,
        test_date: testDate,
        values: testValues,
      });

      // Analyze
      const currentDrugs = JSON.parse(
        localStorage.getItem(`vetonco_recs_${petId}`) || "[]"
      ).map((r: { drug: string }) => r.drug);

      const result = await analyzeTests({
        pet_id: petId,
        test_type: testType,
        test_date: testDate,
        values: testValues,
        current_drugs: currentDrugs,
        weight_kg: pet.weight_kg,
        braf_status: pet.braf_status,
      });

      setAnalysis(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Test submission failed");
    } finally {
      setSubmitting(false);
    }
  }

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
          <span>Log test</span>
        </div>
        <h1 className="text-2xl font-bold text-gray-900 mb-1">Log test results</h1>
        <p className="text-gray-500 mb-6">{pet.name} · {pet.breed} · {pet.weight_kg} kg</p>

        {!analysis ? (
          <form onSubmit={handleSubmit} className="max-w-2xl space-y-6">
            {/* Test type selector */}
            <div className="bg-white border border-gray-100 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-gray-700 mb-3">Test type</h2>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                {TEST_TYPES.map((t) => (
                  <button
                    key={t.value}
                    type="button"
                    onClick={() => setTestType(t.value)}
                    className={`flex items-center gap-2 px-3 py-2 rounded-lg text-sm border transition-colors ${
                      testType === t.value
                        ? "bg-blue-600 text-white border-blue-600"
                        : "border-gray-200 text-gray-600 hover:border-blue-300"
                    }`}
                  >
                    <span>{t.icon}</span>
                    <span>{t.label}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Date */}
            <div className="bg-white border border-gray-100 rounded-xl p-5">
              <label className="block text-sm font-medium text-gray-700 mb-2">Test date</label>
              <input
                type="date"
                value={testDate}
                onChange={(e) => setTestDate(e.target.value)}
                className="border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>

            {/* Test-specific fields */}
            <div className="bg-white border border-gray-100 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-gray-700 mb-3">
                {TEST_TYPES.find((t) => t.value === testType)?.label} values
              </h2>

              {(testType === "CBC" ? CBC_FIELDS : testType === "chemistry" ? CHEM_FIELDS : testType === "urinalysis" ? UA_FIELDS : []).length > 0 && (
                <div className="grid grid-cols-2 gap-3">
                  {(testType === "CBC" ? CBC_FIELDS : testType === "chemistry" ? CHEM_FIELDS : UA_FIELDS).map((field) => (
                    <div key={field.key}>
                      <label className="block text-xs text-gray-500 mb-1">{field.label}</label>
                      <input
                        type="number"
                        step={field.step}
                        value={values[field.key] || ""}
                        onChange={(e) =>
                          setValues((prev) => ({ ...prev, [field.key]: e.target.value }))
                        }
                        placeholder={field.placeholder}
                        className="w-full border border-gray-200 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                    </div>
                  ))}
                </div>
              )}

              {testType === "BRAF_urine" && (
                <div className="space-y-3">
                  <div>
                    <label className="block text-xs text-gray-500 mb-1">Result</label>
                    <select
                      value={brafResult}
                      onChange={(e) => setBrafResult(e.target.value)}
                      className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                    >
                      <option value="positive">Positive (BRAF V595E detected)</option>
                      <option value="negative">Negative (not detected)</option>
                      <option value="equivocal">Equivocal</option>
                      <option value="invalid">Invalid</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs text-gray-500 mb-1">
                      Variant allele fraction (%) — optional
                    </label>
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      max="100"
                      value={brafVaf}
                      onChange={(e) => setBrafVaf(e.target.value)}
                      placeholder="e.g. 23.0"
                      className="w-full border border-gray-200 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                    />
                  </div>
                </div>
              )}

              {testType === "imaging" && (
                <div className="space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs text-gray-500 mb-1">Current tumor diameter (cm)</label>
                      <input
                        type="number"
                        step="0.1"
                        value={imagingData.tumor_diameter_cm}
                        onChange={(e) =>
                          setImagingData((p) => ({ ...p, tumor_diameter_cm: e.target.value }))
                        }
                        placeholder="e.g. 3.2"
                        className="w-full border border-gray-200 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                    </div>
                    <div>
                      <label className="block text-xs text-gray-500 mb-1">Prior tumor diameter (cm)</label>
                      <input
                        type="number"
                        step="0.1"
                        value={imagingData.prior_diameter_cm}
                        onChange={(e) =>
                          setImagingData((p) => ({ ...p, prior_diameter_cm: e.target.value }))
                        }
                        placeholder="e.g. 4.0"
                        className="w-full border border-gray-200 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                    </div>
                  </div>
                  <div className="flex gap-4">
                    {[
                      { key: "new_lesions", label: "New lesions" },
                      { key: "lymph_node_involvement", label: "LN involvement" },
                      { key: "hydronephrosis", label: "Hydronephrosis" },
                    ].map((cb) => (
                      <label key={cb.key} className="flex items-center gap-2 text-sm text-gray-600 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={imagingData[cb.key as keyof typeof imagingData] as boolean}
                          onChange={(e) =>
                            setImagingData((p) => ({ ...p, [cb.key]: e.target.checked }))
                          }
                          className="rounded"
                        />
                        {cb.label}
                      </label>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {error && (
              <div className="bg-red-50 border border-red-200 rounded-xl p-4">
                <p className="text-sm text-red-700">{error}</p>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full bg-blue-600 text-white py-3 rounded-xl font-medium hover:bg-blue-700 disabled:opacity-50"
            >
              {submitting ? "Analyzing..." : "Submit & analyze"}
            </button>
          </form>
        ) : (
          /* Analysis results */
          <div className="max-w-2xl space-y-4">
            {/* Overall status */}
            <div className="bg-white border border-gray-100 rounded-xl p-5">
              <div className="flex items-center gap-3 mb-2">
                <div
                  className={`w-3 h-3 rounded-full ${STATUS_COLORS[analysis.overall_status] || "bg-gray-400"}`}
                />
                <h2 className="font-semibold text-gray-900">{analysis.overall_status}</h2>
              </div>
              <p className="text-sm text-gray-600">{analysis.summary}</p>
            </div>

            {/* Alerts */}
            {analysis.alerts.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-sm font-semibold text-gray-700">Alerts</h3>
                {analysis.alerts.map((alert, i) => (
                  <div
                    key={i}
                    className={`border rounded-xl p-4 ${SEVERITY_COLORS[alert.severity] || ""}`}
                  >
                    <div className="flex items-center gap-2 mb-1">
                      <span className="text-xs font-bold uppercase">{alert.severity}</span>
                      <span className="text-xs opacity-60">{alert.category}</span>
                    </div>
                    <p className="text-sm font-medium">{alert.message}</p>
                    <p className="text-xs mt-1 opacity-80">Action: {alert.action}</p>
                    {alert.drug_implicated && (
                      <p className="text-xs mt-0.5 opacity-70">Drug: {alert.drug_implicated}</p>
                    )}
                  </div>
                ))}
              </div>
            )}

            {/* Drug adjustment flags */}
            {analysis.drug_adjustment_flags.length > 0 && (
              <div className="bg-white border border-gray-100 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-700 mb-3">Drug adjustments required</h3>
                <div className="space-y-2">
                  {analysis.drug_adjustment_flags.map((flag, i) => (
                    <div key={i} className="flex items-start gap-3 text-sm">
                      <span
                        className={`text-xs font-bold px-2 py-0.5 rounded ${
                          flag.action === "HOLD" || flag.action === "DISCONTINUE"
                            ? "bg-red-100 text-red-700"
                            : "bg-yellow-100 text-yellow-700"
                        }`}
                      >
                        {flag.action}
                      </span>
                      <div>
                        <p className="font-medium capitalize">{flag.drug}</p>
                        <p className="text-xs text-gray-500">{flag.reason}</p>
                        <p className="text-xs text-gray-400">Urgency: {flag.urgency}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Next test recommendations */}
            {analysis.next_test_recommendations.length > 0 && (
              <div className="bg-white border border-gray-100 rounded-xl p-5">
                <h3 className="text-sm font-semibold text-gray-700 mb-3">Next tests recommended</h3>
                <div className="space-y-2">
                  {analysis.next_test_recommendations.map((rec, i) => (
                    <div key={i} className="flex items-start gap-3 text-sm">
                      <span
                        className={`text-xs font-bold px-2 py-0.5 rounded ${
                          rec.priority === "URGENT"
                            ? "bg-red-100 text-red-700"
                            : rec.priority === "HIGH"
                            ? "bg-orange-100 text-orange-700"
                            : "bg-gray-100 text-gray-600"
                        }`}
                      >
                        {rec.priority}
                      </span>
                      <div>
                        <p className="font-medium">{rec.test_type} in {rec.timing}</p>
                        <p className="text-xs text-gray-500">{rec.reason}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex gap-3">
              <button
                onClick={() => setAnalysis(null)}
                className="flex-1 border border-gray-200 text-gray-600 py-3 rounded-xl font-medium hover:border-gray-300"
              >
                Log another test
              </button>
              <Link
                href={`/pets/${petId}/analyze`}
                className="flex-1 text-center bg-blue-600 text-white py-3 rounded-xl font-medium hover:bg-blue-700"
              >
                Back to analysis
              </Link>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
