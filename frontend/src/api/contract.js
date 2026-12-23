// Mirrors of backend contracts, so the UI uses the real enum values. Each block
// names its source; change it there first. No routes or values are invented here.

/** backend/schemas/profile.py `Diet`. Labels are UI wording only. */
export const DIETS = [
  { value: 'veg', label: 'Vegetarian', hint: 'Veg only' },
  { value: 'nonveg', label: 'Non-vegetarian', hint: 'All dishes' },
  { value: 'eggetarian', label: 'Eggetarian', hint: 'Veg and egg' },
  { value: 'jain', label: 'Jain', hint: 'Jain-friendly dishes' },
]

/** backend/schemas/profile.py `DatasetCity`. There is no city-list endpoint. */
export const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Pune', 'Chennai']

/**
 * backend/guardrails/diet_allergens.py `KNOWN_ALLERGENS`, plus fish, which is
 * matched by dish name. Any other nonblank text is accepted as a custom allergen
 * and treated as unverified by the backend.
 */
export const ALLERGENS = [
  { value: 'peanut', label: 'Peanut' },
  { value: 'tree_nut', label: 'Tree nut' },
  { value: 'dairy', label: 'Dairy' },
  { value: 'egg', label: 'Egg' },
  { value: 'gluten', label: 'Gluten' },
  { value: 'shellfish', label: 'Shellfish' },
  { value: 'soy', label: 'Soy' },
  { value: 'fish', label: 'Fish (matched by dish name)' },
]

/** backend/schemas/orders.py `OrderStatus`; the five tracking stages, in order. */
export const ORDER_STAGES = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']
export const TERMINAL_STATUSES = ['DELIVERED', 'CANCELLED']

/** backend/schemas/checkout.py `PreviewWarning`. */
export const PREVIEW_WARNINGS = ['OVER_DEFAULT_BUDGET', 'HIGH_VALUE', 'ALLERGEN_UNVERIFIED']

/**
 * @typedef {{id: string, email: string|null}} User
 * @typedef {{access_token: string, token_type: 'bearer', expires_in: number, user: User}} AuthTokens
 * @typedef {'veg'|'jain'|'eggetarian'|'nonveg'} Diet
 * @typedef {{diet: Diet, allergens: string[], default_budget: string|null}} Profile
 * @typedef {{label?: string, address_line?: string|null, city: string, lat?: string|null, lng?: string|null}} AddressWrite
 * @typedef {{id: string, label: string, address_line: string|null, city: string, lat: string, lng: string}} Address
 * @typedef {{status: 'eligible'|'blocked'|'unverified', reason_code: 'ELIGIBLE'|'DIET_VIOLATION'|'ALLERGEN_VIOLATION'|'UNKNOWN_ALLERGEN'}} Eligibility
 * @typedef {{id: string, name: string, city: string, cuisine: string, rating: string, is_open: boolean}} Restaurant
 * @typedef {{id: string, name: string, veg_type: 'veg'|'egg'|'nonveg', jain_friendly: boolean, allergens: string[],
 *   spice_level: number, price: string, prep_minutes: number, delivery_minutes: number, safety: Eligibility}} Dish
 * @typedef {Dish & {restaurant: Restaurant}} SearchDish
 * @typedef {{address_id: string, city: string, items: SearchDish[]}} SearchResponse
 * @typedef {{address_id: string, restaurant: Restaurant, items: Dish[]}} MenuResponse
 * @typedef {{text?: string, cuisine?: string, veg?: boolean, max_price?: number, min_rating?: number, spice_min?: number,
 *   spice_max?: number, max_delivery_minutes?: number, limit?: number, address_id?: string}} SearchFilters
 * @typedef {{type: string, [key: string]: any}} ChatEvent
 * @typedef {{conversation_id: string, reply: string, events: ChatEvent[], usage: Record<string, number>}} ChatResponse
 * @typedef {{id: string, status: string, created_at: string, order_id: string, estimated_delivery_at: string}} OrderStatusEvent
 */
