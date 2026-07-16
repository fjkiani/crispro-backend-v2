"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { Sidebar } from "@/components/Sidebar";
import { generateRecipe, RecipeResponse } from "@/lib/api";
import { Pet } from "@/types/pet";

export default function RecipePage() {
  const params = useParams();
  const petId = params.id as string;

  const [pet, setPet] = useState<Pet | null>(null);
  const [recipe, setRecipe] = useState<RecipeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const pets: Pet[] = JSON.parse(localStorage.getItem("vetonco_pets") || "[]");
    const found = pets.find((p) => p.id === petId);
    if (found) setPet(found);
  }, [petId]);

  async function generateCard() {
    if (!pet) return;
    setLoading(true);
    setError(null);

    try {
      const recs = JSON.parse(localStorage.getItem(`vetonco_recs_${petId}`) || "[]");
      const sessionId = localStorage.getItem(`vetonco_session_${petId}`) || undefined;

      if (recs.length === 0) {
        setError("No recommendations found. Please run analysis first.");
        setLoading(false);
        return;
      }

      const res = await generateRecipe({
        pet_name: pet.name,
        breed: pet.breed,
        weight_kg: pet.weight_kg,
        braf_status: pet.braf_status,
        msh2_loss_confirmed: pet.msh2_loss === true,
        subtype: "unknown",
        session_id: sessionId,
        recommendations: recs,
      });
      setRecipe(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Recipe generation failed");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (pet) generateCard();
  }, [pet]); // eslint-disable-line react-hooks/exhaustive-deps

  function handlePrint() {
    if (!recipe) return;
    const win = window.open("", "_blank");
    if (!win) return;
    win.document.write(`
      <html>
        <head>
          <title>VetOnco Recipe Card — ${pet?.name}</title>
          <style>
            body { font-family: monospace; font-size: 12px; padding: 20px; white-space: pre-wrap; }
          </style>
        </head>
        <body>${recipe.printable_text}</body>
      </html>
    `);
    win.document.close();
    win.print();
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
          <span>Recipe card</span>
        </div>
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-2xl font-bold text-gray-900">Vet pharmacist recipe card</h1>
            <p className="text-gray-500 mt-0.5">
              {pet.name} · {pet.breed} · {pet.weight_kg} kg
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={generateCard}
              disabled={loading}
              className="text-sm border border-gray-200 px-4 py-2 rounded-lg hover:border-gray-300 disabled:opacity-50"
            >
              Regenerate
            </button>
            {recipe && (
              <button
                onClick={handlePrint}
                className="text-sm bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700"
              >
                Print / PDF
              </button>
            )}
          </div>
        </div>

        {error && (
          <div className="bg-red-50 border border-red-200 rounded-xl p-4 mb-6">
            <p className="text-sm text-red-700">{error}</p>
            {error.includes("No recommendations") && (
              <Link
                href={`/pets/${petId}/analyze`}
                className="text-sm text-blue-600 hover:underline mt-2 block"
              >
                Run analysis first
              </Link>
            )}
          </div>
        )}

        {loading && (
          <div className="bg-white border border-gray-100 rounded-xl p-12 text-center">
            <div className="text-4xl mb-4 animate-pulse">📋</div>
            <p className="text-gray-600 font-medium">Generating recipe card...</p>
          </div>
        )}

        {recipe && !loading && (
          <>
            {/* Printable text preview */}
            <div className="bg-white border border-gray-100 rounded-xl overflow-hidden mb-6">
              <div className="bg-gray-50 border-b border-gray-100 px-5 py-3 flex items-center justify-between">
                <p className="text-sm font-medium text-gray-700">Recipe card preview</p>
                <p className="text-xs text-gray-400">Session {recipe.session_id}</p>
              </div>
              <pre className="p-5 text-xs font-mono text-gray-700 whitespace-pre-wrap overflow-auto max-h-[600px]">
                {recipe.printable_text}
              </pre>
            </div>

            {/* Structured recipe items */}
            {Array.isArray((recipe.recipe_card as Record<string, unknown>)?.recipes) && (
              <div className="space-y-4">
                <h2 className="text-lg font-semibold text-gray-900">Drug details</h2>
                {((recipe.recipe_card as Record<string, unknown>).recipes as Array<Record<string, unknown>>)
                  .filter((r) => r.gate_status !== "CONTRAINDICATED")
                  .map((item) => (
                    <div
                      key={item.drug as string}
                      className="bg-white border border-gray-100 rounded-xl p-5"
                    >
                      <div className="flex items-center justify-between mb-3">
                        <h3 className="font-semibold text-gray-900 capitalize">
                          #{item.rank as number} {item.drug as string}
                        </h3>
                        <span className="text-xs bg-blue-50 text-blue-600 px-2 py-1 rounded">
                          Tier {item.evidence_tier as string}
                        </span>
                      </div>
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm mb-3">
                        <div>
                          <p className="text-xs text-gray-500">Dose</p>
                          <p className="font-medium">{item.adjusted_dose_mg as number} mg</p>
                        </div>
                        <div>
                          <p className="text-xs text-gray-500">Route</p>
                          <p className="font-medium">{item.route as string}</p>
                        </div>
                        <div>
                          <p className="text-xs text-gray-500">Frequency</p>
                          <p className="font-medium">{item.frequency as string}</p>
                        </div>
                        <div>
                          <p className="text-xs text-gray-500">With food</p>
                          <p className="font-medium">{item.with_food ? "Yes" : "No"}</p>
                        </div>
                      </div>
                      <p className="text-xs text-gray-600 bg-gray-50 rounded-lg p-3">
                        {item.compounding_note as string}
                      </p>
                    </div>
                  ))}
              </div>
            )}

            <p className="text-xs text-gray-400 text-center mt-6">
              RUO: Research Use Only. Confirm all doses with veterinary oncologist before dispensing.
            </p>
          </>
        )}
      </main>
    </div>
  );
}
