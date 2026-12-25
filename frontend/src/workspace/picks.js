// Picks section text. Pure: no React, no network.

const WEATHER_WORDS = { rain: 'rainy', hot: 'hot', cold: 'cool' }

/** "Now 28°C and rainy", "Now 26°C" for normal weather; null when there is no weather. */
export function weatherLine(weather) {
  if (!weather) return null
  const word = WEATHER_WORDS[weather.condition]
  return word ? `Now ${weather.temp_c}°C and ${word}` : `Now ${weather.temp_c}°C`
}
