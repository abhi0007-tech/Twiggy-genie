// Plain words for a failed chat turn. Codes come from backend/api/chat.py and the
// shared error handlers; nothing is retried automatically.
import { ERROR_MESSAGES } from '../api/messages.js'

const MESSAGES = {
  LLM_UNAVAILABLE: "Genie's AI service is overloaded right now, so that reply wasn't finished. Check your cart, then try again in a minute.",
  LLM_RATE_LIMITED: "Genie has reached its AI usage limit for now. Please try again later.",
  LLM_NOT_CONFIGURED: "Genie's AI isn't set up on this server yet.",
  LLM_AUTH_FAILED: "Genie's AI service is unavailable right now, so Genie couldn't answer. Please try again later.",
  INTERNAL_ERROR: 'Genie hit an unexpected problem and couldn’t answer. Please try again.',
  CONVERSATION_NOT_FOUND: "This chat can't be found any more. Start a new chat to continue.",
  NETWORK_ERROR: "Couldn't reach Genie. Your message may not have arrived; check your cart before sending it again.",
  VALIDATION_ERROR: 'That message could not be sent. Messages can be up to 2,000 characters.',
}

export function chatErrorMessage(error) {
  if (error?.code && MESSAGES[error.code]) return MESSAGES[error.code]
  if (error?.code && ERROR_MESSAGES[error.code]) return ERROR_MESSAGES[error.code]
  if (error?.status === 401) return 'Your session has ended. Please sign in again.'
  if (error?.status >= 500) return 'Genie hit a problem with that message. Check your cart, then try again.'
  return 'Genie could not handle that message. Please try again.'
}
