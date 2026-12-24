import { useEffect, useState } from 'react'
import { catalogueApi } from '../api/endpoints.js'

// The cart response carries restaurant_id but no name; the existing menu route
// returns the real name. Cached per restaurant for this page load.
const names = new Map()

export default function useRestaurantName(token, restaurantId, addressId) {
  const [, setLoaded] = useState(0)
  useEffect(() => {
    if (!restaurantId || names.has(restaurantId)) return undefined
    let current = true
    catalogueApi.menu(token, restaurantId, addressId).then(
      (menu) => {
        names.set(restaurantId, menu.restaurant.name)
        if (current) setLoaded((value) => value + 1)
      },
      () => {}, // Without a name the panel simply shows none.
    )
    return () => {
      current = false
    }
  }, [token, restaurantId, addressId])
  return restaurantId ? (names.get(restaurantId) ?? null) : null
}
