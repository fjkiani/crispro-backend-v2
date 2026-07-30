export interface Pet {
  id: string;
  owner_id: string;
  name: string;
  species: string;
  breed: string;
  weight_kg: number;
  age_years?: number;
  diagnosis: string;
  braf_status: "BRAF_V595E_positive" | "BRAF_WT" | "unknown";
  msh2_loss?: boolean;
  created_at: string;
  updated_at: string;
}

export interface PetFormData {
  name: string;
  breed: string;
  weight_kg: number;
  age_years?: number;
  braf_status: "BRAF_V595E_positive" | "BRAF_WT" | "unknown";
  msh2_loss?: boolean;
}

export const BRAF_STATUS_LABELS: Record<string, string> = {
  BRAF_V595E_positive: "BRAF V595E Positive",
  BRAF_WT: "BRAF Wild-Type",
  unknown: "Unknown",
};

export const COMMON_BREEDS = [
  "Scottish Terrier",
  "West Highland White Terrier",
  "Shetland Sheepdog",
  "Beagle",
  "Labrador Retriever",
  "Golden Retriever",
  "German Shepherd",
  "Mixed Breed",
  "Other",
];
