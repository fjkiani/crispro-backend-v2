"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useUser } from "@clerk/nextjs";
import { COMMON_BREEDS, PetFormData } from "@/types/pet";
import { Sidebar } from "@/components/Sidebar";

export default function NewPetPage() {
  const router = useRouter();
  const { user } = useUser();
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState<PetFormData>({
    name: "",
    breed: "",
    weight_kg: 0,
    age_years: undefined,
    braf_status: "unknown",
    msh2_loss: undefined,
  });

  function handleChange(
    e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>
  ) {
    const { name, value } = e.target;
    setForm((prev) => ({
      ...prev,
      [name]:
        name === "weight_kg" || name === "age_years"
          ? parseFloat(value) || undefined
          : value,
    }));
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);

    const pet = {
      id: crypto.randomUUID(),
      owner_id: user?.id || "anonymous",
      species: "dog",
      diagnosis: "TCC",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      ...form,
    };

    // Save to localStorage (replace with Supabase API call in production)
    const existing = JSON.parse(localStorage.getItem("vetonco_pets") || "[]");
    localStorage.setItem("vetonco_pets", JSON.stringify([...existing, pet]));

    router.push(`/pets/${pet.id}/analyze`);
  }

  return (
    <div className="flex min-h-screen bg-gray-50">
      <Sidebar />
      <main className="flex-1 p-8">
        <div className="max-w-lg mx-auto">
          <div className="mb-6">
            <h1 className="text-2xl font-bold text-gray-900">Add patient</h1>
            <p className="text-gray-500 mt-1">
              Enter the dog&apos;s profile to generate TCC drug recommendations
            </p>
          </div>

          <form onSubmit={handleSubmit} className="bg-white border border-gray-100 rounded-xl p-6 space-y-5">
            {/* Name */}
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Patient name *
              </label>
              <input
                name="name"
                value={form.name}
                onChange={handleChange}
                required
                placeholder="e.g. Buddy"
                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>

            {/* Breed */}
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                Breed *
              </label>
              <select
                name="breed"
                value={form.breed}
                onChange={handleChange}
                required
                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="">Select breed</option>
                {COMMON_BREEDS.map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </select>
            </div>

            {/* Weight + Age */}
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Weight (kg) *
                </label>
                <input
                  name="weight_kg"
                  type="number"
                  step="0.1"
                  min="0.5"
                  max="80"
                  value={form.weight_kg || ""}
                  onChange={handleChange}
                  required
                  placeholder="e.g. 8.5"
                  className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Age (years)
                </label>
                <input
                  name="age_years"
                  type="number"
                  step="0.5"
                  min="0"
                  max="25"
                  value={form.age_years || ""}
                  onChange={handleChange}
                  placeholder="e.g. 9"
                  className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>

            {/* BRAF status */}
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                BRAF status
              </label>
              <select
                name="braf_status"
                value={form.braf_status}
                onChange={handleChange}
                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="unknown">Unknown (pending urine assay)</option>
                <option value="BRAF_V595E_positive">BRAF V595E Positive</option>
                <option value="BRAF_WT">BRAF Wild-Type</option>
              </select>
              {form.braf_status === "BRAF_V595E_positive" && (
                <p className="text-xs text-orange-600 mt-1">
                  Note: vemurafenib is CONTRAINDICATED in canine BRAF+ TCC (paradoxical resistance)
                </p>
              )}
            </div>

            {/* MSH2 */}
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">
                MSH2 status
              </label>
              <select
                name="msh2_loss"
                value={
                  form.msh2_loss === true
                    ? "true"
                    : form.msh2_loss === false
                    ? "false"
                    : ""
                }
                onChange={(e) =>
                  setForm((prev) => ({
                    ...prev,
                    msh2_loss:
                      e.target.value === "true"
                        ? true
                        : e.target.value === "false"
                        ? false
                        : undefined,
                  }))
                }
                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="">Unknown</option>
                <option value="true">Biallelic loss confirmed</option>
                <option value="false">Intact (no loss)</option>
              </select>
              {form.msh2_loss === true && (
                <p className="text-xs text-purple-600 mt-1">
                  MSH2 biallelic loss: pembrolizumab may be indicated
                </p>
              )}
            </div>

            <button
              type="submit"
              disabled={saving || !form.name || !form.breed || !form.weight_kg}
              className="w-full bg-blue-600 text-white py-2.5 rounded-lg font-medium hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {saving ? "Saving..." : "Add patient & analyze"}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
