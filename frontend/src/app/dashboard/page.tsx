"use client";

import { useUser } from "@clerk/nextjs";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Pet } from "@/types/pet";

// In production this would fetch from Supabase via API
function usePets(): { pets: Pet[]; loading: boolean } {
  const [pets, setPets] = useState<Pet[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Load from localStorage for demo (replace with Supabase in production)
    const stored = localStorage.getItem("vetonco_pets");
    if (stored) {
      try {
        setPets(JSON.parse(stored));
      } catch {}
    }
    setLoading(false);
  }, []);

  return { pets, loading };
}

const BRAF_COLORS: Record<string, string> = {
  BRAF_V595E_positive: "bg-orange-100 text-orange-700",
  BRAF_WT: "bg-green-100 text-green-700",
  unknown: "bg-gray-100 text-gray-600",
};

const BRAF_LABELS: Record<string, string> = {
  BRAF_V595E_positive: "BRAF+",
  BRAF_WT: "BRAF-WT",
  unknown: "BRAF?",
};

export default function DashboardPage() {
  const { user } = useUser();
  const { pets, loading } = usePets();

  return (
    <div className="p-8">
      {/* Header */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            Welcome back{user?.firstName ? `, ${user.firstName}` : ""}
          </h1>
          <p className="text-gray-500 mt-1">
            {pets.length === 0
              ? "Add your first patient to get started"
              : `${pets.length} patient${pets.length !== 1 ? "s" : ""} in your practice`}
          </p>
        </div>
        <Link
          href="/pets/new"
          className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700"
        >
          + Add patient
        </Link>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-3 gap-4 mb-8">
        {[
          { label: "Total patients", value: pets.length },
          { label: "BRAF+ patients", value: pets.filter((p) => p.braf_status === "BRAF_V595E_positive").length },
          { label: "MSH2 loss confirmed", value: pets.filter((p) => p.msh2_loss === true).length },
        ].map((stat) => (
          <div key={stat.label} className="bg-white border border-gray-100 rounded-xl p-5">
            <p className="text-3xl font-bold text-gray-900">{stat.value}</p>
            <p className="text-sm text-gray-500 mt-1">{stat.label}</p>
          </div>
        ))}
      </div>

      {/* Patient list */}
      {loading ? (
        <div className="text-center py-12 text-gray-400">Loading...</div>
      ) : pets.length === 0 ? (
        <div className="bg-white border border-dashed border-gray-200 rounded-xl p-12 text-center">
          <div className="text-4xl mb-4">🐕</div>
          <h3 className="font-semibold text-gray-900 mb-2">No patients yet</h3>
          <p className="text-gray-500 text-sm mb-6">
            Add a dog profile to start generating TCC drug recommendations
          </p>
          <Link
            href="/pets/new"
            className="bg-blue-600 text-white px-6 py-2 rounded-lg text-sm font-medium hover:bg-blue-700"
          >
            Add first patient
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {pets.map((pet) => (
            <div
              key={pet.id}
              className="bg-white border border-gray-100 rounded-xl p-5 hover:border-blue-200 hover:shadow-sm transition-all"
            >
              <div className="flex items-start justify-between mb-3">
                <div>
                  <h3 className="font-semibold text-gray-900">{pet.name}</h3>
                  <p className="text-sm text-gray-500">{pet.breed}</p>
                </div>
                <span
                  className={`text-xs font-medium px-2 py-1 rounded-full ${
                    BRAF_COLORS[pet.braf_status] || BRAF_COLORS.unknown
                  }`}
                >
                  {BRAF_LABELS[pet.braf_status] || "BRAF?"}
                </span>
              </div>
              <div className="text-sm text-gray-600 mb-4">
                <span>{pet.weight_kg} kg</span>
                {pet.age_years && <span className="ml-3">{pet.age_years} yr</span>}
                {pet.msh2_loss && (
                  <span className="ml-3 text-purple-600 font-medium">MSH2-</span>
                )}
              </div>
              <div className="flex gap-2">
                <Link
                  href={`/pets/${pet.id}/analyze`}
                  className="flex-1 text-center text-xs bg-blue-600 text-white py-2 rounded-lg hover:bg-blue-700"
                >
                  Analyze
                </Link>
                <Link
                  href={`/pets/${pet.id}/tests/new`}
                  className="flex-1 text-center text-xs border border-gray-200 text-gray-600 py-2 rounded-lg hover:border-gray-300"
                >
                  Log test
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
