/** A failed API call, with the backend's own code and message when it sent one. */
export class ApiError extends Error {
  /**
   * @param {{status: number, code?: string|null, message: string, fieldErrors?: Record<string, string>}} details
   */
  constructor({ status, code = null, message, fieldErrors = {} }) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fieldErrors = fieldErrors
  }
}
