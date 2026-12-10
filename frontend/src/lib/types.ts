export type Card = {
  id: string; code: string; name: string; project: string | null; developer: string | null;
  country: string; city: string; locality: string | null; latitude: number | null; longitude: number | null;
  location_source: string | null; location_verified: boolean; type: string; type_label: string;
  category: string; listing_type: string; price: number; currency: string; price_period: string;
  price_text: string; price_usd: number; price_usd_text: string; bedrooms: number | null;
  bathrooms: number | null; area: number | null; area_unit: string; construction_status: string;
  status_label: string; possession_date: string | null; availability: string;
  availability_label: string; floors: number | null; tags: string[]; data_source: string;
  demo_status: string | null;
};

export type Detail = Card & {
  address: string | null; carpet_area: number | null; built_up_area: number | null;
  furnishing: string | null; floor: number | null; total_floors: number | null;
  parking: number | null; amenities: string[]; connectivity: string[]; landmarks: string[];
  lifestyle: string[]; investment: Record<string, number | string | null>;
  buyer_profiles: string[]; description: string; features: string[]; usps: string[];
  advantages: string[]; disadvantages: string[]; talking_points: string[];
  price_per_area: number | null; price_per_area_text: string | null;
  locality_median_per_area: number | null;
};

export type Page<T> = { total: number; page?: number; items: T[] };

export type LeadRow = {
  id: string; name: string; phone: string | null; email: string | null; source: string;
  status: string; status_label: string; temperature: string; score: number; agent: string | null;
  agent_id: string | null; locations: string | null; budget: string | null;
  property_types: string | null; city: string | null; next_action: string | null;
  last_contact_at: string | null; created_at: string; data_source: string;
};

export type Facets = {
  countries: Record<string, { city: string; count: number }[]>;
  types: { value: string; label: string; count: number }[];
  currencies: string[]; statuses: Record<string, string>; availability: Record<string, string>;
  total: number;
};

export type Rec = {
  property_id: string; name: string; where: string; type: string; bedrooms?: string;
  price: string; size?: string; status: string; availability?: string; label: string;
  why_it_fits: string[]; limitation: string; compared_to_others: string[];
  talking_point?: string | null;
};
