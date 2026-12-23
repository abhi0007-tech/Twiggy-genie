// Only public, non-secret settings belong here: Vite copies VITE_* values into the
// browser bundle. LLM keys, database URLs and JWT secrets stay on the backend.
const configured = import.meta.env.VITE_API_BASE_URL?.trim()

export const API_BASE_URL = (configured || 'http://127.0.0.1:8000').replace(/\/+$/, '')
